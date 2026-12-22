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
5. 按会话读取历史，按轮次增量更新。
"""
from __future__ import annotations

import json
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
import time
from datetime import date, datetime, timedelta

from psycopg.errors import QueryCanceled
from psycopg_pool import ConnectionPool, PoolTimeout

# 允许直接运行本文件（在 IDE 里 Run 这个 .py）：补上包上下文，否则下面的相对导入会抛
# ImportError: attempted relative import with no known parent package
if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from .request_identity import approval_id, inventory_expectation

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
        self._active = ContextVar("inventory_connection", default=None)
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
        memory.loader = self.load_session

    def load_session(self, session_id):
        with self.pool.connection() as conn:
            row = conn.execute("SELECT data FROM sessions WHERE session_id=%s",
                               (session_id,)).fetchone()
        return row[0] if row else None

    def consume_draft(self, session, code):
        with self.pool.connection() as conn:
            row = conn.execute(
                "UPDATE sessions SET data=data - 'draft' WHERE session_id=%s"
                " AND data->'draft'->>'code'=%s AND (data->>'turns')::int=%s RETURNING session_id",
                (session.session_id, code, session.turns),
            ).fetchone()
        session.draft = None
        return bool(row)

    def autosave(self, session=None):
        if not self.session_memory:
            return True
        items = self.session_memory.dump(session)
        with self.pool.connection() as conn, conn.transaction():
            for item in items:
                row = conn.execute(
                    "INSERT INTO sessions (session_id, data) VALUES (%s,%s)"
                    " ON CONFLICT (session_id) DO UPDATE SET data = EXCLUDED.data"
                    " WHERE COALESCE((sessions.data->>'turns')::int,0) < %s"
                    " RETURNING session_id",
                    (item["session_id"], json.dumps(item, ensure_ascii=False), item["turns"]),
                ).fetchone()
                if not row and session is not None:
                    self.session_memory.reset(session.session_id)
                    return False
        return True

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
        with self._write_connection() as conn:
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

    def enqueue_audit(self, order, events):
        self._active.get().execute(
            "INSERT INTO inventory_audit_outbox(order_no,events) VALUES (%s,%s)",
            (order, json.dumps(events, ensure_ascii=False)),
        )

    def pending_audits(self):
        with self.pool.connection() as conn:
            return conn.execute(
                "SELECT order_no,events FROM inventory_audit_outbox ORDER BY created_at LIMIT 100"
            ).fetchall()

    def acknowledge_audit(self, order):
        with self.pool.connection() as conn:
            conn.execute("DELETE FROM inventory_audit_outbox WHERE order_no=%s", (order,))

    def _write_connection(self):
        conn = self._active.get()
        return nullcontext(conn) if conn is not None else self.pool.connection()

    @contextmanager
    def inventory_transaction(self, key, owner, sku, ticket_version=None):
        with self.pool.connection() as conn, conn.transaction():
            row = conn.execute(
                "SELECT owner FROM idem_cache WHERE idem_key=%s AND status='processing' FOR UPDATE",
                (key,),
            ).fetchone()
            if not row or row[0] != owner:
                raise ValueError("请求已被重新认领")
            if ticket_version is not None:
                ticket = conn.execute(
                    "SELECT status,version FROM approvals WHERE ticket_id=%s FOR UPDATE",
                    (key.removeprefix("ticket/"),),
                ).fetchone()
                if ticket != ("processing", ticket_version):
                    raise ValueError("工单已更新，请刷新")
            # Serialize totals for both warehouses, including batches not created yet.
            conn.execute("SELECT pg_advisory_xact_lock(4711, hashtext(%s))", (sku,))
            token = self._active.set(conn)
            try:
                yield
            finally:
                self._active.reset(token)

    def apply_transfer(self, *, sku: str, from_wh: str, to_wh: str, qty: int,
                       operator: str, idem_key: str, batch: str | None = None) -> dict:
        with self._write_connection() as conn, conn.transaction():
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
        with self._write_connection() as conn, conn.transaction():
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
        with self._write_connection() as conn, conn.transaction():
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
        with self._write_connection() as conn, conn.transaction():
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
            conn.execute("UPDATE orders SET adjustment=%s WHERE order_no=%s", (diff, order_no))
            return {"order_no": order_no, "kind": "stocktake", "sku": sku,
                    "from": warehouse, "to": warehouse, "qty": abs(diff),
                    "status": "done", "operator": operator,
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "book": book, "counted": counted_qty, "diff": diff,
                    "after": self._total_on(conn, sku, warehouse)}

    # ------------------------------------------------------------------ 幂等 & 审批
    def workflow(self, key):
        with self.pool.connection() as conn:
            row = conn.execute("SELECT data FROM workflow_state WHERE key=%s", (key,)).fetchone()
        return row[0] if row else {}

    def update_workflow(self, key, change):
        # Callbacks are pure state transitions. No remote calls under a row lock.
        with self.pool.connection() as conn, conn.transaction():
            conn.execute("INSERT INTO workflow_state VALUES (%s,'{}') ON CONFLICT DO NOTHING", (key,))
            data = conn.execute("SELECT data FROM workflow_state WHERE key=%s FOR UPDATE",
                                (key,)).fetchone()[0]
            result = change(data)
            conn.execute("UPDATE workflow_state SET data=%s WHERE key=%s",
                         (json.dumps(data, ensure_ascii=False), key))
            return result

    def archive_receipts(self, cutoff):
        with self.pool.connection() as conn, conn.transaction():
            return conn.execute("""
                WITH candidates AS (
                    SELECT idem_key,payload FROM idem_cache c
                    WHERE status='completed' AND order_no IS NOT NULL AND ts < %s
                    AND NOT (payload ? 'archived')
                    AND (left(idem_key,4)='req/' OR (left(idem_key,7)='ticket/' AND EXISTS
                        (SELECT 1 FROM approvals a WHERE a.ticket_id=substr(c.idem_key,8)
                         AND a.status='approved')))
                    AND NOT EXISTS (SELECT 1 FROM inventory_audit_outbox o WHERE o.order_no=c.order_no)
                    ORDER BY ts LIMIT 200 FOR UPDATE SKIP LOCKED
                ), archived AS (
                    INSERT INTO receipt_archive SELECT * FROM candidates RETURNING idem_key
                )
                UPDATE idem_cache SET payload='{"archived":true}' WHERE idem_key IN
                (SELECT idem_key FROM archived)
            """, (cutoff,)).rowcount

    def idem_get(self, key: str) -> dict | None:
        try:
            with self.pool.connection() as conn:
                row = conn.execute("SELECT ts, order_no, CASE WHEN payload ? 'archived' THEN"
                                   " (SELECT a.payload FROM receipt_archive a WHERE a.idem_key=idem_cache.idem_key)"
                                   " ELSE payload END, status, owner, lease_until"
                                   " FROM idem_cache"
                                   " WHERE idem_key=%s", (key,)).fetchone()
        except (QueryCanceled, PoolTimeout) as exc:
            raise TimeoutError("查询原单超时") from exc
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
                " AND left(idem_key,4) <> 'req/' AND left(idem_key,7) <> 'ticket/'"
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
                if payload.get("archived"):
                    archived = conn.execute("SELECT payload FROM receipt_archive WHERE idem_key=%s",
                                            (key,)).fetchone()
                    payload = archived[0] if archived else None
                if key.startswith(("req/", "ticket/")) or current - float(ts or 0.0) <= IDEM_WINDOW_SECONDS:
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
        with self._write_connection() as conn, conn.transaction():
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
                " AND left(idem_key,4) <> 'req/' AND left(idem_key,7) <> 'ticket/'"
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

    def create_ticket(
        self,
        payload: dict,
        *,
        assignment: dict | None = None,
    ) -> str:
        payload = {**payload, "atomic_receipt": True, "expectation": inventory_expectation.get()}
        assignment = assignment or {}
        designated = assignment.get("assignment_mode") == "designated"
        now = datetime.now().isoformat(timespec="seconds")
        ticket_id = approval_id()
        with self.pool.connection() as conn:
            conn.execute(
                "INSERT INTO approvals ("
                " ticket_id, status, created_at, payload,"
                " assignment_mode, assigned_approver_id, assigned_approver_name,"
                " assigned_at, assigned_by_id"
                ") VALUES (%s,'pending',%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (ticket_id) DO NOTHING",
                (
                    ticket_id,
                    now,
                    json.dumps(payload, ensure_ascii=False),
                    "designated" if designated else "any",
                    assignment.get("assigned_approver_id"),
                    assignment.get("assigned_approver_name"),
                    now if designated else None,
                    assignment.get("assigned_by_id"),
                ),
            )
        return ticket_id

    def reporting_snapshot(self, sku, warehouse, day):
        with self.pool.connection() as conn, conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            total = self._total_on(conn, sku, warehouse)
            rows = conn.execute(
                "SELECT left(created_at,10), kind, from_wh, to_wh, qty, adjustment FROM orders"
                " WHERE sku=%s AND created_at>=%s AND (from_wh=%s OR to_wh=%s)",
                (sku, day, warehouse, warehouse),
            ).fetchall()
            return total, rows

    def verify_receipt(self, key, data):
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT sku, kind, qty, from_wh, to_wh,"
                " (SELECT COALESCE(SUM(qty),0) FROM moves WHERE order_no=%s AND idem_key=%s)"
                " FROM orders WHERE order_no=%s",
                (data["order_no"], key, data["order_no"]),
            ).fetchone()
        return row == (data["sku"], data["kind"], data["qty"],
                       data.get("from"), data.get("to"), data["qty"])

    def get_ticket(self, ticket_id: str) -> dict | None:
        with self.pool.connection() as conn:
            row = conn.execute(
                "SELECT ticket_id, status, created_at, payload, approver, closed_at,"
                " version, updated_at, decided_by_id, decision_comment,"
                " assignment_mode, assigned_approver_id, assigned_approver_name,"
                " assigned_at, assigned_by_id, reassignment_reason"
                " FROM approvals WHERE ticket_id=%s", (ticket_id,)).fetchone()
        if not row:
            return None
        return {"ticket_id": row[0], "status": row[1], "created_at": row[2],
                "payload": row[3], "approver": row[4], "closed_at": row[5],
                "version": int(row[6] or 1), "updated_at": row[7],
                "decided_by_id": row[8], "decision_comment": row[9],
                "assignment_mode": row[10] or "any",
                "assigned_approver_id": row[11],
                "assigned_approver_name": row[12],
                "assigned_at": row[13],
                "assigned_by_id": row[14],
                "reassignment_reason": row[15]}

    def transition_ticket(self, ticket_id: str, *, from_status: str,
                          to_status: str, approver: str,
                          approver_id: str | None = None,
                          comment: str | None = None,
                          expected_version: int | None = None) -> bool:
        now = datetime.now().isoformat(timespec="seconds")
        normalized_comment = (
            (comment.strip()[:500] or None) if comment is not None else None
        )
        with self.pool.connection() as conn:
            row = conn.execute(
                "UPDATE approvals SET status=%s, approver=%s, closed_at=%s,"
                " version=version+1, updated_at=%s,"
                " decided_by_id=COALESCE(%s, decided_by_id),"
                " decision_comment=COALESCE(%s, decision_comment)"
                " WHERE ticket_id=%s AND status=%s"
                " AND (%s::integer IS NULL OR version=%s) RETURNING ticket_id",
                (to_status, approver,
                 None if to_status in {"processing", "review", "pending"} else now,
                 now, approver_id, normalized_comment,
                 ticket_id, from_status, expected_version, expected_version)
            ).fetchone()
        return row is not None

    def close_ticket(self, ticket_id: str, status: str, approver: str,
                     *, approver_id: str | None = None,
                     comment: str | None = None,
                     expected_version: int | None = None) -> bool:
        return self.transition_ticket(ticket_id, from_status="pending",
                                      to_status=status, approver=approver,
                                      approver_id=approver_id, comment=comment,
                                      expected_version=expected_version)

    def assign_ticket(
        self,
        ticket_id: str,
        *,
        approver_id: str,
        approver_name: str,
        assigned_by_id: str | None,
        reason: str,
        expected_version: int | None = None,
    ) -> bool:
        now = datetime.now().isoformat(timespec="seconds")
        with self.pool.connection() as conn:
            row = conn.execute(
                "UPDATE approvals SET assignment_mode='designated',"
                " assigned_approver_id=%s, assigned_approver_name=%s,"
                " assigned_at=%s, assigned_by_id=%s, reassignment_reason=%s,"
                " updated_at=%s, version=version+1"
                " WHERE ticket_id=%s AND status='pending'"
                " AND (%s::integer IS NULL OR version=%s) RETURNING ticket_id",
                (
                    approver_id,
                    approver_name,
                    now,
                    assigned_by_id,
                    reason.strip()[:500],
                    now,
                    ticket_id,
                    expected_version,
                    expected_version,
                ),
            ).fetchone()
        return row is not None

    def stale_tickets(self, cutoff):
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT ticket_id,version,approver FROM approvals WHERE status='processing'"
                " AND COALESCE(updated_at,created_at)<=%s ORDER BY updated_at LIMIT 100",
                (cutoff,),
            ).fetchall()
        return [dict(ticket_id=t, version=v, approver=a) for t, v, a in rows]

    def pending_tickets(self) -> list[dict]:
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT ticket_id, status, created_at, payload, version,"
                " approver, updated_at, decided_by_id, decision_comment,"
                " assignment_mode, assigned_approver_id, assigned_approver_name,"
                " assigned_at, assigned_by_id, reassignment_reason"
                " FROM approvals"
                " WHERE status='pending' ORDER BY created_at").fetchall()
        return [{"ticket_id": r[0], "status": r[1], "created_at": r[2],
                 "payload": r[3], "version": int(r[4] or 1),
                 "approver": r[5], "updated_at": r[6],
                 "decided_by_id": r[7], "decision_comment": r[8],
                 "assignment_mode": r[9] or "any",
                 "assigned_approver_id": r[10],
                 "assigned_approver_name": r[11],
                 "assigned_at": r[12],
                 "assigned_by_id": r[13],
                 "reassignment_reason": r[14]}
                for r in rows]

    def list_tickets(self, limit: int | None = 200) -> list[dict]:
        size = None if limit is None else max(1, min(int(limit), 1000))
        with self.pool.connection() as conn:
            rows = conn.execute(
                "SELECT ticket_id, status, created_at, payload, approver,"
                " closed_at, version, updated_at, decided_by_id, decision_comment,"
                " assignment_mode, assigned_approver_id, assigned_approver_name,"
                " assigned_at, assigned_by_id, reassignment_reason"
                " FROM approvals ORDER BY created_at DESC, ticket_id DESC LIMIT %s",
                (size,),
            ).fetchall()
        return [{
            "ticket_id": row[0],
            "status": row[1],
            "created_at": row[2],
            "payload": row[3],
            "approver": row[4],
            "closed_at": row[5],
            "version": int(row[6] or 1),
            "updated_at": row[7],
            "decided_by_id": row[8],
            "decision_comment": row[9],
            "assignment_mode": row[10] or "any",
            "assigned_approver_id": row[11],
            "assigned_approver_name": row[12],
            "assigned_at": row[13],
            "assigned_by_id": row[14],
            "reassignment_reason": row[15],
        } for row in rows]

    def close(self) -> None:
        self.pool.close()
