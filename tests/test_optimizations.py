"""优化项回归：快照持久化、内存上限、并发安全、HTTP 行为。

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from cargo_agent_lc import config
from cargo_agent_lc.audit import AuditLog
from cargo_agent_lc.memory import SessionMemory
from cargo_agent_lc.multi_agent import TraceRecorder
from cargo_agent_lc.store import Store

ORIGIN_HEADERS = {"Origin": "http://testserver"}
EMPLOYEE_PASSWORD = "test-employee-password"


class TestSnapshotPersistence(unittest.TestCase):
    """重启不丢账：写操作后自动落盘，新实例加载后账实一致。"""

    def _make(self, path: Path) -> Store:
        return Store(snapshot_path=str(path))

    def test_round_trip_stock(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "snap.json"
            s1 = self._make(path)
            s1.apply_transfer(sku="SKU-1001", from_wh="WH-A", to_wh="WH-B",
                              qty=50, operator="t", idem_key="k1")
            before = s1.snapshot()

            s2 = self._make(path)  # 模拟重启：新实例加载同一快照
            self.assertEqual(s2.snapshot(), before)
            self.assertEqual(s2.total("SKU-1001", "WH-A"),
                             s1.total("SKU-1001", "WH-A"))

    def test_round_trip_tickets_and_orders(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "snap.json"
            s1 = self._make(path)
            s1.apply_transfer(sku="SKU-1001", from_wh="WH-A", to_wh="WH-B",
                              qty=10, operator="t", idem_key="k-t")
            tid = s1.create_ticket({"intent": "outbound", "slots": {}})
            s1.close_ticket(tid, "approved", "boss")
            s2 = self._make(path)
            self.assertIn(tid, s2.approvals)
            self.assertEqual(s2.approvals[tid]["status"], "approved")
            self.assertTrue(s2.orders)  # 单据也恢复了
            # 单据序列号继续递增，不回退到 0001
            self.assertEqual(s2.next_no("TR")[-4:], "0002")

    def test_no_snapshot_file_returns_false(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(snapshot_path=str(Path(td) / "none.json"))
            self.assertFalse(store.load_snapshot())

    def test_corrupt_snapshot_falls_back_to_seed(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "snap.json"
            path.write_text("{broken json", encoding="utf-8")
            store = Store(snapshot_path=str(path))
            self.assertGreater(store.total("SKU-1001", "WH-A"), 0)  # 种子数据可用

    def test_session_history_survives_restart(self):
        """会话历史随快照恢复：重启后 /history 仍有对话内容。"""
        from cargo_agent_lc.agent import CargoAgentLC
        with tempfile.TemporaryDirectory() as td:
            snap = str(Path(td) / "snap.json")
            a1 = CargoAgentLC(model=None, audit_path=None, snapshot_path=snap)
            a1.handle("从A仓调5箱牛奶到B仓", "sess-x")
            self.assertEqual(len(a1.memory.get("sess-x").history), 1)

            a2 = CargoAgentLC(model=None, audit_path=None, snapshot_path=snap)  # 模拟重启
            hist = a2.memory.get("sess-x")
            self.assertEqual(len(hist.history), 1)
            self.assertEqual(hist.history[0]["user"], "从A仓调5箱牛奶到B仓")
            # 幂等缓存也恢复了：重启后同一指令不会重复扣减
            replay = a2.handle("从A仓调5箱牛奶到B仓", "sess-x")
            self.assertEqual(replay["status"], "replayed")


class TestMemoryCaps(unittest.TestCase):
    """长期运行不泄漏：幂等缓存 FIFO、流水上限、会话 LRU。"""

    def test_idem_fifo_eviction(self):
        store = Store()
        with patch.object(config, "IDEM_MAX_ENTRIES", 5):
            for i in range(8):
                store.idem_put(f"k{i}", {"i": i})
        self.assertEqual(len(store.idem), 5)
        self.assertNotIn("k0", store.idem)  # 最旧的被淘汰
        self.assertIn("k7", store.idem)

    def test_moves_cap(self):
        store = Store()
        with patch.object(config, "MOVES_MAX_ENTRIES", 3):
            for i in range(6):
                store.apply_transfer(sku="SKU-1001", from_wh="WH-A", to_wh="WH-B",
                                     qty=1 + i, operator="t", idem_key=f"m{i}")
        self.assertEqual(len(store.moves), 3)

    def test_sequence_survives_move_cap_and_restart(self):
        """流水淘汰旧记录后，重启也不能复用 move_id / order_no。"""
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "snap.json"
            with patch.object(config, "MOVES_MAX_ENTRIES", 3):
                s1 = Store(snapshot_path=path)
                for i in range(8):
                    s1.apply_inbound(sku="SKU-1001", warehouse="WH-C", qty=1,
                                     operator="t", idem_key=f"s{i}")
                used_moves = {m.move_id for m in s1.moves}
                used_orders = set(s1.orders)
                s1.next_no("TR")  # 推进序列后再落盘
                s1.save_snapshot()

                s2 = Store(snapshot_path=path)
                order = s2.apply_outbound(sku="SKU-1001", warehouse="WH-C", qty=1,
                                          operator="t", idem_key="after-restart")
                self.assertNotIn(order["order_no"], used_orders)
                new_move = s2.moves[-1].move_id
                self.assertNotIn(new_move, used_moves)

    def test_session_lru(self):
        mem = SessionMemory(max_sessions=3)
        s1 = mem.get("a")
        for sid in ("b", "c", "d"):
            mem.get(sid)
        s1_again = mem.get("a")  # "a" 被淘汰后重建为新对象
        self.assertIsNot(s1, s1_again)
        self.assertEqual(s1_again.turns, 0)
        self.assertLessEqual(len(mem._sessions), 3)

    def test_lines_returns_copies(self):
        store = Store()
        line = store.lines("SKU-1001", "WH-A")[0]
        line.qty = 99999  # 锁外改副本，不该影响台账
        self.assertNotEqual(store.total("SKU-1001", "WH-A"), 99999)

    def test_memory_stocktake_never_creates_negative_batch(self):
        store = Store()
        store.apply_stocktake(warehouse="WH-A", sku="SKU-1001", counted_qty=100,
                              operator="t", idem_key="count")
        self.assertEqual(store.total("SKU-1001", "WH-A"), 100)
        self.assertTrue(all(line.qty >= 0 for line in store.lines("SKU-1001", "WH-A")))


class TestConcurrency(unittest.TestCase):
    """FastAPI 线程池并发下不出错、不丢事件。"""

    def test_audit_threaded_write(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "audit.jsonl"
            log = AuditLog(path, keep=1000)
            errors: list[Exception] = []

            def worker(n: int) -> None:
                try:
                    for i in range(10):
                        log.write("t", worker=n, i=i)
                except Exception as exc:  # pragma: no cover
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(n,)) for n in range(10)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            self.assertEqual(len(log.tail), 100)
            lines = path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 100)  # 文件行数 = 事件数，无交错损坏

    def test_audit_recent_reads_persisted_history_after_restart(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "audit.jsonl"
            first = AuditLog(path, keep=5)
            first.write("nlu", operator="员工甲", text="查库存")
            first.write("tool_call", operator="员工甲", tool="query_stock")

            restarted = AuditLog(path, keep=5)
            events = restarted.recent(10)
            self.assertEqual([event["event"] for event in events], ["nlu", "tool_call"])
            self.assertEqual(events[0]["operator"], "员工甲")

    def test_agent_trace_has_hard_event_budget(self):
        audit = AuditLog(None)
        recorder = TraceRecorder(audit)
        for index in range(recorder.MAX_EVENTS):
            recorder.add("agent", "step", "ok", detail=str(index))
        with self.assertRaises(RuntimeError):
            recorder.add("agent", "overflow", "error")
        self.assertEqual(
            audit.recent(20)[-1]["event"],
            "agent_budget_exceeded",
        )

    def test_concurrent_transfers_consistent(self):
        """并发调拨后总账守恒（store 锁的正确性回归）。"""
        store = Store()
        before = sum(store.snapshot().values())

        def worker(n: int) -> None:
            try:
                store.apply_transfer(sku="SKU-1001", from_wh="WH-A", to_wh="WH-B",
                                     qty=2, operator="t", idem_key=f"c{n}")
            except Exception:
                pass  # 库存不足允许失败，总账仍应守恒

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(store.snapshot().values()), before)


class TestHttpLayer(unittest.TestCase):
    """HTTP 行为：幂等重放、历史接口、异常兜底。"""

    def setUp(self):
        import os
        self._old_audit = os.environ.get("AUDIT_PATH")
        os.environ["AUDIT_PATH"] = ""  # 测试不写文件
        from cargo_agent_lc import app as app_module
        self._app_module = app_module

    def tearDown(self):
        import os
        if self._old_audit is None:
            os.environ.pop("AUDIT_PATH", None)
        else:
            os.environ["AUDIT_PATH"] = self._old_audit

    def test_chat_replay_and_history(self):
        with TestClient(self._app()) as client:
            self.assertEqual(client.post(
                "/auth/login",
                json={"password": EMPLOYEE_PASSWORD},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)
            body = {"text": "从A仓调5箱牛奶到B仓", "session_id": "http-test"}
            r1 = client.post("/chat", json=body, headers=ORIGIN_HEADERS).json()
            r2 = client.post("/chat", json=body, headers=ORIGIN_HEADERS).json()
            self.assertEqual(r1["status"], "ok")
            self.assertEqual(r2["status"], "replayed")

            hist = client.get("/history?session_id=http-test").json()
            self.assertGreaterEqual(len(hist["history"]), 2)
            self.assertEqual(hist["history"][0]["user"], "从A仓调5箱牛奶到B仓")

    def test_dashboard_aggregates_stock_risk_and_tickets(self):
        with TestClient(self._app()) as client:
            self.assertEqual(client.post(
                "/auth/login",
                json={"password": EMPLOYEE_PASSWORD},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)
            data = client.get("/dashboard").json()
            self.assertEqual(data["summary"]["sku_count"], 1920)
            self.assertEqual(data["summary"]["category_count"], 14)
            self.assertGreater(data["summary"]["expiring_count"], 0)
            self.assertEqual(data["summary"]["pending_ticket_count"], 0)

            ticket = client.post("/chat", json={
                "text": "从A仓调600箱牛奶到B仓",
                "session_id": "dashboard-test",
            }, headers=ORIGIN_HEADERS).json()
            self.assertEqual(ticket["status"], "need_approval")
            updated = client.get("/dashboard").json()
            self.assertEqual(updated["summary"]["pending_ticket_count"], 1)
            self.assertEqual(updated["tickets"][0]["ticket_id"], ticket["ticket_id"])

    def _app(self):
        from cargo_agent_lc import app as app_module
        return app_module.app

    def test_unhandled_exception_returns_json(self):
        """制造一个路由内异常，确认返回结构化 JSON 而非 HTML 500。"""
        app = self._app()

        @app.get("/boom")
        def boom() -> None:
            raise RuntimeError("模拟崩溃")

        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.get("/boom")
            self.assertEqual(resp.status_code, 500)
            data = resp.json()
            self.assertEqual(data["status"], "error")
            self.assertIn("RuntimeError", data["reply"])


if __name__ == "__main__":
    unittest.main()
