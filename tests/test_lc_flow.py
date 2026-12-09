"""回归测试：领域行为（与手写版共用语义）+ LangChain agent 图本身的离线验证。"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cargo_agent_lc import CargoAgentLC, Store  # noqa: E402
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel  # noqa: E402
from langchain_core.messages import AIMessage  # noqa: E402


class ScriptedModel(GenericFakeChatModel):
    """按脚本吐消息的假模型：离线验证 agent 图的 tool-calling 循环。"""

    def bind_tools(self, tools, **kwargs):
        return self


def make_agent(**kwargs) -> CargoAgentLC:
    model = kwargs.pop("model", None)
    return CargoAgentLC(store=Store(), model=model, audit_path=None, **kwargs)


class TestReadPath(unittest.TestCase):
    def setUp(self) -> None:
        self.agent = make_agent()

    def test_query_stock(self) -> None:
        result = self.agent.handle("查一下A仓的牛奶还有多少", "s")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["path"], "multi_rule")
        self.assertEqual(result["slots"]["sku"], "SKU-1001")
        self.assertIn("820", result["reply"])

    def test_alert_lists_expiring_batches(self) -> None:
        result = self.agent.handle("哪些货快过期了", "s")
        self.assertEqual(result["status"], "ok")
        self.assertIn("M2409", result["reply"])
        self.assertIn("Y2411", result["reply"])

    def test_seed_catalog_has_expanded_product_mix(self) -> None:
        self.assertEqual(len(self.agent.store.catalog), 1920)
        categories = {info.category for info in self.agent.store.catalog.values()}
        self.assertEqual(len(categories), 14)
        self.assertEqual(len(self.agent.store.lines()), 3960)
        self.assertEqual(sum(self.agent.store.snapshot().values()), 1_415_200)
        self.assertEqual(self.agent.store.find_sku("牛奶"), "SKU-1001")
        self.assertEqual(self.agent.store.find_sku("牛奶系列02"), "SKU-20000")

    def test_new_product_alias_is_queryable(self) -> None:
        result = self.agent.handle("查一下B仓的苏打饼干还有多少", "s")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["slots"]["sku"], "SKU-1005")
        self.assertIn("160", result["reply"])

    def test_unknown_intent_without_model_asks_for_help(self) -> None:
        result = self.agent.handle("今天天气怎么样", "s")
        self.assertEqual(result["status"], "clarify")
        self.assertIn("查库存", result["reply"])


class TestWritePath(unittest.TestCase):
    def setUp(self) -> None:
        self.agent = make_agent()

    def test_transfer_moves_stock_and_passes_verify(self) -> None:
        result = self.agent.handle("从A仓调60箱牛奶到B仓", "s")
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["verify"]["passed"])
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), 760)
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-B"), 180)

    def test_fefo_picks_earliest_expiry_first(self) -> None:
        result = self.agent.handle("从A仓调400箱牛奶到B仓", "s", role="supervisor")
        allocation = result["results"][0]["data"]["allocation"]
        self.assertEqual(allocation[0]["batch"], "M2409")
        self.assertEqual(allocation[0]["qty"], 320)
        self.assertEqual(allocation[1]["batch"], "M2410")
        self.assertEqual(allocation[1]["qty"], 80)

    def test_inbound_creates_batch(self) -> None:
        result = self.agent.handle("入库100箱洗衣液到A仓", "s")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(self.agent.store.total("SKU-1004", "WH-A"), 250)

    def test_stocktake_without_count_returns_book_list(self) -> None:
        result = self.agent.handle("盘点A仓", "s")
        self.assertEqual(result["status"], "ok")
        self.assertIn("账面盘点清单", result["reply"])

    def test_stocktake_parses_count_and_different_counts_are_not_replayed(self) -> None:
        first = self.agent.handle("盘点A仓，牛奶实盘800箱", "s")
        self.assertEqual(first["status"], "ok")
        self.assertIn("盘亏", first["reply"])
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), 800)

        second = self.agent.handle("盘点A仓，牛奶实盘790箱", "s")
        self.assertEqual(second["status"], "ok")
        self.assertFalse(second["replayed"])
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), 790)

    def test_large_stocktake_adjustment_requires_approval(self) -> None:
        result = self.agent.handle("盘点A仓，牛奶实盘1000箱", "s")
        self.assertEqual(result["status"], "need_approval")
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), 820)

    def test_unknown_stock_query_does_not_silently_query_everything(self) -> None:
        result = self.agent.handle("查一下SKU-9999库存", "s")
        self.assertEqual(result["status"], "error")
        self.assertIn("无法识别商品", result["reply"])
        self.assertNotIn("SKU-1001", result["reply"])


class TestGuards(unittest.TestCase):
    def setUp(self) -> None:
        self.agent = make_agent()

    def test_idempotent_replay_does_not_double_deduct(self) -> None:
        self.agent.handle("从A仓调60箱牛奶到B仓", "s")
        before = self.agent.store.total("SKU-1001", "WH-A")
        replay = self.agent.handle("从A仓调60箱牛奶到B仓", "s")
        self.assertTrue(replay["replayed"])
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), before)

    def test_insufficient_stock_is_blocked_without_side_effect(self) -> None:
        before = self.agent.store.snapshot()
        result = self.agent.handle("从A仓出库900箱牛奶", "s")
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(self.agent.store.snapshot(), before)

    def test_same_warehouse_transfer_is_blocked(self) -> None:
        result = self.agent.handle("从A仓调10箱牛奶到A仓", "s")
        self.assertEqual(result["status"], "rejected")

    def test_overflow_requires_approval_then_runs(self) -> None:
        result = self.agent.handle("从A仓调600箱牛奶到B仓", "s", role="warehouse_keeper")
        self.assertEqual(result["status"], "need_approval")
        ticket = result["ticket_id"]
        self.assertIsNotNone(ticket)
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), 820)

        done = self.agent.approve(ticket, approver="张主管", role="supervisor")
        self.assertEqual(done["status"], "ok")
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), 220)
        self.assertEqual(done["agents"], [
            "orchestrator_agent", "warehouse_operations_agent",
            "risk_control_agent", "execution_service",
        ])

    def test_approval_does_not_rerun_when_stock_changed(self) -> None:
        result = self.agent.handle("从A仓调600箱牛奶到B仓", "s")
        ticket = result["ticket_id"]
        self.agent.handle("从A仓出库700箱牛奶", "other", role="admin")
        done = self.agent.approve(ticket, approver="张主管", role="supervisor")
        self.assertEqual(done["status"], "rejected")

    def test_non_privileged_role_cannot_approve(self) -> None:
        result = self.agent.handle("从A仓调600箱牛奶到B仓", "s")
        denied = self.agent.approve(result["ticket_id"], approver="小李", role="warehouse_keeper")
        self.assertEqual(denied["status"], "error")

    def test_reject_requires_permission_and_closes_only_once(self) -> None:
        result = self.agent.handle("从A仓调600箱牛奶到B仓", "s")
        ticket = result["ticket_id"]
        denied = self.agent.reject_ticket(ticket, "小李", "warehouse_keeper")
        self.assertEqual(denied["status"], "error")
        self.assertEqual(self.agent.store.get_ticket(ticket)["status"], "pending")

        rejected = self.agent.reject_ticket(ticket, "张主管", "supervisor")
        self.assertEqual(rejected["status"], "rejected")
        again = self.agent.reject_ticket(ticket, "张主管", "supervisor")
        self.assertEqual(again["status"], "error")

    def test_missing_slot_is_asked_then_merged(self) -> None:
        first = self.agent.handle("调60箱牛奶到B仓", "s")
        self.assertEqual(first["status"], "clarify")
        self.assertIn("调出仓", first["reply"])
        second = self.agent.handle("从A仓", "s")
        self.assertEqual(second["status"], "ok")
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-B"), 180)

    def test_audit_trail_is_written(self) -> None:
        self.agent.handle("从A仓调60箱牛奶到B仓", "s")
        events = [e["event"] for e in self.agent.audit.recent(20)]
        for expected in ("nlu", "risk", "tool_call", "verify"):
            self.assertIn(expected, events)


class TestLangChainAgentGraph(unittest.TestCase):
    """用脚本化假模型离线验证 create_agent 的 tool-calling 循环。"""

    def _scripted(self, *messages) -> ScriptedModel:
        return ScriptedModel(messages=iter(list(messages)))

    def test_agent_path_fills_missing_slot_and_executes(self) -> None:
        model = self._scripted(
            AIMessage(content="", tool_calls=[{
                "name": "create_transfer",
                "args": {"sku": "牛奶", "from_wh": "A仓", "to_wh": "B仓", "qty": 60},
                "id": "call_1",
            }]),
            AIMessage(content="已完成调拨。"),
        )
        agent = make_agent(model=model)
        # 规则解析缺「调出仓」→ 走 agent 图，由模型填参
        result = agent.handle("调60箱牛奶到B仓", "s")
        self.assertEqual(result["path"], "multi_model")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["agents"], [
            "orchestrator_agent", "warehouse_operations_agent",
            "risk_control_agent", "execution_service",
        ])
        self.assertTrue(result["verify"]["passed"])
        self.assertEqual(agent.store.total("SKU-1001", "WH-A"), 760)
        self.assertEqual(agent.store.total("SKU-1001", "WH-B"), 180)

    def test_agent_path_cannot_bypass_risk_gate(self) -> None:
        model = self._scripted(
            AIMessage(content="", tool_calls=[{
                "name": "create_transfer",
                "args": {"sku": "SKU-1001", "from_wh": "WH-A", "to_wh": "WH-A", "qty": 10},
                "id": "call_1",
            }]),
            AIMessage(content="完成。"),
        )
        agent = make_agent(model=model)
        result = agent.handle("从A仓调10箱牛奶到A仓", "s")
        self.assertEqual(result["status"], "rejected")
        self.assertNotIn("execution_service", result["agents"])
        self.assertEqual(agent.store.total("SKU-1001", "WH-A"), 820)

    def test_agent_path_blocked_by_quota_creates_ticket(self) -> None:
        model = self._scripted(
            AIMessage(content="", tool_calls=[{
                "name": "create_transfer",
                "args": {"sku": "SKU-1001", "from_wh": "WH-A", "to_wh": "WH-B", "qty": 600},
                "id": "call_1",
            }]),
            AIMessage(content="已提交审批。"),
        )
        agent = make_agent(model=model)
        result = agent.handle("从A仓调600箱牛奶到B仓", "s", role="warehouse_keeper")
        self.assertEqual(result["status"], "need_approval")
        self.assertNotIn("execution_service", result["agents"])
        self.assertEqual(agent.store.total("SKU-1001", "WH-A"), 820)

    def test_model_outage_falls_back_to_rule_behaviour(self) -> None:
        class BrokenModel:
            def bind_tools(self, tools, **kwargs):
                raise RuntimeError("网关超时")

        agent = make_agent(model=BrokenModel())
        result = agent.handle("调60箱牛奶到B仓", "s")
        self.assertEqual(result["status"], "clarify")
        self.assertIn("模型暂不可用", result["reply"])
        self.assertEqual(agent.store.total("SKU-1001", "WH-A"), 820)


class TestMultiAgentBoundaries(unittest.TestCase):
    def setUp(self) -> None:
        self.agent = make_agent()

    def test_query_only_uses_read_agent(self) -> None:
        result = self.agent.handle("查一下A仓的牛奶还有多少", "ma-query")
        self.assertEqual(result["architecture"], "multi_agent")
        self.assertEqual(result["agents"], ["orchestrator_agent", "inventory_query_agent"])
        self.assertNotIn("execution_service", result["agents"])
        self.assertTrue(all(event["trace_id"] == result["trace"][0]["trace_id"]
                            for event in result["trace"]))

    def test_transfer_uses_full_handoff_chain(self) -> None:
        result = self.agent.handle("从A仓调20箱牛奶到B仓", "ma-transfer")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["agents"], [
            "orchestrator_agent", "warehouse_operations_agent",
            "risk_control_agent", "execution_service",
        ])
        actions = [(event["agent"], event["action"]) for event in result["trace"]]
        self.assertIn(("warehouse_operations_agent", "proposal_created"), actions)
        self.assertIn(("risk_control_agent", "decision"), actions)
        self.assertIn(("execution_service", "execution_completed"), actions)

    def test_rejected_action_never_reaches_executor(self) -> None:
        result = self.agent.handle("从A仓调10箱牛奶到A仓", "ma-reject")
        self.assertEqual(result["status"], "rejected")
        self.assertNotIn("execution_service", result["agents"])

    def test_approval_action_never_reaches_executor_before_human_approval(self) -> None:
        result = self.agent.handle("从A仓调120箱牛奶到B仓", "ma-approval")
        self.assertEqual(result["status"], "need_approval")
        self.assertNotIn("execution_service", result["agents"])
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), 820)

    def test_agent_permissions_match_work_allocation(self) -> None:
        catalog = self.agent.multi_agent.agent_catalog()
        self.assertFalse(catalog["inventory_query_agent"]["can_write"])
        self.assertFalse(catalog["warehouse_operations_agent"]["can_write"])
        self.assertFalse(catalog["risk_control_agent"]["can_write"])
        self.assertTrue(catalog["execution_service"]["can_write"])

    def test_model_tools_only_create_proposals(self) -> None:
        from cargo_agent_lc.multi_agent import build_resolution_tools

        session = self.agent.memory.get("ma-proposal")
        ctx = self.agent._ctx(session, "tester", "warehouse_keeper")
        tools = {tool.name: tool for tool in build_resolution_tools(ctx)}
        before = self.agent.store.total("SKU-1001", "WH-A")
        payload = json.loads(tools["create_transfer"].invoke({
            "sku": "牛奶", "from_wh": "A仓", "to_wh": "B仓", "qty": 10,
        }))
        self.assertEqual(payload["status"], "proposed")
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), before)

    def test_agent_trace_is_written_to_audit(self) -> None:
        result = self.agent.handle("从A仓调5箱牛奶到B仓", "ma-audit")
        trace_events = [event for event in self.agent.audit.recent(50)
                        if event["event"] == "agent_trace"
                        and event["trace_id"] == result["trace"][0]["trace_id"]]
        self.assertEqual(len(trace_events), len(result["trace"]))

if __name__ == "__main__":
    unittest.main(verbosity=2)
