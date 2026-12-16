"""自助注册用户、密码哈希与头像元数据存储。"""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
import unicodedata
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

if __package__ in (None, ""):
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

PASSWORD_ITERATIONS = 310_000
NICKNAME_MIN_LENGTH = 2
NICKNAME_MAX_LENGTH = 24
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
RESERVED_NICKNAME_KEYS = {"管理员", "主管"}
ALLOWED_USER_ROLES = {"warehouse_keeper", "supervisor"}
ALLOWED_WAREHOUSES = ("WH-A", "WH-B", "WH-C")

try:  # 可选依赖：安装后新密码自动升级为 Argon2id。
    from argon2 import PasswordHasher
    from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
    from argon2.low_level import Type as Argon2Type

    _ARGON2_HASHER = PasswordHasher(type=Argon2Type.ID)
except ImportError:  # pragma: no cover - 由依赖环境决定
    _ARGON2_HASHER = None
    InvalidHashError = VerificationError = VerifyMismatchError = Exception  # type: ignore

# 未知昵称也执行一次同等成本的哈希，降低通过响应耗时枚举账号的风险。
_DUMMY_SALT = b"cargo-agent-user-lookup-padding"
_DUMMY_HASH = hashlib.pbkdf2_hmac(
    "sha256",
    b"not-a-real-password",
    _DUMMY_SALT,
    PASSWORD_ITERATIONS,
)
_DUMMY_ARGON2_HASH = (
    _ARGON2_HASHER.hash("not-a-real-password").encode("utf-8")
    if _ARGON2_HASHER is not None
    else b""
)


class InvalidNickname(ValueError):
    pass


class DuplicateNickname(ValueError):
    pass


class InvalidInviteCode(ValueError):
    pass


@dataclass(frozen=True)
class UserRecord:
    id: str
    nickname: str
    role: str
    avatar_filename: str | None
    created_at: int
    status: str = "active"
    last_login_at: int | None = None
    session_version: int = 0
    warehouses: tuple[str, ...] | None = None
    password_algo: str = "pbkdf2_sha256"


def normalize_nickname(value: str) -> str:
    """统一全角/半角与连续空白，得到用于显示和唯一性判断的昵称。"""
    normalized = unicodedata.normalize("NFKC", value or "").strip()
    normalized = " ".join(normalized.split())
    if not (NICKNAME_MIN_LENGTH <= len(normalized) <= NICKNAME_MAX_LENGTH):
        raise InvalidNickname(
            f"昵称长度应为 {NICKNAME_MIN_LENGTH}-{NICKNAME_MAX_LENGTH} 个字符"
        )
    if any(unicodedata.category(char).startswith("C") for char in normalized):
        raise InvalidNickname("昵称包含不支持的字符")
    return normalized


def nickname_key(value: str) -> str:
    return normalize_nickname(value).casefold()


def _validate_password(password: str) -> None:
    if not (PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH):
        raise ValueError(
            f"密码长度应为 {PASSWORD_MIN_LENGTH}-{PASSWORD_MAX_LENGTH} 个字符"
        )


def _hash_password(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )


def _normalize_warehouses(
    values: list[str] | tuple[str, ...] | None,
) -> tuple[str, ...] | None:
    if values is None:
        return None
    cleaned = {str(value).strip().upper() for value in values if str(value).strip()}
    unknown = cleaned - set(ALLOWED_WAREHOUSES)
    if unknown:
        raise ValueError("仓库范围不合法：" + "、".join(sorted(unknown)))
    return tuple(sorted(cleaned))


def _new_password_columns(
    password: str,
) -> tuple[bytes, bytes, int, str]:
    """返回 password_hash, password_salt, iterations, password_algo。"""
    if _ARGON2_HASHER is not None:
        encoded = _ARGON2_HASHER.hash(password).encode("utf-8")
        return encoded, b"", 1, "argon2id"
    salt = secrets.token_bytes(16)
    digest = _hash_password(password, salt, PASSWORD_ITERATIONS)
    return digest, salt, PASSWORD_ITERATIONS, "pbkdf2_sha256"


def _verify_password_columns(
    password: str,
    password_hash: bytes,
    password_salt: bytes,
    iterations: int,
    password_algo: str,
) -> bool:
    if password_algo == "argon2id":
        if _ARGON2_HASHER is None:
            return False
        try:
            return bool(_ARGON2_HASHER.verify(password_hash.decode("utf-8"), password))
        except (VerifyMismatchError, VerificationError, InvalidHashError, ValueError):
            return False
    supplied = _hash_password(password, password_salt, iterations)
    return secrets.compare_digest(supplied, password_hash)


class UserStore:
    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)
        if self.database_path != ":memory:":
            Path(self.database_path).expanduser().resolve().parent.mkdir(
                parents=True,
                exist_ok=True,
            )
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _initialize(self) -> None:
        # 所有建表/加列统一由版本化迁移器执行，兼容 0.7.0 已有 SQLite 数据。
        from .migrations import migrate_sqlite

        migrate_sqlite(self.database_path)
        with closing(self._connect()) as connection:
            with connection:
                connection.execute(
                    """
                    DELETE FROM revoked_sessions
                    WHERE expires_at <= ?
                    """,
                    (int(time.time()),),
                )

    def create_user(
        self,
        nickname: str,
        password: str,
        role: str = "warehouse_keeper",
        warehouses: list[str] | tuple[str, ...] | None = None,
    ) -> UserRecord:
        display_nickname = normalize_nickname(nickname)
        unique_key = display_nickname.casefold()
        if unique_key in RESERVED_NICKNAME_KEYS:
            raise InvalidNickname("该昵称不可用")
        if role not in ALLOWED_USER_ROLES:
            raise ValueError("账号角色不合法")
        _validate_password(password)
        normalized_warehouses = _normalize_warehouses(warehouses)

        user_id = secrets.token_hex(16)
        password_hash, salt, iterations, password_algo = _new_password_columns(
            password
        )
        created_at = int(time.time())
        warehouses_json = (
            json.dumps(list(normalized_warehouses), ensure_ascii=False)
            if normalized_warehouses is not None
            else None
        )

        try:
            with closing(self._connect()) as connection:
                with connection:
                    connection.execute(
                        """
                        INSERT INTO users (
                            id, nickname, nickname_key, password_hash,
                            password_salt, password_iterations, role,
                            avatar_filename, created_at, warehouses, password_algo
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)
                        """,
                        (
                            user_id,
                            display_nickname,
                            unique_key,
                            password_hash,
                            salt,
                            iterations,
                            role,
                            created_at,
                            warehouses_json,
                            password_algo,
                        ),
                    )
        except sqlite3.IntegrityError as exc:
            if "nickname_key" in str(exc).lower() or "unique" in str(exc).lower():
                raise DuplicateNickname("该昵称已被使用") from exc
            raise

        return UserRecord(
            id=user_id,
            nickname=display_nickname,
            role=role,
            avatar_filename=None,
            created_at=created_at,
            status="active",
            last_login_at=None,
            session_version=0,
            warehouses=normalized_warehouses,
            password_algo=password_algo,
        )

    def authenticate(self, nickname: str, password: str) -> UserRecord | None:
        try:
            unique_key = nickname_key(nickname)
        except InvalidNickname:
            unique_key = ""

        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE nickname_key = ?",
                (unique_key,),
            ).fetchone()

        if row is None:
            if _ARGON2_HASHER is not None:
                _verify_password_columns(
                    password,
                    _DUMMY_ARGON2_HASH,
                    b"",
                    1,
                    "argon2id",
                )
            else:
                supplied_hash = _hash_password(
                    password,
                    _DUMMY_SALT,
                    PASSWORD_ITERATIONS,
                )
                secrets.compare_digest(supplied_hash, _DUMMY_HASH)
            return None

        password_algo = str(row["password_algo"] or "pbkdf2_sha256")
        if not _verify_password_columns(
            password,
            bytes(row["password_hash"]),
            bytes(row["password_salt"]),
            int(row["password_iterations"]),
            password_algo,
        ):
            return None
        if str(row["status"]) != "active":
            return None
        # 旧 PBKDF2 哈希在 Argon2id 可用时透明升级，不改变用户登录体验。
        if password_algo == "pbkdf2_sha256" and _ARGON2_HASHER is not None:
            new_hash, new_salt, new_iterations, new_algo = _new_password_columns(
                password
            )
            with closing(self._connect()) as connection:
                with connection:
                    connection.execute(
                        """
                        UPDATE users
                        SET password_hash = ?, password_salt = ?,
                            password_iterations = ?, password_algo = ?
                        WHERE id = ?
                        """,
                        (
                            new_hash,
                            new_salt,
                            new_iterations,
                            new_algo,
                            str(row["id"]),
                        ),
                    )
            refreshed = self.get(str(row["id"]))
            if refreshed is not None:
                return refreshed
        return self._record_from_row(row)

    def set_avatar(self, user_id: str, avatar_filename: str) -> UserRecord | None:
        with closing(self._connect()) as connection:
            with connection:
                connection.execute(
                    "UPDATE users SET avatar_filename = ? WHERE id = ?",
                    (avatar_filename, user_id),
                )
        return self.get(user_id)

    def get(self, user_id: str) -> UserRecord | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        return self._record_from_row(row) if row is not None else None

    def list_all(self, limit: int = 500) -> list[UserRecord]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """
                SELECT * FROM users
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (max(1, min(limit, 2000)),),
            ).fetchall()
        return [self._record_from_row(row) for row in rows]

    def mark_login(self, user_id: str) -> None:
        with closing(self._connect()) as connection:
            with connection:
                connection.execute(
                    "UPDATE users SET last_login_at = ? WHERE id = ?",
                    (int(time.time()), user_id),
                )

    def set_status(self, user_id: str, status: str) -> bool:
        if status not in {"active", "disabled"}:
            raise ValueError("账号状态不合法")
        with closing(self._connect()) as connection:
            with connection:
                if status == "disabled":
                    # 停用时递增 Session 版本，之后即使重新启用，旧 Cookie 也不会复活。
                    cursor = connection.execute(
                        """
                        UPDATE users
                        SET status = ?, session_version = session_version + 1
                        WHERE id = ?
                        """,
                        (status, user_id),
                    )
                else:
                    cursor = connection.execute(
                        "UPDATE users SET status = ? WHERE id = ?",
                        (status, user_id),
                    )
        return cursor.rowcount > 0

    def change_password(
        self,
        user_id: str,
        new_password: str,
    ) -> bool:
        """修改密码并递增 Session 版本，使所有旧会话立即失效。"""
        _validate_password(new_password)
        password_hash, salt, iterations, password_algo = _new_password_columns(
            new_password
        )
        with closing(self._connect()) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE users
                    SET password_hash = ?, password_salt = ?,
                        password_iterations = ?, password_algo = ?,
                        session_version = session_version + 1
                    WHERE id = ?
                    """,
                    (
                        password_hash,
                        salt,
                        iterations,
                        password_algo,
                        user_id,
                    ),
                )
        return cursor.rowcount > 0

    def reset_password(self, user_id: str, new_password: str) -> bool:
        """主管重置密码；与自主改密一样撤销所有旧会话。"""
        return self.change_password(user_id, new_password)

    def assign_warehouses(
        self,
        user_id: str,
        warehouses: list[str] | tuple[str, ...] | None,
    ) -> UserRecord | None:
        normalized = _normalize_warehouses(warehouses)
        encoded = (
            json.dumps(list(normalized), ensure_ascii=False)
            if normalized is not None
            else None
        )
        with closing(self._connect()) as connection:
            with connection:
                cursor = connection.execute(
                    "UPDATE users SET warehouses = ? WHERE id = ?",
                    (encoded, user_id),
                )
        return self.get(user_id) if cursor.rowcount > 0 else None

    def invalidate_all_sessions(self, user_id: str) -> bool:
        with closing(self._connect()) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE users
                    SET session_version = session_version + 1
                    WHERE id = ?
                    """,
                    (user_id,),
                )
        return cursor.rowcount > 0

    def revoke_session(
        self,
        jti: str,
        expires_at: int,
        user_id: str | None = None,
    ) -> None:
        with closing(self._connect()) as connection:
            with connection:
                connection.execute(
                    "DELETE FROM revoked_sessions WHERE expires_at <= ?",
                    (int(time.time()),),
                )
                connection.execute(
                    """
                    INSERT INTO revoked_sessions (
                        jti, user_id, expires_at, revoked_at
                    ) VALUES (?, ?, ?, ?)
                    ON CONFLICT(jti) DO UPDATE SET
                        expires_at = excluded.expires_at,
                        revoked_at = excluded.revoked_at
                    """,
                    (jti, user_id, int(expires_at), int(time.time())),
                )

    def is_session_revoked(self, jti: str) -> bool:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT 1 FROM revoked_sessions WHERE jti = ?",
                (jti,),
            ).fetchone()
        return row is not None

    # ------------------------------------------------------------------ 审批邀请
    @staticmethod
    def _invite_status(row: sqlite3.Row, now: int) -> str:
        status = str(row["status"])
        if status == "active" and int(row["expires_at"]) <= now:
            return "expired"
        if status == "active" and int(row["used_count"]) >= int(row["max_uses"]):
            return "exhausted"
        return status

    def create_invite(
        self,
        *,
        created_by: str,
        expires_at: int,
        max_uses: int = 1,
        now: int | None = None,
    ) -> dict:
        current = int(time.time()) if now is None else int(now)
        if int(expires_at) <= current:
            raise ValueError("邀请过期时间必须晚于当前时间")
        if not (1 <= int(max_uses) <= 1000):
            raise ValueError("最大使用次数应在 1-1000 之间")
        code = secrets.token_urlsafe(24)
        code_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()
        invite_id = f"AI{secrets.token_hex(8).upper()}"
        with closing(self._connect()) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO approval_invites (
                        invite_id, code_hash, created_by, created_at,
                        expires_at, max_uses, used_count, status
                    ) VALUES (?, ?, ?, ?, ?, ?, 0, 'active')
                    """,
                    (
                        invite_id,
                        code_hash,
                        str(created_by)[:64],
                        current,
                        int(expires_at),
                        int(max_uses),
                    ),
                )
        return {
            "invite_id": invite_id,
            "code": code,
            "created_by": str(created_by)[:64],
            "created_at": current,
            "expires_at": int(expires_at),
            "max_uses": int(max_uses),
            "used_count": 0,
            "status": "active",
            "last_used_by": None,
            "last_used_at": None,
        }

    def list_invites(self, now: int | None = None) -> list[dict]:
        current = int(time.time()) if now is None else int(now)
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT * FROM approval_invites ORDER BY created_at DESC"
            ).fetchall()
        return [
            {
                "invite_id": str(row["invite_id"]),
                "created_by": str(row["created_by"]),
                "created_at": int(row["created_at"]),
                "expires_at": int(row["expires_at"]),
                "max_uses": int(row["max_uses"]),
                "used_count": int(row["used_count"]),
                "status": self._invite_status(row, current),
                "revoked_at": (
                    int(row["revoked_at"])
                    if row["revoked_at"] is not None
                    else None
                ),
                "last_used_by": row["last_used_by"],
                "last_used_at": (
                    int(row["last_used_at"])
                    if row["last_used_at"] is not None
                    else None
                ),
            }
            for row in rows
        ]

    def revoke_invite(
        self,
        invite_id: str,
        revoked_by: str,
        now: int | None = None,
    ) -> bool:
        current = int(time.time()) if now is None else int(now)
        with closing(self._connect()) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE approval_invites
                    SET status = 'revoked', revoked_at = ?
                    WHERE invite_id = ? AND status = 'active'
                      AND used_count < max_uses AND expires_at > ?
                    """,
                    (current, invite_id, current),
                )
        return cursor.rowcount > 0

    def _consume_invite_locked(
        self,
        connection: sqlite3.Connection,
        code: str,
        user_id: str,
        now: int,
    ) -> str:
        code_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()
        row = connection.execute(
            "SELECT * FROM approval_invites WHERE code_hash = ?",
            (code_hash,),
        ).fetchone()
        if (
            row is None
            or str(row["status"]) != "active"
            or int(row["expires_at"]) <= now
            or int(row["used_count"]) >= int(row["max_uses"])
        ):
            raise InvalidInviteCode("审批人邀请无效、已过期或已撤销")
        invite_id = str(row["invite_id"])
        new_used = int(row["used_count"]) + 1
        new_status = "exhausted" if new_used >= int(row["max_uses"]) else "active"
        cursor = connection.execute(
            """
            UPDATE approval_invites
            SET used_count = used_count + 1, status = ?,
                last_used_by = ?, last_used_at = ?
            WHERE invite_id = ? AND status = 'active'
              AND used_count < max_uses AND expires_at > ?
            """,
            (new_status, user_id, now, invite_id, now),
        )
        if cursor.rowcount != 1:
            raise InvalidInviteCode("审批人邀请已被使用")
        return invite_id

    def consume_invite(
        self,
        code: str | None,
        user_id: str,
        now: int | None = None,
    ) -> str:
        """原子消耗一次邀请；并发请求中至多一次成功。"""
        if not code:
            raise InvalidInviteCode("审批人邀请不能为空")
        current = int(time.time()) if now is None else int(now)
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                invite_id = self._consume_invite_locked(
                    connection, code, user_id, current
                )
                connection.commit()
                return invite_id
            except Exception:
                connection.rollback()
                raise

    def create_user_with_invite(
        self,
        nickname: str,
        password: str,
        invite_code: str | None,
        role: str = "supervisor",
        warehouses: list[str] | tuple[str, ...] | None = None,
        now: int | None = None,
    ) -> UserRecord:
        """创建审批人账号与消耗邀请处于同一 SQLite 事务。"""
        if role != "supervisor":
            return self.create_user(nickname, password, role, warehouses)
        display_nickname = normalize_nickname(nickname)
        unique_key = display_nickname.casefold()
        if unique_key in RESERVED_NICKNAME_KEYS:
            raise InvalidNickname("该昵称不可用")
        _validate_password(password)
        normalized_warehouses = _normalize_warehouses(warehouses)
        if not invite_code:
            raise InvalidInviteCode("审批人邀请不能为空")
        current = int(time.time()) if now is None else int(now)
        user_id = secrets.token_hex(16)
        password_hash, salt, iterations, password_algo = _new_password_columns(
            password
        )
        warehouses_json = (
            json.dumps(list(normalized_warehouses), ensure_ascii=False)
            if normalized_warehouses is not None
            else None
        )
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                self._consume_invite_locked(
                    connection, invite_code, user_id, current
                )
                connection.execute(
                    """
                    INSERT INTO users (
                        id, nickname, nickname_key, password_hash,
                        password_salt, password_iterations, role,
                        avatar_filename, created_at, warehouses, password_algo
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)
                    """,
                    (
                        user_id,
                        display_nickname,
                        unique_key,
                        password_hash,
                        salt,
                        iterations,
                        role,
                        current,
                        warehouses_json,
                        password_algo,
                    ),
                )
                connection.commit()
            except sqlite3.IntegrityError as exc:
                connection.rollback()
                if "nickname_key" in str(exc).lower() or "unique" in str(exc).lower():
                    raise DuplicateNickname("该昵称已被使用") from exc
                raise
            except Exception:
                connection.rollback()
                raise
        return UserRecord(
            id=user_id,
            nickname=display_nickname,
            role=role,
            avatar_filename=None,
            created_at=current,
            status="active",
            last_login_at=None,
            session_version=0,
            warehouses=normalized_warehouses,
            password_algo=password_algo,
        )

    def release_invite_for_user(self, user_id: str) -> bool:
        """账号后续落盘失败时回滚其最近一次邀请消耗。"""
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT invite_id, status, used_count FROM approval_invites"
                    " WHERE last_used_by = ? AND used_count > 0"
                    " ORDER BY last_used_at DESC LIMIT 1",
                    (user_id,),
                ).fetchone()
                if row is None:
                    connection.rollback()
                    return False
                new_status = (
                    "active" if str(row["status"]) == "exhausted"
                    else str(row["status"])
                )
                connection.execute(
                    "UPDATE approval_invites SET used_count = used_count - 1,"
                    " status = ?, last_used_by = NULL, last_used_at = NULL"
                    " WHERE invite_id = ? AND used_count > 0",
                    (new_status, str(row["invite_id"])),
                )
                connection.commit()
                return True
            except Exception:
                connection.rollback()
                raise

    def delete(self, user_id: str) -> None:
        with closing(self._connect()) as connection:
            with connection:
                connection.execute("DELETE FROM users WHERE id = ?", (user_id,))

    @staticmethod
    def _record_from_row(row: sqlite3.Row) -> UserRecord:
        raw_warehouses = row["warehouses"] if "warehouses" in row.keys() else None
        if raw_warehouses is None:
            warehouses = None
        else:
            try:
                value = json.loads(str(raw_warehouses))
                warehouses = tuple(str(item) for item in value)
            except (TypeError, ValueError, json.JSONDecodeError):
                warehouses = ()
        return UserRecord(
            id=str(row["id"]),
            nickname=str(row["nickname"]),
            role=str(row["role"]),
            avatar_filename=(
                str(row["avatar_filename"])
                if row["avatar_filename"] is not None
                else None
            ),
            created_at=int(row["created_at"]),
            status=str(row["status"]),
            last_login_at=(
                int(row["last_login_at"])
                if row["last_login_at"] is not None
                else None
            ),
            session_version=int(row["session_version"]),
            warehouses=warehouses,
            password_algo=(
                str(row["password_algo"])
                if "password_algo" in row.keys() and row["password_algo"]
                else "pbkdf2_sha256"
            ),
        )
