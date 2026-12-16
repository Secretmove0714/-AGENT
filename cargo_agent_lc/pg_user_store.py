"""PostgreSQL 账号、会话撤销与审批邀请存储（与 UserStore 同接口）。"""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from typing import Any

import psycopg

from .user_store import (
    PASSWORD_ITERATIONS,
    RESERVED_NICKNAME_KEYS,
    _ARGON2_HASHER,
    _DUMMY_ARGON2_HASH,
    _DUMMY_HASH,
    _DUMMY_SALT,
    DuplicateNickname,
    InvalidInviteCode,
    InvalidNickname,
    UserRecord,
    _new_password_columns,
    _hash_password,
    _normalize_warehouses,
    _validate_password,
    _verify_password_columns,
    normalize_nickname,
)

_USER_COLUMNS = (
    "id, nickname, nickname_key, password_hash, password_salt,"
    " password_iterations, role, avatar_filename, created_at, status,"
    " last_login_at, session_version, warehouses, password_algo"
)


class PgUserStore:
    def __init__(self, pool: Any):
        self.pool = pool
        self.database_path = "postgresql"

    def _record(self, row: tuple[Any, ...]) -> UserRecord:
        warehouses_raw = row[12]
        if warehouses_raw is None:
            warehouses = None
        elif isinstance(warehouses_raw, list):
            warehouses = tuple(str(item) for item in warehouses_raw)
        else:
            try:
                warehouses = tuple(
                    str(item) for item in json.loads(str(warehouses_raw))
                )
            except (TypeError, ValueError, json.JSONDecodeError):
                warehouses = ()
        return UserRecord(
            id=str(row[0]),
            nickname=str(row[1]),
            role=str(row[6]),
            avatar_filename=str(row[7]) if row[7] is not None else None,
            created_at=int(row[8]),
            status=str(row[9]),
            last_login_at=int(row[10]) if row[10] is not None else None,
            session_version=int(row[11]),
            warehouses=warehouses,
            password_algo=str(row[13] or "pbkdf2_sha256"),
        )

    def _insert_user(
        self,
        conn: Any,
        *,
        user_id: str,
        nickname: str,
        unique_key: str,
        password_hash: bytes,
        salt: bytes,
        iterations: int,
        role: str,
        created_at: int,
        warehouses_json: str | None,
        password_algo: str,
    ) -> None:
        conn.execute(
            f"""
            INSERT INTO users ({_USER_COLUMNS})
            VALUES (%s,%s,%s,%s,%s,%s,%s,NULL,%s,'active',NULL,0,%s::jsonb,%s)
            """,
            (
                user_id,
                nickname,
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
        if role not in {"warehouse_keeper", "supervisor"}:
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
            with self.pool.connection() as conn, conn.transaction():
                self._insert_user(
                    conn,
                    user_id=user_id,
                    nickname=display_nickname,
                    unique_key=unique_key,
                    password_hash=password_hash,
                    salt=salt,
                    iterations=iterations,
                    role=role,
                    created_at=created_at,
                    warehouses_json=warehouses_json,
                    password_algo=password_algo,
                )
        except psycopg.errors.UniqueViolation as exc:
            raise DuplicateNickname("该昵称已被使用") from exc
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
            unique_key = normalize_nickname(nickname).casefold()
        except InvalidNickname:
            unique_key = ""
        with self.pool.connection() as conn:
            row = conn.execute(
                f"SELECT {_USER_COLUMNS} FROM users WHERE nickname_key=%s",
                (unique_key,),
            ).fetchone()
        if row is None:
            # 与 SQLite 实现一致：未知昵称也做一次等价成本校验，避免耗时枚举。
            if _ARGON2_HASHER is not None:
                _verify_password_columns(
                    password,
                    _DUMMY_ARGON2_HASH,
                    b"",
                    1,
                    "argon2id",
                )
            else:
                supplied = _hash_password(
                    password, _DUMMY_SALT, PASSWORD_ITERATIONS
                )
                secrets.compare_digest(supplied, _DUMMY_HASH)
            return None
        password_algo = str(row[13] or "pbkdf2_sha256")
        if not _verify_password_columns(
            password,
            bytes(row[3]),
            bytes(row[4]),
            int(row[5]),
            password_algo,
        ):
            return None
        if str(row[9]) != "active":
            return None
        if password_algo == "pbkdf2_sha256":
            if _ARGON2_HASHER is not None:
                new_hash, new_salt, new_iterations, new_algo = (
                    _new_password_columns(password)
                )
                with self.pool.connection() as conn:
                    conn.execute(
                        "UPDATE users SET password_hash=%s, password_salt=%s,"
                        " password_iterations=%s, password_algo=%s WHERE id=%s",
                        (
                            new_hash,
                            new_salt,
                            new_iterations,
                            new_algo,
                            str(row[0]),
                        ),
                    )
                refreshed = self.get(str(row[0]))
                if refreshed is not None:
                    return refreshed
        return self._record(row)

    def set_avatar(self, user_id: str, avatar_filename: str) -> UserRecord | None:
        with self.pool.connection() as conn:
            conn.execute(
                "UPDATE users SET avatar_filename=%s WHERE id=%s",
                (avatar_filename, user_id),
            )
        return self.get(user_id)

    def get(self, user_id: str) -> UserRecord | None:
        with self.pool.connection() as conn:
            row = conn.execute(
                f"SELECT {_USER_COLUMNS} FROM users WHERE id=%s",
                (user_id,),
            ).fetchone()
        return self._record(row) if row else None

    def list_all(self, limit: int = 500) -> list[UserRecord]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                f"SELECT {_USER_COLUMNS} FROM users"
                " ORDER BY created_at DESC LIMIT %s",
                (max(1, min(int(limit), 2000)),),
            ).fetchall()
        return [self._record(row) for row in rows]

    def mark_login(self, user_id: str) -> None:
        with self.pool.connection() as conn:
            conn.execute(
                "UPDATE users SET last_login_at=%s WHERE id=%s",
                (int(time.time()), user_id),
            )

    def set_status(self, user_id: str, status: str) -> bool:
        if status not in {"active", "disabled"}:
            raise ValueError("账号状态不合法")
        with self.pool.connection() as conn:
            if status == "disabled":
                row = conn.execute(
                    "UPDATE users SET status=%s,"
                    " session_version=session_version+1"
                    " WHERE id=%s RETURNING id",
                    (status, user_id),
                ).fetchone()
            else:
                row = conn.execute(
                    "UPDATE users SET status=%s WHERE id=%s RETURNING id",
                    (status, user_id),
                ).fetchone()
        return row is not None

    def change_password(self, user_id: str, new_password: str) -> bool:
        _validate_password(new_password)
        password_hash, salt, iterations, password_algo = _new_password_columns(
            new_password
        )
        with self.pool.connection() as conn:
            row = conn.execute(
                "UPDATE users SET password_hash=%s, password_salt=%s,"
                " password_iterations=%s, password_algo=%s,"
                " session_version=session_version+1"
                " WHERE id=%s RETURNING id",
                (
                    password_hash,
                    salt,
                    iterations,
                    password_algo,
                    user_id,
                ),
            ).fetchone()
        return row is not None

    def reset_password(self, user_id: str, new_password: str) -> bool:
        return self.change_password(user_id, new_password)

    def invalidate_all_sessions(self, user_id: str) -> bool:
        with self.pool.connection() as conn:
            row = conn.execute(
                "UPDATE users SET session_version=session_version+1"
                " WHERE id=%s RETURNING id",
                (user_id,),
            ).fetchone()
        return row is not None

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
        with self.pool.connection() as conn:
            row = conn.execute(
                "UPDATE users SET warehouses=%s::jsonb WHERE id=%s RETURNING id",
                (encoded, user_id),
            ).fetchone()
        return self.get(user_id) if row else None

    def revoke_session(
        self,
        jti: str,
        expires_at: int,
        user_id: str | None = None,
    ) -> None:
        now = int(time.time())
        with self.pool.connection() as conn, conn.transaction():
            conn.execute(
                "DELETE FROM revoked_sessions WHERE expires_at <= %s",
                (now,),
            )
            conn.execute(
                """
                INSERT INTO revoked_sessions (jti, user_id, expires_at, revoked_at)
                VALUES (%s,%s,%s,%s)
                ON CONFLICT (jti) DO UPDATE SET
                    expires_at=EXCLUDED.expires_at,
                    revoked_at=EXCLUDED.revoked_at
                """,
                (jti, user_id, int(expires_at), now),
            )

    def is_session_revoked(self, jti: str) -> bool:
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT 1 FROM revoked_sessions WHERE jti=%s",
                (jti,),
            ).fetchone()
        return row is not None

    def delete(self, user_id: str) -> None:
        with self.pool.connection() as conn:
            conn.execute("DELETE FROM users WHERE id=%s", (user_id,))

    @staticmethod
    def _invite_status(row: tuple[Any, ...], now: int) -> str:
        status = str(row[8])
        if status == "active" and int(row[4]) <= now:
            return "expired"
        if status == "active" and int(row[6]) >= int(row[5]):
            return "exhausted"
        return status

    @staticmethod
    def _invite_row(row: tuple[Any, ...], now: int) -> dict:
        return {
            "invite_id": str(row[0]),
            "created_by": str(row[2]),
            "created_at": int(row[3]),
            "expires_at": int(row[4]),
            "max_uses": int(row[5]),
            "used_count": int(row[6]),
            "status": PgUserStore._invite_status(row, now),
            "revoked_at": int(row[7]) if row[7] is not None else None,
            "last_used_by": row[9],
            "last_used_at": int(row[10]) if row[10] is not None else None,
        }

    _INVITE_COLUMNS = (
        "invite_id, code_hash, created_by, created_at, expires_at,"
        " max_uses, used_count, revoked_at, status, last_used_by, last_used_at"
    )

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
        with self.pool.connection() as conn:
            conn.execute(
                """
                INSERT INTO approval_invites (
                    invite_id, code_hash, created_by, created_at,
                    expires_at, max_uses, used_count, status
                ) VALUES (%s,%s,%s,%s,%s,%s,0,'active')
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
        with self.pool.connection() as conn:
            rows = conn.execute(
                f"SELECT {self._INVITE_COLUMNS} FROM approval_invites"
                " ORDER BY created_at DESC"
            ).fetchall()
        return [self._invite_row(row, current) for row in rows]

    def revoke_invite(
        self,
        invite_id: str,
        revoked_by: str,
        now: int | None = None,
    ) -> bool:
        current = int(time.time()) if now is None else int(now)
        with self.pool.connection() as conn:
            row = conn.execute(
                "UPDATE approval_invites SET status='revoked', revoked_at=%s"
                " WHERE invite_id=%s AND status='active'"
                " AND used_count < max_uses AND expires_at > %s"
                " RETURNING invite_id",
                (current, invite_id, current),
            ).fetchone()
        return row is not None

    def _consume_invite_locked(
        self,
        conn: Any,
        code: str,
        user_id: str,
        now: int,
    ) -> str:
        code_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()
        row = conn.execute(
            f"SELECT {self._INVITE_COLUMNS} FROM approval_invites"
            " WHERE code_hash=%s FOR UPDATE",
            (code_hash,),
        ).fetchone()
        if (
            row is None
            or str(row[8]) != "active"
            or int(row[4]) <= now
            or int(row[6]) >= int(row[5])
        ):
            raise InvalidInviteCode("审批人邀请无效、已过期或已撤销")
        invite_id = str(row[0])
        new_used = int(row[6]) + 1
        new_status = "exhausted" if new_used >= int(row[5]) else "active"
        updated = conn.execute(
            "UPDATE approval_invites SET used_count=used_count+1, status=%s,"
            " last_used_by=%s, last_used_at=%s"
            " WHERE invite_id=%s AND status='active'"
            " AND used_count < max_uses AND expires_at > %s"
            " RETURNING invite_id",
            (new_status, user_id, now, invite_id, now),
        ).fetchone()
        if updated is None:
            raise InvalidInviteCode("审批人邀请已被使用")
        return invite_id

    def consume_invite(
        self,
        code: str | None,
        user_id: str,
        now: int | None = None,
    ) -> str:
        if not code:
            raise InvalidInviteCode("审批人邀请不能为空")
        current = int(time.time()) if now is None else int(now)
        with self.pool.connection() as conn, conn.transaction():
            return self._consume_invite_locked(conn, code, user_id, current)

    def create_user_with_invite(
        self,
        nickname: str,
        password: str,
        invite_code: str | None,
        role: str = "supervisor",
        warehouses: list[str] | tuple[str, ...] | None = None,
        now: int | None = None,
    ) -> UserRecord:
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
        try:
            with self.pool.connection() as conn, conn.transaction():
                self._consume_invite_locked(
                    conn, invite_code, user_id, current
                )
                self._insert_user(
                    conn,
                    user_id=user_id,
                    nickname=display_nickname,
                    unique_key=unique_key,
                    password_hash=password_hash,
                    salt=salt,
                    iterations=iterations,
                    role=role,
                    created_at=current,
                    warehouses_json=warehouses_json,
                    password_algo=password_algo,
                )
        except psycopg.errors.UniqueViolation as exc:
            raise DuplicateNickname("该昵称已被使用") from exc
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
        with self.pool.connection() as conn, conn.transaction():
            row = conn.execute(
                "SELECT invite_id, status FROM approval_invites"
                " WHERE last_used_by=%s AND used_count > 0"
                " ORDER BY last_used_at DESC LIMIT 1 FOR UPDATE",
                (user_id,),
            ).fetchone()
            if row is None:
                return False
            new_status = "active" if str(row[1]) == "exhausted" else str(row[1])
            conn.execute(
                "UPDATE approval_invites SET used_count=used_count-1,"
                " status=%s, last_used_by=NULL, last_used_at=NULL"
                " WHERE invite_id=%s AND used_count > 0",
                (new_status, str(row[0])),
            )
            return True
