"""版本化数据库迁移入口（SQLite 单机演示 + PostgreSQL 生产）。

每次升级在 schema_migrations 中登记版本；迁移函数本身保持幂等，兼容 0.7.0
已有数据库。生产部署可先运行 ``python -m cargo_agent_lc.migrations``，再以
``AUTO_MIGRATE=0`` 启动应用。
"""
from __future__ import annotations

import argparse
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Callable


def _sqlite_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")}


def _sqlite_v1(conn: sqlite3.Connection) -> None:
    conn.execute(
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
            created_at INTEGER NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS revoked_sessions (
            jti TEXT PRIMARY KEY,
            user_id TEXT,
            expires_at INTEGER NOT NULL,
            revoked_at INTEGER NOT NULL
        )
        """
    )


def _sqlite_v2(conn: sqlite3.Connection) -> None:
    columns = _sqlite_columns(conn, "users")
    additions = {
        "status": "TEXT NOT NULL DEFAULT 'active'",
        "last_login_at": "INTEGER",
        "session_version": "INTEGER NOT NULL DEFAULT 0",
        "warehouses": "TEXT",
        "password_algo": "TEXT NOT NULL DEFAULT 'pbkdf2_sha256'",
    }
    for name, definition in additions.items():
        if name not in columns:
            conn.execute(f"ALTER TABLE users ADD COLUMN {name} {definition}")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS approval_invites (
            invite_id TEXT PRIMARY KEY,
            code_hash TEXT NOT NULL UNIQUE,
            created_by TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            max_uses INTEGER NOT NULL CHECK (max_uses >= 1),
            used_count INTEGER NOT NULL DEFAULT 0
                CHECK (used_count >= 0 AND used_count <= max_uses),
            status TEXT NOT NULL DEFAULT 'active',
            revoked_at INTEGER,
            last_used_by TEXT,
            last_used_at INTEGER
        )
        """
    )


def _sqlite_v3(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS rate_limit_events (
            bucket TEXT NOT NULL,
            subject TEXT NOT NULL,
            occurred_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_rate_limit_lookup
        ON rate_limit_events (bucket, subject, occurred_at)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_invites_status_expiry
        ON approval_invites (status, expires_at)
        """
    )


SQLITE_MIGRATIONS: tuple[tuple[int, str, Callable[[sqlite3.Connection], None]], ...] = (
    (1, "core_users_and_revocations", _sqlite_v1),
    (2, "account_lifecycle_invites_and_warehouses", _sqlite_v2),
    (3, "shared_rate_limits_and_indexes", _sqlite_v3),
)


def migrate_sqlite(database_path: str | Path, *, verbose: bool = False) -> list[int]:
    path = str(database_path)
    if path != ":memory:":
        Path(path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5)
    applied_now: list[int] = []
    try:
        connection.execute("PRAGMA busy_timeout = 5000")
        if path != ":memory:":
            connection.execute("PRAGMA journal_mode = WAL")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )
        connection.commit()
        applied = {
            int(row[0])
            for row in connection.execute(
                "SELECT version FROM schema_migrations"
            ).fetchall()
        }
        for version, name, upgrade in SQLITE_MIGRATIONS:
            if version in applied:
                continue
            upgrade(connection)
            connection.execute(
                """
                INSERT INTO schema_migrations (version, name, applied_at)
                VALUES (?, ?, ?)
                """,
                (
                    version,
                    name,
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )
            connection.commit()
            applied_now.append(version)
            if verbose:
                print(f"SQLite migration {version}: {name}")
        return applied_now
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def sqlite_version(database_path: str | Path) -> int:
    with closing(sqlite3.connect(str(database_path))) as conn:
        try:
            row = conn.execute(
                "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
            ).fetchone()
        except sqlite3.OperationalError:
            return 0
    return int(row[0]) if row else 0


PG_MIGRATIONS: tuple[tuple[int, str, tuple[str, ...]], ...] = (
    (
        1,
        "inventory_core",
        (
            """
            CREATE TABLE IF NOT EXISTS sku_catalog (
                sku text PRIMARY KEY, name text NOT NULL, unit text NOT NULL,
                price numeric(12,2) NOT NULL, category text NOT NULL,
                match_terms jsonb NOT NULL DEFAULT '[]'
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS stock_lines (
                id bigserial PRIMARY KEY, sku text NOT NULL, warehouse text NOT NULL,
                batch text NOT NULL, qty integer NOT NULL DEFAULT 0 CHECK (qty >= 0),
                prod_date date, exp_date date, UNIQUE (sku, warehouse, batch)
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_stock_lines_sku_wh ON stock_lines (sku, warehouse)",
            """
            CREATE TABLE IF NOT EXISTS orders (
                order_no text PRIMARY KEY, kind text NOT NULL, sku text NOT NULL,
                from_wh text NOT NULL DEFAULT '', to_wh text NOT NULL DEFAULT '',
                qty integer NOT NULL, allocation jsonb NOT NULL DEFAULT '[]',
                status text NOT NULL DEFAULT 'done', operator text NOT NULL,
                created_at text NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS moves (
                move_id text PRIMARY KEY, order_no text NOT NULL, kind text NOT NULL,
                sku text NOT NULL, batch text NOT NULL,
                from_wh text NOT NULL DEFAULT '', to_wh text NOT NULL DEFAULT '',
                qty integer NOT NULL, operator text NOT NULL, at text NOT NULL,
                idem_key text NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS approvals (
                ticket_id text PRIMARY KEY, status text NOT NULL,
                created_at text NOT NULL, payload jsonb NOT NULL,
                approver text, closed_at text
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS seq_counters (
                name text PRIMARY KEY, value integer NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS sessions (
                session_id text PRIMARY KEY, data jsonb NOT NULL
            )
            """,
        ),
    ),
    (
        2,
        "atomic_idempotency_state_machine",
        (
            """
            CREATE TABLE IF NOT EXISTS idem_cache (
                idem_key text PRIMARY KEY, ts double precision NOT NULL,
                order_no text, payload jsonb NOT NULL,
                status text NOT NULL DEFAULT 'completed', owner text,
                lease_until double precision,
                updated_at double precision NOT NULL DEFAULT 0, error text
            )
            """,
            "ALTER TABLE idem_cache ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'completed'",
            "ALTER TABLE idem_cache ADD COLUMN IF NOT EXISTS owner text",
            "ALTER TABLE idem_cache ADD COLUMN IF NOT EXISTS lease_until double precision",
            "ALTER TABLE idem_cache ADD COLUMN IF NOT EXISTS updated_at double precision NOT NULL DEFAULT 0",
            "ALTER TABLE idem_cache ADD COLUMN IF NOT EXISTS error text",
        ),
    ),
    (
        3,
        "accounts_sessions_invites_and_rate_limits",
        (
            """
            CREATE TABLE IF NOT EXISTS users (
                id text PRIMARY KEY, nickname text NOT NULL,
                nickname_key text NOT NULL UNIQUE, password_hash bytea NOT NULL,
                password_salt bytea NOT NULL, password_iterations integer NOT NULL,
                role text NOT NULL, avatar_filename text,
                created_at bigint NOT NULL, status text NOT NULL DEFAULT 'active',
                last_login_at bigint, session_version integer NOT NULL DEFAULT 0,
                warehouses jsonb, password_algo text NOT NULL DEFAULT 'pbkdf2_sha256'
            )
            """,
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS warehouses jsonb",
            "ALTER TABLE users ADD COLUMN IF NOT EXISTS password_algo text NOT NULL DEFAULT 'pbkdf2_sha256'",
            """
            CREATE TABLE IF NOT EXISTS revoked_sessions (
                jti text PRIMARY KEY, user_id text, expires_at bigint NOT NULL,
                revoked_at bigint NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS approval_invites (
                invite_id text PRIMARY KEY, code_hash text NOT NULL UNIQUE,
                created_by text NOT NULL, created_at bigint NOT NULL,
                expires_at bigint NOT NULL, max_uses integer NOT NULL CHECK (max_uses >= 1),
                used_count integer NOT NULL DEFAULT 0
                    CHECK (used_count >= 0 AND used_count <= max_uses),
                status text NOT NULL DEFAULT 'active', revoked_at bigint,
                last_used_by text, last_used_at bigint
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS rate_limit_events (
                id bigserial PRIMARY KEY, bucket text NOT NULL,
                subject text NOT NULL, occurred_at double precision NOT NULL
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_invites_pg_status
            ON approval_invites (status, expires_at)
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_rate_limit_pg_lookup
            ON rate_limit_events (bucket, subject, occurred_at)
            """,
        ),
    ),
    (
        4,
        "hash_chained_audit_events",
        (
            """
            CREATE TABLE IF NOT EXISTS audit_events (
                seq bigserial PRIMARY KEY, event_id text NOT NULL UNIQUE,
                ts text NOT NULL, event_type text NOT NULL, operator text,
                user_id text, session_id text, ticket_id text, order_no text,
                warehouse text, status text, payload jsonb NOT NULL,
                prev_hash text NOT NULL, event_hash text NOT NULL UNIQUE
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_audit_events_ts ON audit_events (ts DESC)",
            "CREATE INDEX IF NOT EXISTS idx_audit_events_type_ts ON audit_events (event_type, ts DESC)",
            "CREATE INDEX IF NOT EXISTS idx_audit_events_user ON audit_events (user_id, operator)",
            "CREATE INDEX IF NOT EXISTS idx_audit_events_session ON audit_events (session_id)",
            "CREATE INDEX IF NOT EXISTS idx_audit_events_ticket ON audit_events (ticket_id)",
            "CREATE INDEX IF NOT EXISTS idx_audit_events_order ON audit_events (order_no)",
        ),
    ),
    (
        5,
        "collaborative_ticket_decisions",
        (
            "ALTER TABLE approvals ADD COLUMN IF NOT EXISTS version integer NOT NULL DEFAULT 1",
            "ALTER TABLE approvals ADD COLUMN IF NOT EXISTS updated_at text",
            "ALTER TABLE approvals ADD COLUMN IF NOT EXISTS decided_by_id text",
            "ALTER TABLE approvals ADD COLUMN IF NOT EXISTS decision_comment text",
        ),
    ),
    (
        6,
        "designated_ticket_approvers",
        (
            "ALTER TABLE approvals ADD COLUMN IF NOT EXISTS assignment_mode text NOT NULL DEFAULT 'any'",
            "ALTER TABLE approvals ADD COLUMN IF NOT EXISTS assigned_approver_id text",
            "ALTER TABLE approvals ADD COLUMN IF NOT EXISTS assigned_approver_name text",
            "ALTER TABLE approvals ADD COLUMN IF NOT EXISTS assigned_at text",
            "ALTER TABLE approvals ADD COLUMN IF NOT EXISTS assigned_by_id text",
            "ALTER TABLE approvals ADD COLUMN IF NOT EXISTS reassignment_reason text",
            "CREATE INDEX IF NOT EXISTS idx_approvals_assigned "
            "ON approvals (assigned_approver_id, status)",
        ),
    ),
    (
        7,
        "inventory_audit_outbox",
        (
            "CREATE TABLE IF NOT EXISTS inventory_audit_outbox ("
            " order_no text PRIMARY KEY, events jsonb NOT NULL, created_at timestamptz DEFAULT now())",
            "CREATE INDEX IF NOT EXISTS idx_moves_order_key ON moves(order_no, idem_key)",
            "CREATE INDEX IF NOT EXISTS idx_approval_status_time "
            "ON approvals(status, created_at DESC, ticket_id DESC)",
        ),
    ),
    (
        8,
        "signed_stocktake_deltas",
        (
            "ALTER TABLE orders ADD COLUMN IF NOT EXISTS adjustment integer",
            "CREATE INDEX IF NOT EXISTS idx_orders_sku_created ON orders(sku, created_at)",
        ),
    ),
    (
        9,
        "decision_tasks_and_receipt_archive",
        (
            "CREATE TABLE IF NOT EXISTS workflow_state (key text PRIMARY KEY, data jsonb NOT NULL)",
            "CREATE TABLE IF NOT EXISTS receipt_archive (idem_key text PRIMARY KEY, payload jsonb NOT NULL)",
            "CREATE INDEX IF NOT EXISTS idx_approval_time_id ON approvals(created_at DESC, ticket_id DESC)",
            "CREATE INDEX IF NOT EXISTS idx_completed_orders_ts ON idem_cache(ts) "
            "WHERE status='completed' AND order_no IS NOT NULL",
        ),
    ),
)


def migrate_postgres(pool, *, verbose: bool = False) -> list[int]:
    """对连接池集中执行版本化 PostgreSQL 迁移。"""
    applied_now: list[int] = []
    with pool.connection() as conn, conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(782341000)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version integer PRIMARY KEY,
                name text NOT NULL,
                applied_at text NOT NULL
            )
            """
        )
        applied = {
            int(row[0])
            for row in conn.execute(
                "SELECT version FROM schema_migrations"
            ).fetchall()
        }
        for version, name, statements in PG_MIGRATIONS:
            if version in applied:
                continue
            for statement in statements:
                conn.execute(statement)
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at)"
                " VALUES (%s,%s,%s)",
                (
                    version,
                    name,
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )
            applied_now.append(version)
            if verbose:
                print(f"PostgreSQL migration {version}: {name}")
    return applied_now


def auto_migrate_postgres(pool, *, verbose: bool = False) -> list[int]:
    """应用启动路径：只有未显式关闭 AUTO_MIGRATE 时才执行集中迁移。"""
    flag = os.getenv("AUTO_MIGRATE", "1").strip().lower()
    if flag in {"0", "false", "no", "off"}:
        return []
    return migrate_postgres(pool, verbose=verbose)


def main() -> None:
    try:
        from dotenv import load_dotenv

        load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)
    except ImportError:
        pass
    parser = argparse.ArgumentParser(description="执行货物管理数据库迁移")
    subparsers = parser.add_subparsers(dest="backend", required=True)
    sqlite_parser = subparsers.add_parser("sqlite")
    sqlite_parser.add_argument(
        "--path",
        default=os.getenv("USER_DB_PATH", "data/users.sqlite3"),
    )
    postgres_parser = subparsers.add_parser("postgres")
    postgres_parser.add_argument("--dsn", default=os.getenv("DB_URL", ""))
    args = parser.parse_args()
    if args.backend == "sqlite":
        changes = migrate_sqlite(args.path, verbose=True)
        print("SQLite 已应用迁移：" + (", ".join(map(str, changes)) or "无"))
        return
    if not args.dsn:
        parser.error("postgres 迁移需要 --dsn 或 DB_URL")
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(
        args.dsn,
        min_size=1,
        max_size=2,
        name="cargo-migrate",
        open=True,
        kwargs={"autocommit": True},
    )
    try:
        changes = migrate_postgres(pool, verbose=True)
        print("PostgreSQL 已应用迁移：" + (", ".join(map(str, changes)) or "无"))
    finally:
        pool.close()


if __name__ == "__main__":
    main()
