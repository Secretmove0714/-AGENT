"""跨 Worker 共享限流/配额存储，同时保留纯内存实现供单元测试使用。"""
from __future__ import annotations

import math
import sqlite3
import threading
import time
from collections import defaultdict, deque
from contextlib import closing
from pathlib import Path
from typing import Any

from .migrations import auto_migrate_postgres, migrate_sqlite


class MemoryRateLimiter:
    """进程内滑动窗口实现，接口与共享存储一致。"""

    def __init__(
        self,
        limit: int = 5,
        window_seconds: int = 60,
        *,
        bucket: str = "login",
    ):
        self.limit = limit
        self.window_seconds = window_seconds
        self.bucket = bucket
        self._events: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, bucket: str, key: str, now: float) -> deque[float]:
        events = self._events[(bucket, key)]
        cutoff = now - self.window_seconds
        while events and events[0] <= cutoff:
            events.popleft()
        return events

    def is_limited(self, key: str, bucket: str | None = None) -> bool:
        selected = bucket or self.bucket
        now = time.time()
        with self._lock:
            return len(self._prune(selected, key, now)) >= self.limit

    def record_failure(self, key: str, bucket: str | None = None) -> None:
        selected = bucket or self.bucket
        now = time.time()
        with self._lock:
            self._prune(selected, key, now).append(now)

    def clear(self, key: str, bucket: str | None = None) -> None:
        if bucket is None:
            with self._lock:
                for item in list(self._events):
                    if item[1] == key:
                        self._events.pop(item, None)
            return
        with self._lock:
            self._events.pop((bucket, key), None)

    def consume(
        self,
        bucket: str,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> tuple[bool, int]:
        if limit <= 0:
            return True, 0
        now = time.time()
        with self._lock:
            events = self._events[(bucket, key)]
            cutoff = now - window_seconds
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= limit:
                retry = max(1, math.ceil(events[0] + window_seconds - now))
                return False, retry
            events.append(now)
            return True, 0


class SQLiteRateLimiter:
    """SQLite 共享滑动窗口；同一 USER_DB_PATH 下的多 Worker 可见。"""

    def __init__(
        self,
        database_path: str | Path,
        limit: int = 5,
        window_seconds: int = 60,
        *,
        bucket: str = "login",
    ):
        self.database_path = str(database_path)
        self.limit = limit
        self.window_seconds = window_seconds
        self.bucket = bucket
        if self.database_path != ":memory:":
            Path(self.database_path).expanduser().resolve().parent.mkdir(
                parents=True, exist_ok=True
            )
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=5)
        connection.execute("PRAGMA busy_timeout = 5000")
        return connection

    def _initialize(self) -> None:
        migrate_sqlite(self.database_path)

    def _prune_locked(
        self,
        connection: sqlite3.Connection,
        bucket: str,
        subject: str,
        cutoff: float,
    ) -> None:
        connection.execute(
            """
            DELETE FROM rate_limit_events
            WHERE bucket = ? AND subject = ? AND occurred_at <= ?
            """,
            (bucket, subject, cutoff),
        )

    def is_limited(self, key: str, bucket: str | None = None) -> bool:
        selected = bucket or self.bucket
        now = time.time()
        cutoff = now - self.window_seconds
        with closing(self._connect()) as connection:
            with connection:
                self._prune_locked(connection, selected, key, cutoff)
                row = connection.execute(
                    """
                    SELECT COUNT(*) FROM rate_limit_events
                    WHERE bucket = ? AND subject = ?
                    """,
                    (selected, key),
                ).fetchone()
        return int(row[0]) >= self.limit

    def record_failure(self, key: str, bucket: str | None = None) -> None:
        selected = bucket or self.bucket
        now = time.time()
        cutoff = now - self.window_seconds
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                self._prune_locked(connection, selected, key, cutoff)
                connection.execute(
                    """
                    INSERT INTO rate_limit_events (bucket, subject, occurred_at)
                    VALUES (?, ?, ?)
                    """,
                    (selected, key, now),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def clear(self, key: str, bucket: str | None = None) -> None:
        with closing(self._connect()) as connection:
            with connection:
                if bucket is None:
                    connection.execute(
                        "DELETE FROM rate_limit_events WHERE subject = ?",
                        (key,),
                    )
                else:
                    connection.execute(
                        """
                        DELETE FROM rate_limit_events
                        WHERE bucket = ? AND subject = ?
                        """,
                        (bucket, key),
                    )

    def consume(
        self,
        bucket: str,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> tuple[bool, int]:
        if limit <= 0:
            return True, 0
        now = time.time()
        cutoff = now - window_seconds
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                self._prune_locked(connection, bucket, key, cutoff)
                rows = connection.execute(
                    """
                    SELECT occurred_at FROM rate_limit_events
                    WHERE bucket = ? AND subject = ?
                    ORDER BY occurred_at ASC
                    """,
                    (bucket, key),
                ).fetchall()
                if len(rows) >= limit:
                    oldest = float(rows[0][0])
                    connection.commit()
                    return False, max(1, math.ceil(oldest + window_seconds - now))
                connection.execute(
                    """
                    INSERT INTO rate_limit_events (bucket, subject, occurred_at)
                    VALUES (?, ?, ?)
                    """,
                    (bucket, key, now),
                )
                connection.commit()
                return True, 0
            except Exception:
                connection.rollback()
                raise


class PgRateLimiter:
    """PostgreSQL 共享滑动窗口，供多实例部署使用。"""

    def __init__(
        self,
        pool: Any,
        limit: int = 5,
        window_seconds: int = 60,
        *,
        bucket: str = "login",
    ):
        self.pool = pool
        self.limit = limit
        self.window_seconds = window_seconds
        self.bucket = bucket
        self._initialize()

    def _initialize(self) -> None:
        auto_migrate_postgres(self.pool)

    def is_limited(self, key: str, bucket: str | None = None) -> bool:
        selected = bucket or self.bucket
        now = time.time()
        with self.pool.connection() as conn:
            conn.execute(
                "DELETE FROM rate_limit_events WHERE bucket=%s AND subject=%s"
                " AND occurred_at <= %s",
                (selected, key, now - self.window_seconds),
            )
            count = conn.execute(
                "SELECT COUNT(*) FROM rate_limit_events"
                " WHERE bucket=%s AND subject=%s",
                (selected, key),
            ).fetchone()[0]
        return int(count) >= self.limit

    def record_failure(self, key: str, bucket: str | None = None) -> None:
        selected = bucket or self.bucket
        now = time.time()
        with self.pool.connection() as conn, conn.transaction():
            conn.execute(
                "DELETE FROM rate_limit_events WHERE bucket=%s AND subject=%s"
                " AND occurred_at <= %s",
                (selected, key, now - self.window_seconds),
            )
            conn.execute(
                "INSERT INTO rate_limit_events (bucket, subject, occurred_at)"
                " VALUES (%s,%s,%s)",
                (selected, key, now),
            )

    def clear(self, key: str, bucket: str | None = None) -> None:
        with self.pool.connection() as conn:
            if bucket is None:
                conn.execute(
                    "DELETE FROM rate_limit_events WHERE subject=%s",
                    (key,),
                )
            else:
                conn.execute(
                    "DELETE FROM rate_limit_events WHERE bucket=%s AND subject=%s",
                    (bucket, key),
                )

    def consume(
        self,
        bucket: str,
        key: str,
        limit: int,
        window_seconds: int,
    ) -> tuple[bool, int]:
        if limit <= 0:
            return True, 0
        now = time.time()
        lock_key = f"{bucket}:{key}"
        with self.pool.connection() as conn, conn.transaction():
            conn.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                (lock_key,),
            )
            conn.execute(
                "DELETE FROM rate_limit_events WHERE bucket=%s AND subject=%s"
                " AND occurred_at <= %s",
                (bucket, key, now - window_seconds),
            )
            rows = conn.execute(
                "SELECT occurred_at FROM rate_limit_events"
                " WHERE bucket=%s AND subject=%s ORDER BY occurred_at ASC",
                (bucket, key),
            ).fetchall()
            if len(rows) >= limit:
                oldest = float(rows[0][0])
                return False, max(1, math.ceil(oldest + window_seconds - now))
            conn.execute(
                "INSERT INTO rate_limit_events (bucket, subject, occurred_at)"
                " VALUES (%s,%s,%s)",
                (bucket, key, now),
            )
            return True, 0


LoginRateLimiter = MemoryRateLimiter
