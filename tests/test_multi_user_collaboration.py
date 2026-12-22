"""多人协作：审批意见、版本冲突和团队动态。"""
from __future__ import annotations

import os
import threading
import unittest
import uuid

from fastapi.testclient import TestClient

from cargo_agent_lc.agent import CargoAgentLC
from cargo_agent_lc.app import app
from cargo_agent_lc.store import Store


ORIGIN_HEADERS = {"Origin": "http://testserver"}
SUPERVISOR_PASSWORD = os.environ["SUPERVISOR_PASSWORD"]
EMPLOYEE_PASSWORD = os.environ["EMPLOYEE_PASSWORD"]


def _ticket_payload(operator: str = "申请人甲", operator_id: str = "user-a") -> dict:
    return {
        "intent": "transfer",
        "slots": {
            "sku": "SKU-1001",
            "from_wh": "WH-A",
            "to_wh": "WH-B",
            "qty": 5,
        },
        "operator": operator,
        "operator_id": operator_id,
        "session_id": "collaboration-session",
        "tool": "create_transfer",
        "reasons": ["测试审批"],
    }


class TestApprovalCollaboration(unittest.TestCase):
    def test_approval_comment_and_version_are_persisted(self):
        store = Store()
        agent = CargoAgentLC(store=store, model=None, audit_path=None)
        ticket_id = store.create_ticket(_ticket_payload())
        result = agent.approve(
            ticket_id,
            approver="主管乙",
            role="supervisor",
            approver_id="user-b",
            comment="核对库存后通过",
            expected_version=1,
        )
        self.assertEqual(result["status"], "ok")
        ticket = store.get_ticket(ticket_id)
        self.assertEqual(ticket["status"], "approved")
        self.assertEqual(ticket["decision_comment"], "核对库存后通过")
        self.assertEqual(ticket["decided_by_id"], "user-b")
        self.assertEqual(ticket["version"], 3)
        approval = [
            event for event in agent.audit.recent(50)
            if event.get("event") == "approval_done"
        ][-1]
        self.assertEqual(approval["comment"], "核对库存后通过")

    def test_stale_version_returns_conflict_without_changing_ticket(self):
        store = Store()
        agent = CargoAgentLC(store=store, model=None, audit_path=None)
        ticket_id = store.create_ticket(_ticket_payload())
        result = agent.reject_ticket(
            ticket_id,
            approver="主管乙",
            role="supervisor",
            approver_id="user-b",
            comment="预算不足",
            expected_version=99,
        )
        self.assertEqual(result["status"], "conflict")
        ticket = store.get_ticket(ticket_id)
        self.assertEqual(ticket["status"], "pending")
        self.assertEqual(ticket["version"], 1)

        rejected = agent.reject_ticket(
            ticket_id,
            approver="主管乙",
            role="supervisor",
            approver_id="user-b",
            comment="预算不足",
            expected_version=1,
        )
        self.assertEqual(rejected["status"], "rejected")
        ticket = store.get_ticket(ticket_id)
        self.assertEqual(ticket["decision_comment"], "预算不足")
        self.assertEqual(ticket["version"], 2)

    def test_two_supervisors_cannot_approve_same_ticket(self):
        store = Store()
        agent = CargoAgentLC(store=store, model=None, audit_path=None)
        ticket_id = store.create_ticket(_ticket_payload())
        barrier = threading.Barrier(2)
        results: list[dict] = []
        errors: list[Exception] = []
        lock = threading.Lock()

        def worker(name: str, user_id: str) -> None:
            try:
                barrier.wait(timeout=10)
                result = agent.approve(
                    ticket_id,
                    approver=name,
                    role="supervisor",
                    approver_id=user_id,
                    comment=f"{name}审批",
                    expected_version=1,
                )
                with lock:
                    results.append(result)
            except Exception as exc:  # pragma: no cover - diagnostic
                with lock:
                    errors.append(exc)

        threads = [
            threading.Thread(target=worker, args=("主管乙", "user-b")),
            threading.Thread(target=worker, args=("主管丙", "user-c")),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertEqual(errors, [])
        self.assertEqual([item["status"] for item in results].count("ok"), 1)
        self.assertEqual(len(store.orders), 1)


class TestCollaborationApi(unittest.TestCase):
    def setUp(self):
        self.client_context = TestClient(app)
        self.client = self.client_context.__enter__()
        app.state.auth.rate_limiter.clear("testclient")

    def tearDown(self):
        self.client_context.__exit__(None, None, None)

    def _supervisor_login(self) -> None:
        response = self.client.post(
            "/auth/login",
            json={"password": SUPERVISOR_PASSWORD},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(response.status_code, 200)

    def test_api_conflict_comment_and_dashboard_activity(self):
        agent = app.state.agent
        ticket_id = agent.store.create_ticket(_ticket_payload(
            operator=f"协作申请人{uuid.uuid4().hex[:6]}",
            operator_id=f"user-{uuid.uuid4().hex[:8]}",
        ))
        self._supervisor_login()

        conflict = self.client.post(
            "/approve",
            json={
                "ticket_id": ticket_id,
                "comment": "越权旧版本",
                "expected_version": 99,
            },
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.json()["status"], "conflict")

        approved = self.client.post(
            "/approve",
            json={
                "ticket_id": ticket_id,
                "comment": "库存核对通过",
                "expected_version": 1,
            },
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(approved.json()["status"], "ok")

        dashboard = self.client.get("/dashboard").json()
        collaboration = dashboard["collaboration"]
        self.assertGreaterEqual(collaboration["active_user_count"], 1)
        self.assertTrue(any(
            item["operator"] == "主管"
            for item in collaboration["active_users"]
        ))
        self.assertTrue(any(
            item["ticket"] == ticket_id
            and item["comment"] == "库存核对通过"
            for item in collaboration["recent_decisions"]
        ))
        self.assertTrue(any(
            item.get("order")
            for item in collaboration["inventory_changes"]
        ))

    def test_employee_sees_only_own_ticket_history(self):
        employee = self.client
        login = employee.post(
            "/auth/login",
            json={"password": EMPLOYEE_PASSWORD},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(login.status_code, 200)
        agent = app.state.agent
        own = agent.store.create_ticket(_ticket_payload("员工", "legacy-user"))
        other = agent.store.create_ticket(_ticket_payload("其他员工", "other-user"))
        agent.store.close_ticket(other, "rejected", "主管")
        response = employee.get("/tickets/history")
        self.assertEqual(response.status_code, 200)
        ids = {row["ticket_id"] for row in response.json()["rows"]}
        self.assertIn(own, ids)
        self.assertNotIn(other, ids)


if __name__ == "__main__":
    unittest.main()
