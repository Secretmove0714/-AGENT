"""自助注册用户、密码哈希与头像元数据存储。"""
from __future__ import annotations

import hashlib
import secrets
import sqlite3
import time
import unicodedata
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path


PASSWORD_ITERATIONS = 310_000
NICKNAME_MIN_LENGTH = 2
NICKNAME_MAX_LENGTH = 24
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
RESERVED_NICKNAME_KEYS = {"管理员", "主管"}
ALLOWED_USER_ROLES = {"warehouse_keeper", "supervisor"}

# 未知昵称也执行一次同等成本的哈希，降低通过响应耗时枚举账号的风险。
_DUMMY_SALT = b"cargo-agent-user-lookup-padding"
_DUMMY_HASH = hashlib.pbkdf2_hmac(
    "sha256",
    b"not-a-real-password",
    _DUMMY_SALT,
    PASSWORD_ITERATIONS,
)


class InvalidNickname(ValueError):
    pass


class DuplicateNickname(ValueError):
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
        with closing(self._connect()) as connection:
            if self.database_path != ":memory:":
                connection.execute("PRAGMA journal_mode = WAL")
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS users (
                        id TEXT PRIMARY KEY,
                        nickname TEXT NOT NULL,
                        nickname_key TEXT NOT NULL UNIQUE,
                        password_hash BLOB NOT NULL,
                        password_salt BLOB NOT NULL,
                        password_iterations INTEGER NOT NULL,
                        role TEXT NOT NULL,
                        avatar_filename TEXT,
                        created_at INTEGER NOT NULL,
                        status TEXT NOT NULL DEFAULT 'active',
                        last_login_at INTEGER,
                        session_version INTEGER NOT NULL DEFAULT 0
                    )
                    """
                )
                columns = {
                    str(row["name"])
                    for row in connection.execute("PRAGMA table_info(users)")
                }
                additions = {
                    "status": "TEXT NOT NULL DEFAULT 'active'",
                    "last_login_at": "INTEGER",
                    "session_version": "INTEGER NOT NULL DEFAULT 0",
                }
                for name, definition in additions.items():
                    if name not in columns:
                        connection.execute(
                            f"ALTER TABLE users ADD COLUMN {name} {definition}"
                        )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS revoked_sessions (
                        jti TEXT PRIMARY KEY,
                        user_id TEXT,
                        expires_at INTEGER NOT NULL,
                        revoked_at INTEGER NOT NULL
                    )
                    """
                )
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
    ) -> UserRecord:
        display_nickname = normalize_nickname(nickname)
        unique_key = display_nickname.casefold()
        if unique_key in RESERVED_NICKNAME_KEYS:
            raise InvalidNickname("该昵称不可用")
        if role not in ALLOWED_USER_ROLES:
            raise ValueError("账号角色不合法")
        _validate_password(password)

        user_id = secrets.token_hex(16)
        salt = secrets.token_bytes(16)
        password_hash = _hash_password(password, salt, PASSWORD_ITERATIONS)
        created_at = int(time.time())

        try:
            with closing(self._connect()) as connection:
                with connection:
                    connection.execute(
                        """
                        INSERT INTO users (
                            id, nickname, nickname_key, password_hash,
                            password_salt, password_iterations, role,
                            avatar_filename, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?)
                        """,
                        (
                            user_id,
                            display_nickname,
                            unique_key,
                            password_hash,
                            salt,
                            PASSWORD_ITERATIONS,
                            role,
                            created_at,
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
            supplied_hash = _hash_password(
                password,
                _DUMMY_SALT,
                PASSWORD_ITERATIONS,
            )
            secrets.compare_digest(supplied_hash, _DUMMY_HASH)
            return None

        supplied_hash = _hash_password(
            password,
            bytes(row["password_salt"]),
            int(row["password_iterations"]),
        )
        if not secrets.compare_digest(supplied_hash, bytes(row["password_hash"])):
            return None
        if str(row["status"]) != "active":
            return None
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
                cursor = connection.execute(
                    "UPDATE users SET status = ? WHERE id = ?",
                    (status, user_id),
                )
        return cursor.rowcount > 0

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

    def delete(self, user_id: str) -> None:
        with closing(self._connect()) as connection:
            with connection:
                connection.execute("DELETE FROM users WHERE id = ?", (user_id,))

    @staticmethod
    def _record_from_row(row: sqlite3.Row) -> UserRecord:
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
        )
