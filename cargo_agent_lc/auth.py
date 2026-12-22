"""个人账号认证、签名 Session 和登录失败限流。

个人密码以加盐 PBKDF2 哈希保存；旧角色密码仅保留兼容入口。
Session Cookie 使用 HMAC 签名，不保存密码。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
from dataclasses import dataclass
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from .rate_limit import (
    MemoryRateLimiter,
    SQLiteRateLimiter,
    PgRateLimiter,
)
from .store import WAREHOUSES
from .user_store import (
    InvalidInviteCode,
    UserRecord,
    UserStore,
    normalize_nickname,
)


SESSION_COOKIE = "cargo_session"
SESSION_TTL_SECONDS = 8 * 60 * 60
LOGIN_WINDOW_SECONDS = 60
LOGIN_MAX_FAILURES = 5
VALID_ROLES = {"warehouse_keeper", "supervisor"}
ROLE_DISPLAY_NAMES = {
    "warehouse_keeper": "员工",
    "supervisor": "主管",
}
PROJECT_ROOT = Path(__file__).resolve().parent.parent


class AuthConfigurationError(RuntimeError):
    """认证环境变量缺失或不合法。"""


class ApproverSelectionError(ValueError):
    def __init__(self, reply: str, status_code: int = 403):
        super().__init__(reply)
        self.reply = reply
        self.status_code = status_code


@dataclass(frozen=True)
class Identity:
    role: str
    created_at: int
    expires_at: int
    user_id: str | None = None
    nickname: str | None = None
    avatar_url: str | None = None
    jti: str | None = None
    session_version: int = 0
    # None 仅用于非生产演示兼容；空元组表示明确无仓库权限。
    warehouses: tuple[str, ...] | None = None

    @property
    def display_name(self) -> str:
        return self.nickname or ROLE_DISPLAY_NAMES[self.role]

    @property
    def role_display_name(self) -> str:
        return ROLE_DISPLAY_NAMES[self.role]

    @property
    def can_approve(self) -> bool:
        return self.role == "supervisor"

    @property
    def effective_warehouses(self) -> tuple[str, ...]:
        if self.warehouses is None:
            return tuple(WAREHOUSES)
        return tuple(
            warehouse
            for warehouse in WAREHOUSES
            if warehouse in self.warehouses
        )


@dataclass(frozen=True)
class AuthConfig:
    employee_password: str
    supervisor_password: str
    session_secret: str
    approver_registration_code: str
    user_db_path: str
    avatar_dir: str

    @classmethod
    def from_env(cls) -> "AuthConfig":
        values = {
            "EMPLOYEE_PASSWORD": os.getenv("EMPLOYEE_PASSWORD", ""),
            "SUPERVISOR_PASSWORD": os.getenv("SUPERVISOR_PASSWORD", ""),
            "SESSION_SECRET": os.getenv("SESSION_SECRET", ""),
        }
        missing = [name for name, value in values.items() if not value.strip()]
        if missing:
            raise AuthConfigurationError(
                "认证配置缺失：" + "、".join(missing) +
                "。请在 .env 或进程环境中设置，禁止使用默认密码。"
            )
        if len(values["SESSION_SECRET"]) < 32:
            raise AuthConfigurationError(
                "SESSION_SECRET 长度不足：至少需要 32 个字符。"
            )
        if secrets.compare_digest(
            values["EMPLOYEE_PASSWORD"], values["SUPERVISOR_PASSWORD"]
        ):
            raise AuthConfigurationError(
                "EMPLOYEE_PASSWORD 与 SUPERVISOR_PASSWORD 不能相同。"
            )
        return cls(
            employee_password=values["EMPLOYEE_PASSWORD"],
            supervisor_password=values["SUPERVISOR_PASSWORD"],
            session_secret=values["SESSION_SECRET"],
            approver_registration_code=os.getenv(
                "APPROVER_REGISTRATION_CODE", ""
            ).strip(),
            user_db_path=(
                os.getenv("USER_DB_PATH", "").strip()
                or str(PROJECT_ROOT / "data" / "users.sqlite3")
            ),
            avatar_dir=(
                os.getenv("AVATAR_DIR", "").strip()
                or str(PROJECT_ROOT / "data" / "avatars")
            ),
        )


LoginRateLimiter = MemoryRateLimiter


class AuthManager:
    def __init__(
        self,
        config: AuthConfig,
        *,
        rate_limit_backend: str | None = None,
        shared_pool=None,
        login_limit: int = LOGIN_MAX_FAILURES,
        login_window: int = LOGIN_WINDOW_SECONDS,
    ):
        self.config = config
        self._owns_pool = False
        self._shared_pool = shared_pool
        backend = (
            rate_limit_backend
            or os.getenv("RATE_LIMIT_BACKEND", "").strip().lower()
            or "sqlite"
        )
        if backend == "postgres" and self._shared_pool is None:
            dsn = os.getenv("DB_URL", "").strip()
            if dsn:
                try:
                    from psycopg_pool import ConnectionPool

                    self._shared_pool = ConnectionPool(
                        dsn,
                        min_size=1,
                        max_size=4,
                        name="cargo-rate-limit",
                        open=True,
                        kwargs={"autocommit": True},
                    )
                    self._owns_pool = True
                except Exception:
                    backend = "sqlite"
            else:
                backend = "sqlite"
        if backend == "postgres" and self._shared_pool is not None:
            from .migrations import auto_migrate_postgres
            from .pg_user_store import PgUserStore

            auto_migrate_postgres(self._shared_pool)
            self.users = PgUserStore(self._shared_pool)
        else:
            self.users = UserStore(config.user_db_path)
        factory = (
            (lambda limit, window, bucket: PgRateLimiter(
                self._shared_pool, limit, window, bucket=bucket
            ))
            if backend == "postgres" and self._shared_pool is not None
            else (
                (lambda limit, window, bucket: SQLiteRateLimiter(
                    config.user_db_path, limit, window, bucket=bucket
                ))
                if backend != "memory"
                else (lambda limit, window, bucket: MemoryRateLimiter(
                    limit, window, bucket=bucket
                ))
            )
        )
        self.rate_limit_backend = backend
        self.rate_limiter = factory(login_limit, login_window, "login")
        self.registration_limiter = factory(5, 60, "register")
        self.quota_limiter = factory(1, 60, "quota")
        Path(config.avatar_dir).expanduser().resolve().mkdir(
            parents=True,
            exist_ok=True,
        )

    @classmethod
    def from_env(cls) -> "AuthManager":
        backend = os.getenv("RATE_LIMIT_BACKEND", "").strip().lower()
        if not backend:
            backend = "postgres" if os.getenv("DB_URL", "").strip() else "sqlite"
        return cls(AuthConfig.from_env(), rate_limit_backend=backend)

    def close(self) -> None:
        if self._owns_pool and self._shared_pool is not None:
            self._shared_pool.close()
            self._shared_pool = None

    def authenticate(
        self,
        password: str,
        nickname: str | None = None,
    ) -> Identity | None:
        """账号昵称优先；未提供昵称时保留旧角色密码兼容入口。"""
        if nickname is not None:
            user = self.users.authenticate(nickname, password)
            if user:
                self.users.mark_login(user.id)
                return self._new_identity(user.role, user=user)
            try:
                normalized = normalize_nickname(nickname)
            except ValueError:
                normalized = ""
            if normalized == "主管":
                supervisor_match = secrets.compare_digest(
                    password.encode("utf-8"),
                    self.config.supervisor_password.encode("utf-8"),
                )
                if supervisor_match:
                    return self._new_identity("supervisor")
            return None

        # 两个旧角色密码都参与比较，避免通过耗时差异推测匹配的是哪一个。
        employee_match = secrets.compare_digest(
            password.encode("utf-8"), self.config.employee_password.encode("utf-8")
        )
        supervisor_match = secrets.compare_digest(
            password.encode("utf-8"), self.config.supervisor_password.encode("utf-8")
        )
        if employee_match:
            return self._new_identity("warehouse_keeper")
        if supervisor_match:
            return self._new_identity("supervisor")
        return None

    def identity_for_user(self, user: UserRecord) -> Identity:
        return self._new_identity(user.role, user=user)

    def verify_approver_registration_code(self, code: str | None) -> bool:
        """开发兼容入口：仅校验环境变量引导码，不参与生产审批人注册。"""
        expected = self.config.approver_registration_code
        if not code or not expected:
            return False
        return secrets.compare_digest(
            code.encode("utf-8"),
            expected.encode("utf-8"),
        )

    @property
    def approver_registration_configured(self) -> bool:
        return bool(self.config.approver_registration_code)

    @property
    def approver_invites_enabled(self) -> bool:
        return True

    def register_account(
        self,
        nickname: str,
        password: str,
        role: str,
        *,
        invite_code: str | None = None,
        warehouses: list[str] | tuple[str, ...] | None = None,
    ) -> UserRecord:
        """自助注册。审批人优先原子消耗一次性邀请。

        仅非生产环境兼容旧的 APPROVER_REGISTRATION_CODE 引导码；生产环境必须
        使用后台创建、可过期/撤销/限次的邀请，且绝不回退到任何账号密码。
        """
        if role != "supervisor":
            return self.users.create_user(
                nickname, password, role, warehouses=warehouses
            )
        try:
            return self.users.create_user_with_invite(
                nickname,
                password,
                invite_code,
                role="supervisor",
                warehouses=warehouses,
            )
        except InvalidInviteCode:
            app_env = os.getenv("APP_ENV", "").strip().lower()
            legacy_allowed = app_env not in {"prod", "production"}
            if (
                legacy_allowed
                and invite_code
                and self.verify_approver_registration_code(invite_code)
            ):
                return self.users.create_user(
                    nickname, password, "supervisor", warehouses=warehouses
                )
            raise

    def create_approver_invite(
        self,
        *,
        created_by: str,
        expires_at: int,
        max_uses: int = 1,
    ) -> dict:
        return self.users.create_invite(
            created_by=created_by,
            expires_at=expires_at,
            max_uses=max_uses,
        )

    def list_approver_invites(self) -> list[dict]:
        return self.users.list_invites()

    def revoke_approver_invite(self, invite_id: str, revoked_by: str) -> bool:
        return self.users.revoke_invite(invite_id, revoked_by)

    def _resolve_warehouses(
        self,
        user: UserRecord | None,
    ) -> tuple[str, ...] | None:
        """未配置仓库范围的账号仅非生产演示模式默认全仓。"""
        if user is not None and user.warehouses is not None:
            return tuple(
                warehouse
                for warehouse in WAREHOUSES
                if warehouse in user.warehouses
            )
        app_env = os.getenv("APP_ENV", "").strip().lower()
        if app_env in {"prod", "production"}:
            return ()
        return None

    def _approver_scope(self, user: UserRecord) -> tuple[str, ...] | None:
        return self._resolve_warehouses(user)

    @staticmethod
    def _public_approver(
        user: UserRecord,
        scope: tuple[str, ...] | None,
    ) -> dict:
        return {
            "user_id": user.id,
            "nickname": user.nickname,
            "role": user.role,
            "role_display_name": ROLE_DISPLAY_NAMES.get(user.role, "成员"),
            "warehouses": list(scope) if scope is not None else list(WAREHOUSES),
            "warehouse_scope_unrestricted": scope is None,
            "avatar_url": f"/avatars/{user.id}" if user.avatar_filename else None,
        }

    def eligible_approvers(
        self,
        requester: Identity,
        required_warehouses: tuple[str, ...] = (),
    ) -> list[dict]:
        required = tuple(str(item).upper() for item in required_warehouses if item)
        rows: list[dict] = []
        for user in self.users.list_all(limit=2000):
            if user.id == requester.user_id:
                continue
            if user.role != "supervisor" or user.status != "active":
                continue
            scope = self._approver_scope(user)
            if scope is not None and any(item not in scope for item in required):
                continue
            rows.append(self._public_approver(user, scope))
        rows.sort(key=lambda item: (item["nickname"].casefold(), item["user_id"]))
        return rows

    def resolve_designated_approver(
        self,
        approver_id: str,
        requester: Identity,
        *,
        allow_self: bool = False,
    ) -> dict:
        """由服务端按 ID 解析指定审批人，返回包含内部仓库范围的校验上下文。"""
        user = self.users.get(approver_id)
        if user is None:
            raise ApproverSelectionError("指定审批人不存在", status_code=404)
        if not allow_self and requester.user_id and requester.user_id == user.id:
            raise ApproverSelectionError("不能指定自己为审批人", status_code=403)
        if user.role != "supervisor" or user.status != "active":
            raise ApproverSelectionError("指定用户不是有效审批人", status_code=403)
        return {
            "user_id": user.id,
            "nickname": user.nickname,
            "role": user.role,
            "warehouses": self._approver_scope(user),
            "assigned_by_id": requester.user_id,
        }

    def revoke_all_sessions(self, user_id: str) -> bool:
        return self.users.invalidate_all_sessions(user_id)

    def change_password(
        self,
        identity: Identity,
        current_password: str,
        new_password: str,
    ) -> bool:
        if not identity.user_id or not identity.nickname:
            return False
        verified = self.users.authenticate(identity.nickname, current_password)
        if verified is None or verified.id != identity.user_id:
            return False
        return self.users.change_password(identity.user_id, new_password)

    def revoke_session(self, identity: Identity) -> None:
        if identity.jti:
            self.users.revoke_session(
                identity.jti,
                identity.expires_at,
                identity.user_id,
            )

    def _new_identity(
        self,
        role: str,
        user: UserRecord | None = None,
    ) -> Identity:
        now = int(time.time())
        return Identity(
            role=role,
            created_at=now,
            expires_at=now + SESSION_TTL_SECONDS,
            user_id=user.id if user else None,
            nickname=user.nickname if user else None,
            avatar_url=(
                f"/avatars/{user.id}"
                if user and user.avatar_filename
                else None
            ),
            session_version=user.session_version if user else 0,
            warehouses=self._resolve_warehouses(user),
        )

    def issue_session(self, identity: Identity) -> str:
        payload = {
            "role": identity.role,
            "iat": identity.created_at,
            "exp": identity.expires_at,
            "jti": secrets.token_hex(16),
            "sv": identity.session_version,
        }
        if identity.user_id:
            payload["uid"] = identity.user_id
        if identity.nickname:
            payload["nickname"] = identity.nickname
        if identity.avatar_url:
            payload["avatar_url"] = identity.avatar_url
        payload_bytes = json.dumps(
            payload, separators=(",", ":"), ensure_ascii=True
        ).encode("utf-8")
        payload_token = self._b64encode(payload_bytes)
        signature = hmac.new(
            self.config.session_secret.encode("utf-8"),
            payload_token.encode("ascii"),
            hashlib.sha256,
        ).digest()
        return f"{payload_token}.{self._b64encode(signature)}"

    def read_session(self, token: str | None) -> Identity | None:
        if not token or len(token) > 2048 or "." not in token:
            return None
        try:
            payload_token, signature_token = token.split(".", 1)
            expected = hmac.new(
                self.config.session_secret.encode("utf-8"),
                payload_token.encode("ascii"),
                hashlib.sha256,
            ).digest()
            supplied = self._b64decode(signature_token)
            if not secrets.compare_digest(expected, supplied):
                return None
            payload = json.loads(self._b64decode(payload_token).decode("utf-8"))
            role = str(payload["role"])
            issued_at = int(payload["iat"])
            expires_at = int(payload["exp"])
            jti = str(payload["jti"])
            session_version = int(payload.get("sv", 0))
            user_id = payload.get("uid")
            nickname = payload.get("nickname")
            avatar_url = payload.get("avatar_url")
        except (ValueError, TypeError, KeyError, UnicodeDecodeError, json.JSONDecodeError):
            return None

        now = int(time.time())
        if role not in VALID_ROLES:
            return None
        if issued_at <= 0 or expires_at <= issued_at:
            return None
        if expires_at - issued_at > SESSION_TTL_SECONDS + 60:
            return None
        if issued_at > now + 60 or expires_at <= now:
            return None
        if (
            len(jti) != 32
            or any(char not in "0123456789abcdef" for char in jti)
            or session_version < 0
        ):
            return None
        if user_id is not None and (
            not isinstance(user_id, str)
            or len(user_id) != 32
            or any(char not in "0123456789abcdef" for char in user_id)
        ):
            return None
        if nickname is not None and (
            not isinstance(nickname, str) or not (1 <= len(nickname) <= 64)
        ):
            return None
        if avatar_url is not None and (
            not isinstance(avatar_url, str)
            or avatar_url != f"/avatars/{user_id}"
        ):
            return None
        if self.users.is_session_revoked(jti):
            return None
        if user_id:
            user = self.users.get(user_id)
            if (
                user is None
                or user.status != "active"
                or user.session_version != session_version
            ):
                return None
            # 账号数据库是角色事实来源，避免已签名的旧角色字段被继续信任。
            if user.role != role:
                return None
            warehouses = self._resolve_warehouses(user)
        elif session_version != 0:
            return None
        else:
            warehouses = self._resolve_warehouses(None)
        return Identity(
            role=role,
            created_at=issued_at,
            expires_at=expires_at,
            user_id=user_id,
            nickname=nickname,
            avatar_url=avatar_url,
            jti=jti,
            session_version=session_version,
            warehouses=warehouses,
        )

    @staticmethod
    def cookie_secure(request_scheme: str) -> bool:
        app_env = os.getenv("APP_ENV", "").strip().lower()
        return request_scheme == "https" or app_env in {"prod", "production"}

    @staticmethod
    def _b64encode(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")

    @staticmethod
    def _b64decode(value: str) -> bytes:
        padding = "=" * (-len(value) % 4)
        return base64.urlsafe_b64decode(value + padding)
