"""PostgreSQL 数据层回归。需要运行中的 PG：DB_URL 环境变量或默认 localhost。

    docker run -d --name cargo-pg -e POSTGRES_USER=cargo -e POSTGRES_PASSWORD=cargo123 \
        -e POSTGRES_DB=cargo -p 5432:5432 postgres:16-alpine
"""
from __future__ import annotations

import os
import threading
import time
import unittest
import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient

DSN = (
    os.getenv("PG_TEST_DSN")
    or os.getenv("DB_URL")
    or "postgresql://cargo:cargo123@localhost:5432/cargo"
)


def _pg_available() -> bool:
    try:
        import psycopg
        with psycopg.connect(DSN, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
        return True
    except Exception:
        return False


@unittest.skipUnless(_pg_available(), f"PostgreSQL 不可达（{DSN}），跳过 PG 测试")
class TestPgStore(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from cargo_agent_lc.pg_store import PgStore
        self.store = PgStore(DSN)
        # 每个用例从干净种子开始（含主数据，_seed_if_empty 会全部重建）
        with self.store.pool.connection() as conn:
            conn.execute("TRUNCATE sku_catalog, stock_lines, orders, moves,"
                         " approvals, idem_cache, receipt_archive, workflow_state, inventory_audit_outbox, seq_counters, sessions,"
                         " audit_events, users, revoked_sessions,"
                         " approval_invites, rate_limit_events")
        self.store._seed_if_empty(seed=True)

    def test_inventory_rollback_and_parallel_retry(self):
        from concurrent.futures import ThreadPoolExecutor
        from cargo_agent_lc import CargoAgentLC
        from cargo_agent_lc.request_identity import request_key

        agent = CargoAgentLC(store=self.store, model=None, audit_path=None)
        text = "从A仓调60箱牛奶到B仓"
        with patch.object(self.store, "idem_complete", return_value=False):
            self.assertEqual(agent.handle(text)["status"], "error")
        self.assertEqual(self.store.total("SKU-1001", "WH-A"), 820)
        self.assertFalse(self.store.pending_audits())

        def run(i):
            token = request_key.set("req/pg/retry")
            try:
                return agent.handle(text, str(i))["status"]
            finally:
                request_key.reset(token)

        with ThreadPoolExecutor(max_workers=6) as pool:
            statuses = list(pool.map(run, range(20)))
        self.assertEqual(statuses.count("ok"), 1)
        self.assertEqual(self.store.total("SKU-1001", "WH-A"), 760)
        receipt = self.store.idem_get("req/pg/retry")
        self.assertTrue(self.store.verify_receipt("req/pg/retry", receipt["payload"]["data"]))
        from datetime import date
        from cargo_agent_lc.services.planning import daily_report
        report = daily_report(self.store, "SKU-1001", "WH-A", date.today().isoformat())
        self.assertEqual((report["opening"], report["closing"]), (820, 760))

    def test_approval_receipt_and_stocktake_reporting(self):
        from cargo_agent_lc import CargoAgentLC
        from cargo_agent_lc.services.planning import daily_report
        from datetime import date

        agent = CargoAgentLC(store=self.store, model=None, audit_path=None)
        ticket = agent.handle("从A仓调600箱牛奶到B仓")["ticket_id"]
        self.assertEqual(agent.approve(ticket, "主管", "supervisor")["status"], "ok")
        self.assertEqual(self.store.get_ticket(ticket)["status"], "approved")
        key = "ticket/" + ticket
        self.assertTrue(self.store.verify_receipt(key, self.store.idem_get(key)["payload"]["data"]))
        self.store.apply_stocktake(sku="SKU-1001", warehouse="WH-A", counted_qty=210,
                                   operator="a", idem_key="count")
        report = daily_report(self.store, "SKU-1001", "WH-A", date.today().isoformat())
        self.assertEqual((report["opening"], report["closing"], report["adjustment"]), (820, 210, -10))

    def test_draft_consumed_only_once(self):
        from cargo_agent_lc import CargoAgentLC
        agent = CargoAgentLC(store=self.store, model=None, audit_path=None)
        agent.handle("预览从A仓调60箱牛奶到B仓")
        session = agent.memory.get("default")
        code = session.draft["code"]
        self.assertEqual(agent.handle("确认执行 " + code)["status"], "ok")
        self.assertFalse(self.store.consume_draft(session, code))

    def test_incremental_session_conflict(self):
        from cargo_agent_lc.memory import SessionMemory
        from cargo_agent_lc.pg_store import PgStore
        other = PgStore(DSN, seed=False)
        try:
            a, b = SessionMemory(), SessionMemory()
            self.store.attach_memory(a)
            other.attach_memory(b)
            x, y = a.get("same"), b.get("same")
            x.touch("a", "first", "query_stock")
            y.touch("b", "second", "query_stock")
            self.assertTrue(self.store.autosave(x))
            self.assertFalse(other.autosave(y))
            self.assertEqual(b.get("same").history[0]["user"], "a")
            for i in range(100):
                db, mem = (self.store, a) if i % 2 else (other, b)
                session = mem.get(str(i))
                session.touch(str(i), "ok", "query_stock")
                self.assertTrue(db.autosave(session))
            with self.store.pool.connection() as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 101)
        finally:
            other.close()

    def test_pg_archive_timeout_is_review_only(self):
        from psycopg.errors import QueryCanceled
        from cargo_agent_lc.auth import Identity
        from cargo_agent_lc.routers.workbench import _receipt
        user = Identity("supervisor", 0, 9999999999, user_id="sup")
        with patch.object(self.store, "get_ticket", return_value=None), patch.object(
                self.store.pool, "connection", side_effect=QueryCanceled()):
            result = _receipt(self.store, "req/sup/archived", user)
        self.assertEqual(result["status"], "review")
        self.assertEqual(self.store.total("SKU-1001","WH-A"), 820)

    def test_pg_task_recovery(self):
        from datetime import date, datetime, timezone
        from cargo_agent_lc import CargoAgentLC
        from cargo_agent_lc.auth import Identity
        from cargo_agent_lc.services import decisions as plan
        from cargo_agent_lc.routers.decisions import confirm, Version
        from types import SimpleNamespace
        agent = CargoAgentLC(store=self.store, model=None, audit_path=None)
        user = Identity("supervisor", 0, 9999999999, user_id="sup", warehouses=("WH-A", "WH-B"))
        rows = [dict(system="wms", line=wh+kind, kind=kind, warehouse=wh, sku="SKU-1001",
                     day=date.today(), collected=datetime.now(timezone.utc), unit="箱",
                     qty=qty if kind=="sale" else 0)
                for wh,qty in [("WH-A",360),("WH-B",3000)] for kind in ("sale","transit")]
        q = plan.PlanRequest(batch="M2409", sku="SKU-1001", unit="箱", source="WH-A",
                             safety=20, reason="pg", feed=rows,
                             targets=[dict(warehouse="WH-B",gap=30,capacity=25,days=1)])
        task = plan.plan(agent,user,q)
        plan.select(task,plan.Confirm(version=1,selected={"WH-B":25}),agent,user)
        key = "task/"+task["id"]
        self.store.update_workflow(key,lambda obj:obj.update(task))
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(agent=agent)))
        with patch("cargo_agent_lc.routers.decisions.validate_action"):
            confirm(task["id"],Version(version=1),request,user)
        self.assertEqual(self.store.total("SKU-1001","WH-A"),795)
        self.store.archive_receipts(time.time()+1)
        restored = plan.reconcile(self.store,self.store.workflow(key))
        self.assertEqual(plan.report(restored)["report"]["posted"],25)

    def test_sql_inbox_and_archived_receipt(self):
        from cargo_agent_lc import CargoAgentLC
        from cargo_agent_lc.auth import Identity
        from cargo_agent_lc.services.approval_inbox_service import approval_inbox_payload
        from cargo_agent_lc.request_identity import request_key
        agent = CargoAgentLC(store=self.store, model=None, audit_path=None)
        user = Identity("supervisor", 0, 9999999999, user_id="sup", warehouses=("WH-A", "WH-B"))
        with self.store.pool.connection() as conn:
            conn.execute("""
                INSERT INTO approvals (ticket_id,status,created_at,payload)
                SELECT 'V'||i, CASE WHEN i=1 THEN 'pending' ELSE 'approved' END, '2026-01-01',
                    jsonb_build_object('intent','transfer','operator','alice',
                      'slots',jsonb_build_object('from_wh','WH-A','to_wh',
                        CASE WHEN i=3 THEN 'WH-C' ELSE 'WH-B' END,'sku','SKU-1001'))
                FROM generate_series(1,100000) i
            """)
        result = approval_inbox_payload(agent, user, warehouse="WH-A", q="牛奶")
        self.assertEqual(result["summary"]["approved"], 99998)
        self.assertEqual(result["items"][0]["ticket_id"], "V1")
        self.assertEqual(result["total"], 1)
        first = approval_inbox_payload(agent, user, scope="approved", page=1)
        second = approval_inbox_payload(agent, user, scope="approved", page=2)
        self.assertEqual(len({i["ticket_id"] for i in first["items"]+second["items"]}), 40)
        key = "req/sup/archived"
        token = request_key.set(key)
        try:
            self.assertEqual(agent.handle("从A仓调60箱牛奶到B仓")["status"], "ok")
            order = self.store.idem_get(key)["order_no"]
            self.assertEqual(self.store.archive_receipts(time.time()+10), 1)
            self.assertEqual(agent.handle("从A仓调60箱牛奶到B仓")["status"], "replayed")
            self.assertEqual(self.store.idem_get(key)["payload"]["order_no"], order)
        finally:
            request_key.reset(token)

    def tearDown(self):
        self.store.close()

    def test_seed_and_totals(self):
        self.assertEqual(self.store.total("SKU-1001", "WH-A"), 820)
        self.assertEqual(len(self.store.catalog), 1920)
        self.assertEqual(len({info.category for info in self.store.catalog.values()}), 14)
        self.assertEqual(self.store.total("SKU-1005", "WH-B"), 160)

    def test_transfer_fefo_and_order_no(self):
        data = self.store.apply_transfer(sku="SKU-1001", from_wh="WH-A", to_wh="WH-B",
                                         qty=50, operator="t", idem_key="k1")
        # M2409 (9 天到期) 先出
        self.assertEqual(data["allocation"][0]["batch"], "M2409")
        self.assertEqual(data["from_after"], 770)
        self.assertEqual(data["to_after"], 170)
        self.assertTrue(data["order_no"].startswith("TR"))
        # 单据号续接不重复
        data2 = self.store.apply_transfer(sku="SKU-1001", from_wh="WH-A", to_wh="WH-B",
                                          qty=1, operator="t", idem_key="k2")
        self.assertNotEqual(data["order_no"], data2["order_no"])

    def test_insufficient_stock_no_partial_deduct(self):
        before = self.store.snapshot()
        with self.assertRaises(Exception):
            self.store.apply_transfer(sku="SKU-1001", from_wh="WH-C", to_wh="WH-A",
                                      qty=10, operator="t", idem_key="k3")
        self.assertEqual(self.store.snapshot(), before)

    def test_inbound_and_stocktake(self):
        self.store.apply_inbound(sku="SKU-1001", warehouse="WH-C", qty=200,
                                 operator="t", idem_key="k4")
        self.assertEqual(self.store.total("SKU-1001", "WH-C"), 200)
        # 盘亏：跨批次扣，不允许负数
        data = self.store.apply_stocktake(warehouse="WH-C", sku="SKU-1001",
                                          counted_qty=10, operator="t", idem_key="k5")
        self.assertEqual(data["diff"], -190)
        self.assertEqual(self.store.total("SKU-1001", "WH-C"), 10)
        min_qty = min(l.qty for l in self.store.lines("SKU-1001", "WH-C"))
        self.assertGreaterEqual(min_qty, 0)

    def test_ticket_lifecycle(self):
        tid = self.store.create_ticket({"intent": "outbound", "slots": {}})
        self.assertEqual(len(self.store.pending_tickets()), 1)
        self.store.close_ticket(tid, "approved", "boss")
        self.assertEqual(self.store.pending_tickets(), [])
        self.assertEqual(self.store.get_ticket(tid)["status"], "approved")

    def test_idem_roundtrip(self):
        self.store.idem_put("s:fpx", {"ts": 1.0, "order_no": "OB1",
                                      "payload": {"status": "done"}})
        cached = self.store.idem_get("s:fpx")
        self.assertEqual(cached["payload"]["status"], "done")
        self.assertIsNone(self.store.idem_get("s:other"))

    def test_twenty_concurrent_idempotent_requests_write_once(self):
        """同一幂等键并发 20 次，仅一次扣减、一张单据。"""
        import json
        from cargo_agent_lc.agent import CargoAgentLC
        from cargo_agent_lc.tools import ToolContext, build_tools

        agent = CargoAgentLC(
            store=self.store, model=None, audit_path=None
        )
        barrier = threading.Barrier(20)
        results: list[dict] = []
        errors: list[Exception] = []
        lock = threading.Lock()

        def worker() -> None:
            ctx = ToolContext(
                store=self.store,
                gate=agent.gate,
                memory=agent.memory,
                audit=agent.audit,
                operator="pg-concurrency",
                session_id="pg-same-session",
                role="supervisor",
            )
            tool = next(
                item for item in build_tools(ctx)
                if item.name == "create_transfer"
            )
            try:
                barrier.wait(timeout=15)
                payload = json.loads(tool.invoke({
                    "sku": "SKU-1001",
                    "from_wh": "WH-A",
                    "to_wh": "WH-B",
                    "qty": 7,
                }))
                with lock:
                    results.append(payload)
            except Exception as exc:  # pragma: no cover - 诊断
                with lock:
                    errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(20)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertEqual(errors, [])
        self.assertEqual(
            sum(item["status"] == "done" for item in results), 1,
            msg=f"unexpected statuses: {results}",
        )
        with self.store.pool.connection() as conn:
            order_count = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        self.assertEqual(order_count, 1)
        self.assertEqual(self.store.total("SKU-1001", "WH-A"), 813)

    def test_concurrent_transfers_consistent(self):
        """多线程并发调拨：FOR UPDATE 行锁下不超卖、总账守恒。"""
        before = sum(self.store.snapshot().values())
        errors: list[Exception] = []

        def worker(n: int) -> None:
            try:
                self.store.apply_transfer(sku="SKU-1001", from_wh="WH-A", to_wh="WH-B",
                                          qty=5, operator="t", idem_key=f"c{n}")
            except Exception as exc:
                if "Insufficient" not in type(exc).__name__:
                    errors.append(exc)

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(30)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(sum(self.store.snapshot().values()), before)
        # 没有任何批次被扣成负数
        for line in self.store.lines("SKU-1001"):
            self.assertGreaterEqual(line.qty, 0)

    def test_session_roundtrip(self):
        from cargo_agent_lc.memory import SessionMemory
        mem1 = SessionMemory()
        self.store.attach_memory(mem1)
        s = mem1.get("pg-sess")
        s.touch("你好", "回复", "query_stock")
        self.store.autosave()

        mem2 = SessionMemory()
        self.store.attach_memory(mem2)
        restored = mem2.get("pg-sess")
        self.assertEqual(restored.turns, 1)
        self.assertEqual(restored.history[0]["user"], "你好")

    def test_versioned_migrations_and_postgres_account_invites(self):
        from cargo_agent_lc.migrations import migrate_postgres
        from cargo_agent_lc.pg_user_store import PgUserStore
        from cargo_agent_lc.user_store import InvalidInviteCode

        self.assertEqual(migrate_postgres(self.store.pool), [])
        with self.store.pool.connection() as conn:
            version = conn.execute(
                "SELECT MAX(version) FROM schema_migrations"
            ).fetchone()[0]
        self.assertGreaterEqual(version, 4)

        users = PgUserStore(self.store.pool)
        invite = users.create_invite(
            created_by="主管",
            expires_at=int(time.time()) + 600,
            max_uses=1,
        )
        created = users.create_user_with_invite(
            "PG审批人", "strong-password-123", invite["code"]
        )
        self.assertEqual(created.role, "supervisor")
        self.assertIsNotNone(users.authenticate("PG审批人", "strong-password-123"))
        with self.assertRaises(InvalidInviteCode):
            users.create_user_with_invite(
                "PG第二个审批人", "strong-password-123", invite["code"]
            )
        employee = users.create_user(
            "PG员工", "strong-password-123", warehouses=["WH-A"]
        )
        self.assertEqual(employee.warehouses, ("WH-A",))
        self.assertTrue(users.change_password(employee.id, "new-password-456"))
        self.assertIsNone(
            users.authenticate("PG员工", "strong-password-123")
        )
        self.assertIsNotNone(
            users.authenticate("PG员工", "new-password-456")
        )

    def test_pg_audit_hash_chain_and_query(self):
        from cargo_agent_lc.audit import AuditLog
        from cargo_agent_lc.pg_audit import PgAuditBackend

        backend = PgAuditBackend(self.store.pool)
        audit = AuditLog(None, backend=backend)
        audit.write(
            "tool_call",
            critical=True,
            operator="PG员工",
            user_id="u-pg",
            session="s-pg",
            ticket="AP-PG",
            order="TR-PG",
            warehouse="WH-A",
            status="done",
        )
        audit.write(
            "approval_done",
            critical=True,
            approver="PG主管",
            ticket="AP-PG",
            order="TR-PG",
            warehouse="WH-A",
            status="approved",
        )
        report = audit.verify_integrity()
        self.assertTrue(report["valid"])
        self.assertEqual(report["events"], 2)
        page = audit.query(
            event="tool_call",
            user="PG员工",
            session="s-pg",
            ticket="AP-PG",
            order="TR-PG",
            warehouse="WH-A",
            status="done",
            page=1,
            page_size=1,
        )
        self.assertEqual(page["total"], 1)
        self.assertEqual(page["items"][0]["order"], "TR-PG")
        with self.store.pool.connection() as conn:
            conn.execute(
                "UPDATE audit_events SET payload ="
                " jsonb_set(payload, '{order}', '\"TAMPERED\"')"
                " WHERE event_type='approval_done'"
            )
        self.assertFalse(audit.verify_integrity()["valid"])

    def test_full_app_uses_postgres_for_accounts_inventory_and_audit(self):
        from cargo_agent_lc.app import app

        origin = {"Origin": "http://testserver"}
        nickname = f"PG应用用户{uuid.uuid4().hex[:6]}"
        with patch.dict(os.environ, {"DB_URL": DSN, "AUTO_MIGRATE": "1"}):
            with TestClient(app) as client:
                registered = client.post(
                    "/auth/register",
                    json={
                        "nickname": nickname,
                        "password": "pg-app-password-123",
                        "role": "warehouse_keeper",
                        "avatar_data_url": None,
                    },
                    headers=origin,
                )
                self.assertEqual(registered.status_code, 201)
                chat = client.post(
                    "/chat",
                    json={
                        "text": "从A仓调3箱牛奶到B仓",
                        "session_id": "pg-app-flow",
                    },
                    headers=origin,
                )
                self.assertEqual(chat.status_code, 200)
                self.assertEqual(chat.json()["status"], "ok")
        with self.store.pool.connection() as conn:
            user_count = conn.execute(
                "SELECT COUNT(*) FROM users WHERE nickname=%s", (nickname,)
            ).fetchone()[0]
            audit_count = conn.execute(
                "SELECT COUNT(*) FROM audit_events WHERE event_type='tool_call'"
            ).fetchone()[0]
            order_count = conn.execute(
                "SELECT COUNT(*) FROM orders WHERE kind='transfer'"
            ).fetchone()[0]
        self.assertEqual(user_count, 1)
        self.assertGreaterEqual(audit_count, 1)
        self.assertEqual(order_count, 1)


if __name__ == "__main__":
    unittest.main()
