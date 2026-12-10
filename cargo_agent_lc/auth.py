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
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from .user_store import UserRecord, UserStore, normalize_nickname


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

    @property
    def display_name(self) -> str:
        return self.nickname or ROLE_DISPLAY_NAMES[self.role]

    @property
    def role_display_name(self) -> str:
        return ROLE_DISPLAY_NAMES[self.role]

    @property
    def can_approve(self) -> bool:
        return self.role == "supervisor"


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


class LoginRateLimiter:
    """按客户端 IP 记录失败次数，窗口过期后自动恢复。"""

    def __init__(self, limit: int = LOGIN_MAX_FAILURES,
                 window_seconds: int = LOGIN_WINDOW_SECONDS):
        self.limit = limit
        self.window_seconds = window_seconds
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, client_ip: str, now: float) -> deque[float]:
        failures = self._failures.get(client_ip)
        if failures is None:
            failures = deque()
            self._failures[client_ip] = failures
        cutoff = now - self.window_seconds
        while failures and failures[0] <= cutoff:
            failures.popleft()
        return failures

    def is_limited(self, client_ip: str) -> bool:
        now = time.time()
        with self._lock:
            return len(self._prune(client_ip, now)) >= self.limit

    def record_failure(self, client_ip: str) -> None:
        now = time.time()
        with self._lock:
            self._prune(client_ip, now).append(now)

    def clear(self, client_ip: str) -> None:
        with self._lock:
            self._failures.pop(client_ip, None)


class AuthManager:
    def __init__(self, config: AuthConfig):
        self.config = config
        self.rate_limiter = LoginRateLimiter()
        self.registration_limiter = LoginRateLimiter(limit=5, window_seconds=60)
        self.users = UserStore(config.user_db_path)
        Path(config.avatar_dir).expanduser().resolve().mkdir(
            parents=True,
            exist_ok=True,
        )

    @classmethod
    def from_env(cls) -> "AuthManager":
        return cls(AuthConfig.from_env())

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
        """只有持有注册码的人才能创建审批人个人账号。"""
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

    def revoke_session(self, identity: Identity) -> None:
        if identity.jti:
            self.users.revoke_session(
                identity.jti,
                identity.expires_at,
                identity.user_id,
            )

    @staticmethod
    def _new_identity(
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
        elif session_version != 0:
            return None
        return Identity(
            role=role,
            created_at=issued_at,
            expires_at=expires_at,
            user_id=user_id,
            nickname=nickname,
            avatar_url=avatar_url,
            jti=jti,
            session_version=session_version,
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
