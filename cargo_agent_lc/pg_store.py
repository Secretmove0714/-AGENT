"""PostgreSQL 数据层：与内存版 Store 同接口，业务层零改动切换。

设计要点
--------
1. 接口对齐：实现 Store 的全部公开方法（catalog / lines / total / snapshot /
   apply_* / idem_* / 工单 / 会话快照），tools.py、risk.py、agent.py、app.py
   不需要任何修改即可切换。
2. 事务语义：FEFO 分配和扣减在同一个事务里完成，先 SELECT ... FOR UPDATE
   锁定候选批次行，再扣减——等价于内存版的 RLock，天然防超卖。
3. 序列号：seq_counters 表用 INSERT ... ON CONFLICT DO UPDATE ... RETURNING
   原子自增，多进程部署也不会发出重复单据号。
4. 商品主数据（catalog）启动时从 sku_catalog 表加载进内存——它是低频变更的
   读密集数据，没有理由每次 find_sku 都查库。
5. 会话历史：SessionMemory 仍在进程内，但通过 autosave() 定期 dump 到
   sessions 表，重启后 attach_memory() 恢复——与 JSON 快照版行为一致。
"""
from __future__ import annotations

import json
import time
import uuid
from datetime import date, datetime, timedelta

from psycopg_pool import ConnectionPool

# 允许直接运行本文件（在 IDE 里 Run 这个 .py）：补上包上下文，否则下面的相对导入会抛
# ImportError: attempted relative import with no known parent package
if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from .config import (
    IDEM_MAX_ENTRIES,
    IDEM_PROCESSING_LEASE_SECONDS,
    IDEM_WINDOW_SECONDS,
)
from .memory import SessionMemory
from .migrations import auto_migrate_postgres
from .models import SkuInfo, StockLine
from .seed_data import SEED_CATALOG, SEED_LINES
from .store import InsufficientStock, WAREHOUSES


class PgStore:
    """PostgreSQL 版库存台账。与内存版 Store 公开接口完全一致。"""

    def __init__(self, dsn: str, seed: bool = True, pool_min: int = 1, pool_max: int = 8):
        self.pool = ConnectionPool(dsn, min_size=pool_min, max_size=pool_max,
                                   name="cargo-pg", open=True, kwargs={"autocommit": True})
        self.catalog: dict[str, SkuInfo] = {}
        self.session_memory: SessionMemory | None = None
        self._init_schema()
        self._seed_if_empty(seed)

    # ------------------------------------------------------------------ 初始化
    def _init_schema(self) -> None:
        auto_migrate_postgres(self.pool)

    def _seed_if_empty(self, seed: bool) -> None:
        if seed:
            with self.pool.connection() as conn, conn.transaction():
                existing = {
                    row[0] for row in conn.execute("SELECT sku FROM sku_catalog").fetchall()
                }
                new_skus = {row[0] for row in SEED_CATALOG if row[0] not in existing}
                catalog_rows = [
                    (sku, name, unit, price, cat,
                     json.dumps(list(terms), ensure_ascii=False))
                    for sku, name, unit, price, cat, terms in SEED_CATALOG
                ]
                # 已存在的 SKU 不改库存；只给本次新增的 SKU 补初始批次。
                today = date.today()
                stock_rows = [
                    (sku, wh, batch, qty, today - timedelta(days=90),
                     today + timedelta(days=exp_days))
                    for sku, wh, batch, qty, exp_days in SEED_LINES
                    if sku in new_skus
                ]
                with conn.cursor() as cur:
                    cur.executemany(
                        "INSERT INTO sku_catalog (sku, name, unit, price, category, match_terms)"
                        " VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (sku) DO NOTHING",
                        catalog_rows,
                    )
                    cur.executemany(
                        "INSERT INTO stock_lines (sku, warehouse, batch, qty, prod_date, exp_date)"
                        " VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (sku, warehouse, batch) DO NOTHING",
                        stock_rows,
                    )
        # catalog 常驻内存（低频变更的读密集主数据）
        with self.pool.connection() as conn:
            rows = conn.execute("SELECT sku, name, unit, price, category, match_terms"
                                " FROM sku_catalog").fetchall()
        self.catalog = {
            r[0]: SkuInfo(r[0], r[1], r[2], float(r[3]), r[4], tuple(r[5] or []))
            for r in rows
        }

    # ------------------------------------------------------------------ 会话历史（随库持久化）
    def attach_memory(self, memory: SessionMemory) -> None:
        self.session_memory = memory
        with self.pool.connection() as conn:
            rows = conn.execute("SELECT data FROM sessions").fetchall()
        memory.restore([r[0] for r in rows])

    def autosave(self) -> None:
        if not self.session_memory:
            return
        items = self.session_memory.dump()
        with self.pool.connection() as conn, conn.transaction():
            conn.execute("DELETE FROM sessions")
            for item in items:
                conn.execute("INSERT INTO sessions (session_id, data) VALUES (%s,%s)"
                             " ON CONFLICT (session_id) DO UPDATE SET data = EXCLUDED.data",
                             (item["session_id"], json.dumps(item, ensure_ascii=False)))

    # ------------------------------------------------------------------ 基础查询
    @staticmethod
    def _total_on(conn, sku: str, warehouse: str) -> int:
        """事务内版本：必须用同一个连接读，才能看到本事务的未提交变更。"""
        return conn.execute(
            "SELECT COALESCE(SUM(qty),0) FROM stock_lines WHERE sku=%s AND warehouse=%s",
            (sku, warehouse)).fetchone()[0]

    def next_no(self, prefix: str) -> str:
        name = prefix
        with self.pool.connection() as conn:
            value = self._next_counter(conn, name)
        return f"{prefix}{date.today():%Y%m%d}{value:04d}"

    @staticmethod
    def _next_counter(conn, name: str) -> int:
        """事务内版本：用调用方的连接原子自增，不额外占用池连接。"""
        return conn.execute(
            "INSERT INTO seq_counters (name, value) VALUES (%s, 1)"
            " ON CONFLICT (name) DO UPDATE SET value = seq_counters.value + 1"
            " RETURNING value", (name,)).fetchone()[0]

    @staticmethod
    def _order_no_on(conn, prefix: str) -> str:
        return f"{prefix}{date.today():%Y%m%d}{PgStore._next_counter(conn, prefix):04d}"

    def find_sku(self, text: str) -> str | None:
        if not text:
            return None
        upper = text.upper()
        exact_hits = [
            (len(sku), -order, sku)
            for order, sku in enumerate(self.catalog)
            if sku.upper() in upper
        ]
        if exact_hits:
            return max(exact_hits)[2]
        hits: list[tuple[int, int, str]] = []
        for order, (sku, info) in enumerate(self.catalog.items()):
            for term in info.match_terms():
                if term and term in text:
                    hits.append((len(term), -order, sku))
        return max(hits)[2] if hits else None

    def sku_info(self, sku: str) -> SkuInfo | None:
        return self.catalog.get(sku)

    def lines(self, sku: str | None = None, warehouse: str | None = None) -> list[StockLine]:
        query = ("SELECT sku, warehouse, batch, qty, prod_date, exp_date FROM stock_lines"
                 " WHERE (%s::text IS NULL OR sku = %s)"
                 " AND (%s::text IS NULL OR warehouse = %s)"
                 " ORDER BY sku, warehouse, exp_date NULLS LAST")
        with self.pool.connection() as conn:
            rows = conn.execute(query, (sku, sku, warehouse, warehouse)).fetchall()
        return [StockLine(sku=r[0], warehouse=r[1], batch=r[2], qty=r[3],
                          prod_date=r[4], exp_date=r[5]) for r in rows]

    def total(self, sku: str, warehouse: str) -> int:
        with self.pool.connection() as conn:
            return conn.execute(
                "SELECT COALESCE(SUM(qty),0) FROM stock_lines WHERE sku=%s AND warehouse=%s",
                (sku, warehouse)).fetchone()[0]

    def snapshot(self) -> dict[str, int]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT sku, warehouse, SUM(qty) FROM stock_lines GROUP BY sku, warehouse"
            ).fetchall()
        return {f"{r[0]}@{r[1]}": r[2] for r in rows}

    # ------------------------------------------------------------------ FEFO + 业务动作
    def _allocate_and_deduct(self, conn, *, sku: str, warehouse: str, qty: int,
                             batch: str | None, out_kind: str) -> list[tuple[str, int]]:
        """锁行 → FEFO 拆分 → 扣减。不满足直接抛异常，无部分扣减。"""
        rows = conn.execute(
            "SELECT batch, qty, exp_date FROM stock_lines"
            " WHERE sku=%s AND warehouse=%s AND qty>0"
            " ORDER BY exp_date NULLS LAST, batch FOR UPDATE",
            (sku, warehouse)).fetchall()
        if batch:
            rows = [r for r in rows if r[0] == batch]
        available = sum(r[1] for r in rows)
        if qty <= 0:
            raise InsufficientStock("数量必须大于 0", available)
        if available < qty:
            raise InsufficientStock(
                f"{WAREHOUSES.get(warehouse, warehouse)} 可用仅 {available}，不足 {qty}", available)
        plan: list[tuple[str, int]] = []
        left = qty
        for r in rows:
            if left <= 0:
                break
            take = min(r[1], left)
            plan.append((r[0], take))
            left -= take
        for b, take in plan:
            conn.execute("UPDATE stock_lines SET qty = qty - %s"
                         " WHERE sku=%s AND warehouse=%s AND batch=%s",
                         (take, sku, warehouse, b))
        return plan

    def _upsert_in(self, conn, *, sku: str, warehouse: str, batch: str, qty: int,
                   prod_date: date | None, exp_date: date | None, add_qty: int) -> None:
        conn.execute(
            "INSERT INTO stock_lines (sku, warehouse, batch, qty, prod_date, exp_date)"
            " VALUES (%s,%s,%s,%s,%s,%s)"
            " ON CONFLICT (sku, warehouse, batch) DO UPDATE SET"
            "   qty = stock_lines.qty + EXCLUDED.qty,"
            "   prod_date = COALESCE(stock_lines.prod_date, EXCLUDED.prod_date),"
            "   exp_date = COALESCE(stock_lines.exp_date, EXCLUDED.exp_date)",
            (sku, warehouse, batch, add_qty, prod_date, exp_date))

    def _record_move(self, conn, *, order_no: str, kind: str, sku: str, batch: str,
                     from_wh: str, to_wh: str, qty: int, operator: str, idem_key: str) -> None:
        move_id = f"MV{self._next_seq(conn):06d}"
        conn.execute(
            "INSERT INTO moves (move_id, order_no, kind, sku, batch, from_wh, to_wh,"
            " qty, operator, at, idem_key) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (move_id, order_no, kind, sku, batch, from_wh, to_wh, qty, operator,
             datetime.now().isoformat(timespec="seconds"), idem_key))

    def _next_seq(self, conn) -> int:
        return self._next_counter(conn, "mv")

    def _insert_order(self, conn, *, order_no: str, kind: str, sku: str,
                      from_wh: str, to_wh: str, qty: int, allocation: list[tuple[str, int]],
                      operator: str) -> None:
        conn.execute(
            "INSERT INTO orders (order_no, kind, sku, from_wh, to_wh, qty, allocation,"
            " status, operator, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,'done',%s,%s)",
            (order_no, kind, sku, from_wh, to_wh, qty,
             json.dumps([{"batch": b, "qty": q} for b, q in allocation], ensure_ascii=False),
             operator, datetime.now().isoformat(timespec="seconds")))

    def apply_transfer(self, *, sku: str, from_wh: str, to_wh: str, qty: int,
                       operator: str, idem_key: str, batch: str | None = None) -> dict:
        with self.pool.connection() as conn, conn.transaction():
            from_before = self._total_on(conn, sku, from_wh)
            to_before = self._total_on(conn, sku, to_wh)
            plan = self._allocate_and_deduct(conn, sku=sku, warehouse=from_wh,
                                             qty=qty, batch=batch, out_kind="transfer")
            order_no = self._order_no_on(conn, "TR")
            for b, take in plan:
                src = conn.execute(
                    "SELECT prod_date, exp_date FROM stock_lines"
                    " WHERE sku=%s AND warehouse=%s AND batch=%s", (sku, from_wh, b)
                ).fetchone()
                self._upsert_in(conn, sku=sku, warehouse=to_wh, batch=b, qty=take,
                                prod_date=src[0], exp_date=src[1], add_qty=take)
                self._record_move(conn, order_no=order_no, kind="transfer", sku=sku,
                                  batch=b, from_wh=from_wh, to_wh=to_wh, qty=take,
                                  operator=operator, idem_key=idem_key)
            self._insert_order(conn, order_no=order_no, kind="transfer", sku=sku,
                               from_wh=from_wh, to_wh=to_wh, qty=qty,
                               allocation=plan, operator=operator)
            return {"order_no": order_no, "kind": "transfer", "sku": sku,
                    "from": from_wh, "to": to_wh, "qty": qty,
                    "allocation": [{"batch": b, "qty": q} for b, q in plan],
                    "status": "done", "operator": operator,
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "from_before": from_before, "from_after": self._total_on(conn, sku, from_wh),
                    "to_before": to_before, "to_after": self._total_on(conn, sku, to_wh)}

    def apply_outbound(self, *, sku: str, warehouse: str, qty: int, operator: str,
                       idem_key: str, batch: str | None = None) -> dict:
        with self.pool.connection() as conn, conn.transaction():
            before = self._total_on(conn, sku, warehouse)
            plan = self._allocate_and_deduct(conn, sku=sku, warehouse=warehouse,
                                             qty=qty, batch=batch, out_kind="outbound")
            order_no = self._order_no_on(conn, "OB")
            for b, take in plan:
                self._record_move(conn, order_no=order_no, kind="outbound", sku=sku,
                                  batch=b, from_wh=warehouse, to_wh="", qty=take,
                                  operator=operator, idem_key=idem_key)
            self._insert_order(conn, order_no=order_no, kind="outbound", sku=sku,
                               from_wh=warehouse, to_wh="", qty=qty,
                               allocation=plan, operator=operator)
            return {"order_no": order_no, "kind": "outbound", "sku": sku,
                    "from": warehouse, "to": "", "qty": qty,
                    "allocation": [{"batch": b, "qty": q} for b, q in plan],
                    "status": "done", "operator": operator,
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "before": before, "after": self._total_on(conn, sku, warehouse)}

    def apply_inbound(self, *, sku: str, warehouse: str, qty: int, operator: str,
                      idem_key: str, batch: str | None = None, exp_days: int = 180) -> dict:
        today = date.today()
        with self.pool.connection() as conn, conn.transaction():
            batch = batch or f"IN{today:%y%m%d}{self._next_seq(conn) % 100:02d}"
            before = self._total_on(conn, sku, warehouse)
            self._upsert_in(conn, sku=sku, warehouse=warehouse, batch=batch,
                            qty=qty, prod_date=today, exp_date=today + timedelta(days=exp_days),
                            add_qty=qty)
            order_no = self._order_no_on(conn, "IB")
            self._record_move(conn, order_no=order_no, kind="inbound", sku=sku,
                              batch=batch, from_wh="", to_wh=warehouse, qty=qty,
                              operator=operator, idem_key=idem_key)
            self._insert_order(conn, order_no=order_no, kind="inbound", sku=sku,
                               from_wh="", to_wh=warehouse, qty=qty,
                               allocation=[(batch, qty)], operator=operator)
            return {"order_no": order_no, "kind": "inbound", "sku": sku,
                    "from": "", "to": warehouse, "qty": qty, "batch": batch,
                    "allocation": [{"batch": batch, "qty": qty}],
                    "status": "done", "operator": operator,
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "before": before, "after": self._total_on(conn, sku, warehouse)}

    def apply_stocktake(self, *, warehouse: str, sku: str, counted_qty: int,
                        operator: str, idem_key: str) -> dict:
        with self.pool.connection() as conn, conn.transaction():
            book = self._total_on(conn, sku, warehouse)
            diff = counted_qty - book
            order_no = self._order_no_on(conn, "ST")
            if diff != 0:
                rows = conn.execute(
                    "SELECT batch, qty FROM stock_lines WHERE sku=%s AND warehouse=%s"
                    " ORDER BY exp_date NULLS LAST, batch FOR UPDATE", (sku, warehouse)
                ).fetchall()
                if diff > 0:  # 盘盈：加到最早到期的批次
                    self._upsert_in(conn, sku=sku, warehouse=warehouse,
                                    batch=rows[0][0] if rows else "ST-ADJ",
                                    qty=diff, prod_date=None, exp_date=None, add_qty=diff)
                else:  # 盘亏：按 FEFO 从多批次扣，保证任何单批次都不会变成负数
                    left = -diff
                    for r in rows:
                        if left <= 0:
                            break
                        take = min(r[1], left)
                        conn.execute("UPDATE stock_lines SET qty = qty - %s"
                                     " WHERE sku=%s AND warehouse=%s AND batch=%s",
                                     (take, sku, warehouse, r[0]))
                        left -= take
                self._record_move(conn, order_no=order_no, kind="stocktake", sku=sku,
                                  batch="ADJ", from_wh=warehouse, to_wh=warehouse,
                                  qty=abs(diff), operator=operator, idem_key=idem_key)
            self._insert_order(conn, order_no=order_no, kind="stocktake", sku=sku,
                               from_wh=warehouse, to_wh=warehouse, qty=abs(diff),
                               allocation=[], operator=operator)
            return {"order_no": order_no, "kind": "stocktake", "sku": sku,
                    "from": warehouse, "to": warehouse, "qty": abs(diff),
                    "status": "done", "operator": operator,
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "book": book, "counted": counted_qty, "diff": diff,
                    "after": self._total_on(conn, sku, warehouse)}

    # ------------------------------------------------------------------ 幂等 & 审批
    def idem_get(self, key: str) -> dict | None:
        with self.pool.connection() as conn:
            row = conn.execute("SELECT ts, order_no, payload, status, owner, lease_until"
                               " FROM idem_cache"
                               " WHERE idem_key=%s", (key,)).fetchone()
        if not row:
            return None
        return {
            "ts": row[0],
            "order_no": row[1],
            "payload": row[2],
            "status": row[3],
            "owner": row[4],
            "lease_until": row[5],
        }

    def idem_put(self, key: str, payload: dict) -> None:
        with self.pool.connection() as conn, conn.transaction():
            conn.execute(
                "INSERT INTO idem_cache"
                " (idem_key, ts, order_no, payload, status, owner, lease_until, updated_at)"
                " VALUES (%s,%s,%s,%s,'completed',NULL,NULL,%s)"
                " ON CONFLICT (idem_key) DO UPDATE SET"
                " ts=EXCLUDED.ts, order_no=EXCLUDED.order_no, payload=EXCLUDED.payload,"
                " status='completed', owner=NULL, lease_until=NULL,"
                " updated_at=EXCLUDED.updated_at, error=NULL",
                (key, payload.get("ts", 0), payload.get("order_no"),
                 json.dumps(payload["payload"], ensure_ascii=False),
                 float(payload.get("ts", time.time()))))
            # FIFO 淘汰：保留最近的 N 条
            conn.execute(
                "DELETE FROM idem_cache WHERE idem_key IN ("
                "  SELECT idem_key FROM idem_cache WHERE status='completed'"
                "  ORDER BY ts DESC OFFSET %s)",
                (IDEM_MAX_ENTRIES,))

    def idem_claim(
        self,
        key: str,
        owner: str,
        now: float | None = None,
        lease_seconds: int | None = None,
    ) -> tuple[str, dict | None]:
        """PostgreSQL 行锁原子认领同一幂等键。"""
        current = time.time() if now is None else float(now)
        lease = (
            IDEM_PROCESSING_LEASE_SECONDS
            if lease_seconds is None
            else max(1, int(lease_seconds))
        )
        with self.pool.connection() as conn, conn.transaction():
            conn.execute(
                "INSERT INTO idem_cache"
                " (idem_key, ts, payload, status, owner, lease_until, updated_at)"
                " VALUES (%s,%s,'{}'::jsonb,'processing',%s,%s,%s)"
                " ON CONFLICT (idem_key) DO NOTHING",
                (key, current, owner, current + lease, current),
            )
            row = conn.execute(
                "SELECT ts, order_no, payload, status, owner, lease_until, error"
                " FROM idem_cache WHERE idem_key=%s FOR UPDATE",
                (key,),
            ).fetchone()
            if row is None:  # pragma: no cover - INSERT 后必然存在
                return "claimed", None
            ts, order_no, payload, status, row_owner, lease_until, error = row
            if status == "completed":
                if current - float(ts or 0.0) <= IDEM_WINDOW_SECONDS:
                    return "replayed", {
                        "ts": ts,
                        "order_no": order_no,
                        "payload": payload,
                        "status": status,
                        "owner": row_owner,
                        "lease_until": lease_until,
                    }
            elif status == "processing":
                if row_owner == owner:
                    # INSERT 成功创建 processing 行的本次请求，行锁事务内仍由它执行。
                    return "claimed", None
                if float(lease_until or 0.0) > current:
                    return "processing", {
                        "status": status,
                        "owner": row_owner,
                        "lease_until": lease_until,
                    }
            elif status == "failed":
                pass
            else:
                return "processing", {
                    "status": status,
                    "reason": "unknown_state",
                }

            conn.execute(
                "UPDATE idem_cache SET status='processing', owner=%s, lease_until=%s,"
                " updated_at=%s, error=NULL WHERE idem_key=%s",
                (owner, current + lease, current, key),
            )
            return "claimed", None

    def idem_complete(
        self,
        key: str,
        owner: str,
        payload: dict,
        now: float | None = None,
    ) -> bool:
        current = time.time() if now is None else float(now)
        with self.pool.connection() as conn, conn.transaction():
            row = conn.execute(
                "UPDATE idem_cache SET ts=%s, order_no=%s, payload=%s,"
                " status='completed', lease_until=NULL, updated_at=%s, error=NULL"
                " WHERE idem_key=%s AND owner=%s AND status='processing'"
                " RETURNING idem_key",
                (current, payload.get("order_no"),
                 json.dumps(payload["payload"], ensure_ascii=False),
                 current, key, owner),
            ).fetchone()
            if row is None:
                return False
            conn.execute(
                "DELETE FROM idem_cache WHERE idem_key IN ("
                " SELECT idem_key FROM idem_cache WHERE status='completed'"
                " ORDER BY ts DESC OFFSET %s)",
                (IDEM_MAX_ENTRIES,),
            )
            return True

    def idem_fail(
        self,
        key: str,
        owner: str,
        error: str = "",
        now: float | None = None,
    ) -> bool:
        current = time.time() if now is None else float(now)
        with self.pool.connection() as conn:
            row = conn.execute(
                "UPDATE idem_cache SET status='failed', error=%s,"
                " updated_at=%s, lease_until=NULL"
                " WHERE idem_key=%s AND owner=%s AND status='processing'"
                " RETURNING idem_key",
                (str(error)[:500], current, key, owner),
            ).fetchone()
        return row is not None

    def create_ticket(self, payload: dict) -> str:
        ticket_id = f"AP{uuid.uuid4().hex[:8].upper()}"
        with self.pool.connection() as conn:
            conn.execute(
                "INSERT INTO approvals (ticket_id, status, created_at, payload)"
                " VALUES (%s,'pending',%s,%s)",
                (ticket_id, datetime.now().isoformat(timespec="seconds"),
                 json.dumps(payload, ensure_ascii=False)))
        return ticket_id

    def get_ticket(self, ticket_id: str) -> dict | None:
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT ticket_id, status, created_at, payload, approver, closed_at"
                " FROM approvals WHERE ticket_id=%s", (ticket_id,)).fetchone()
        if not row:
            return None
        return {"ticket_id": row[0], "status": row[1], "created_at": row[2],
                "payload": row[3], "approver": row[4], "closed_at": row[5]}

    def transition_ticket(self, ticket_id: str, *, from_status: str,
                          to_status: str, approver: str) -> bool:
        with self.pool.connection() as conn:
            row = conn.execute(
                "UPDATE approvals SET status=%s, approver=%s, closed_at=%s"
                " WHERE ticket_id=%s AND status=%s RETURNING ticket_id",
                (to_status, approver, None if to_status == "processing"
                 else datetime.now().isoformat(timespec="seconds"),
                 ticket_id, from_status)).fetchone()
        return row is not None

    def close_ticket(self, ticket_id: str, status: str, approver: str) -> bool:
        return self.transition_ticket(ticket_id, from_status="pending",
                                      to_status=status, approver=approver)

    def pending_tickets(self) -> list[dict]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT ticket_id, status, created_at, payload FROM approvals"
                " WHERE status='pending' ORDER BY created_at").fetchall()
        return [{"ticket_id": r[0], "status": r[1], "created_at": r[2],
                 "payload": r[3]} for r in rows]

    def close(self) -> None:
        self.pool.close()
