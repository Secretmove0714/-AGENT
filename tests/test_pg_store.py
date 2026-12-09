"""PostgreSQL 数据层回归。需要运行中的 PG：DB_URL 环境变量或默认 localhost。

    docker run -d --name cargo-pg -e POSTGRES_USER=cargo -e POSTGRES_PASSWORD=cargo123 \
        -e POSTGRES_DB=cargo -p 5432:5432 postgres:16-alpine
"""
from __future__ import annotations

import os
import threading
import unittest

DSN = os.getenv("DB_URL", "postgresql://cargo:cargo123@localhost:5432/cargo")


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
                         " approvals, idem_cache, seq_counters, sessions")
        self.store._seed_if_empty(seed=True)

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


if __name__ == "__main__":
    unittest.main()
