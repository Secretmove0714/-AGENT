"""本地 RAG 知识库检索、Agent 路由和 HTTP 权限测试。"""
from __future__ import annotations

import os
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from cargo_agent_lc import CargoAgentLC, Store
from cargo_agent_lc.app import app
from cargo_agent_lc.knowledge import KnowledgeBase


ROOT = Path(__file__).resolve().parents[1]
ORIGIN_HEADERS = {"Origin": "http://testserver"}
EMPLOYEE_PASSWORD = os.environ["EMPLOYEE_PASSWORD"]
SUPERVISOR_PASSWORD = os.environ["SUPERVISOR_PASSWORD"]


class TestKnowledgeRetrieval(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.knowledge = KnowledgeBase(ROOT / "knowledge")

    def test_knowledge_documents_are_indexed(self) -> None:
        status = self.knowledge.status()
        self.assertGreaterEqual(status["documents"], 4)
        self.assertGreaterEqual(status["chunks"], 10)
        self.assertIn("审批与安全规则.md", status["sources"])

    def test_chinese_question_returns_cited_chunks(self) -> None:
        hits = self.knowledge.search("库存不足怎么处理", top_k=3)
        self.assertTrue(hits)
        self.assertTrue(any("库存不足" in hit["text"] for hit in hits))
        self.assertTrue(all(hit["source"].endswith(".md") for hit in hits))

    def test_fefo_question_retrieves_rule(self) -> None:
        hits = self.knowledge.search("FEFO 是什么规则", top_k=3)
        self.assertTrue(hits)
        self.assertTrue(any("FEFO" in hit["text"] or "先到期先出" in hit["text"]
                            for hit in hits))

    def test_unknown_question_does_not_invent_answer(self) -> None:
        payload = self.knowledge.retrieval_payload(
            "量子传送机的维修步骤", top_k=3
        )
        self.assertEqual(payload["data"]["results"], [])
        self.assertIn("没有检索到", payload["data"]["answer"])


class TestKnowledgeAgent(unittest.TestCase):
    def test_knowledge_query_uses_knowledge_agent(self) -> None:
        agent = CargoAgentLC(store=Store(), model=None, audit_path=None)
        result = agent.handle("库存不足怎么处理", "knowledge")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["intent"], "knowledge")
        self.assertEqual(result["path"], "multi_rule")
        self.assertEqual(result["agents"], [
            "orchestrator_agent", "knowledge_agent",
        ])
        self.assertIn("库存不足", result["reply"])
        self.assertIn("来源：", result["reply"])

    def test_fefo_question_is_classified_as_knowledge(self) -> None:
        agent = CargoAgentLC(store=Store(), model=None, audit_path=None)
        result = agent.handle("FEFO是什么规则", "knowledge-fefo")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["intent"], "knowledge")
        self.assertIn("先到期先出", result["reply"])

    def test_approval_question_does_not_enter_transfer_flow(self) -> None:
        agent = CargoAgentLC(store=Store(), model=None, audit_path=None)
        before = agent.store.snapshot()
        result = agent.handle("调拨需要哪些审批", "knowledge-approval")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["intent"], "knowledge")
        self.assertIn("审批", result["reply"])
        self.assertEqual(agent.store.snapshot(), before)


class TestKnowledgeHttp(unittest.TestCase):
    def setUp(self) -> None:
        self.context = TestClient(app)
        self.client = self.context.__enter__()
        app.state.auth.rate_limiter.clear("testclient")

    def tearDown(self) -> None:
        self.context.__exit__(None, None, None)

    def _login(self, password: str) -> None:
        response = self.client.post(
            "/auth/login", json={"password": password}, headers=ORIGIN_HEADERS
        )
        self.assertEqual(response.status_code, 200)

    def test_knowledge_api_requires_login(self) -> None:
        self.assertEqual(
            self.client.get("/knowledge/status").status_code,
            401,
        )
        self.assertEqual(
            self.client.get("/knowledge/search?q=FEFO").status_code,
            401,
        )

    def test_employee_can_search_but_cannot_reload(self) -> None:
        self._login(EMPLOYEE_PASSWORD)
        status = self.client.get("/knowledge/status")
        self.assertEqual(status.status_code, 200)
        self.assertGreaterEqual(status.json()["documents"], 4)
        search = self.client.get("/knowledge/search?q=FEFO&top_k=2")
        self.assertEqual(search.status_code, 200)
        self.assertTrue(search.json()["data"]["results"])
        self.assertEqual(
            self.client.post(
                "/knowledge/reload", headers=ORIGIN_HEADERS
            ).status_code,
            403,
        )

    def test_supervisor_can_reload(self) -> None:
        self._login(SUPERVISOR_PASSWORD)
        response = self.client.post(
            "/knowledge/reload", headers=ORIGIN_HEADERS
        )
        self.assertEqual(response.status_code, 200)
        self.assertGreaterEqual(response.json()["chunks"], 10)


if __name__ == "__main__":
    unittest.main(verbosity=2)
