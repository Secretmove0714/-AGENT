"""PostgreSQL 审计存储：事务级 advisory lock 保证多 Worker 哈希链一致。"""
from __future__ import annotations

import json
from typing import Any

from psycopg_pool import ConnectionPool

from .audit import GENESIS_HASH, chain_event, compute_event_hash
from .migrations import auto_migrate_postgres


class PgAuditBackend:
    def __init__(self, pool: ConnectionPool):
        self.pool = pool
        self._initialize()

    def _initialize(self) -> None:
        auto_migrate_postgres(self.pool)

    def append(self, event: dict[str, Any]) -> dict[str, Any]:
        with self.pool.connection() as conn, conn.transaction():
            # 固定 key 的事务级 advisory lock，只在审计追加事务内生效。
            conn.execute("SELECT pg_advisory_xact_lock(782341001)")
            if event.get("event_id"):
                existing = conn.execute("SELECT payload FROM audit_events WHERE event_id=%s",
                                        (event["event_id"],)).fetchone()
                if existing:
                    return existing[0]
            row = conn.execute(
                "SELECT event_hash FROM audit_events ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            prev_hash = row[0] if row else GENESIS_HASH
            chained = chain_event(event, prev_hash)
            warehouses = chained.get("warehouses")
            if not isinstance(warehouses, list):
                warehouses = []
            conn.execute(
                """
                INSERT INTO audit_events (
                    event_id, ts, event_type, operator, user_id, session_id,
                    ticket_id, order_no, warehouse, status, payload,
                    prev_hash, event_hash
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    chained["event_id"],
                    chained.get("ts") or "",
                    chained.get("event") or "unknown",
                    chained.get("operator"),
                    chained.get("user_id") or chained.get("operator_id"),
                    chained.get("session"),
                    chained.get("ticket"),
                    chained.get("order"),
                    chained.get("warehouse") or (
                        warehouses[0] if warehouses else None
                    ),
                    chained.get("status"),
                    json.dumps(chained, ensure_ascii=False),
                    chained["prev_hash"],
                    chained["event_hash"],
                ),
            )
            return chained

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        if limit <= 0:
            return []
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT payload FROM audit_events ORDER BY seq DESC LIMIT %s",
                (int(limit),),
            ).fetchall()
        return [dict(row[0]) for row in reversed(rows)]

    def all_events(self) -> list[dict[str, Any]]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT payload FROM audit_events ORDER BY seq ASC"
            ).fetchall()
        return [dict(row[0]) for row in rows]

    def verify_integrity(self) -> dict[str, Any]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT payload, prev_hash, event_hash"
                " FROM audit_events ORDER BY seq ASC"
            ).fetchall()
        errors: list[str] = []
        expected = GENESIS_HASH
        for index, row in enumerate(rows, 1):
            payload = dict(row[0])
            prev_hash = str(row[1])
            event_hash = str(row[2])
            if prev_hash != expected:
                errors.append(
                    f"第 {index} 条事件前序哈希不匹配"
                )
            if compute_event_hash(payload) != event_hash:
                errors.append(f"第 {index} 条事件内容哈希不匹配")
            expected = event_hash
        return {
            "valid": not errors,
            "storage": "postgres",
            "events": len(rows),
            "legacy_events": 0,
            "head_hash": GENESIS_HASH,
            "tail_hash": expected,
            "errors": errors[:100],
        }

    def ping(self) -> None:
        with self.pool.connection() as conn:
            conn.execute("SELECT 1 FROM audit_events LIMIT 1")
