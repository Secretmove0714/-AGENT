"""指定审批人：资格、创建、强制授权、改派和持久化。"""
from __future__ import annotations

import os
import tempfile
import unittest
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from cargo_agent_lc.app import app
from cargo_agent_lc.store import Store


ORIGIN_HEADERS = {"Origin": "http://testserver"}
PASSWORD = "designated-approver-password"
EMPLOYEE_PASSWORD = os.environ["EMPLOYEE_PASSWORD"]


class TestDesignatedApproverApi(unittest.TestCase):
    def setUp(self):
        self.client_context = TestClient(app)
        self.client = self.client_context.__enter__()
        app.state.auth.rate_limiter.clear("testclient")
        self.auth = app.state.auth
        self.agent = app.state.agent

    def tearDown(self):
        self.client_context.__exit__(None, None, None)

    def _create_user(
        self,
        role: str,
        warehouses: tuple[str, ...] | list[str] | None,
        *,
        status: str = "active",
    ):
        nickname = f"{'主管' if role == 'supervisor' else '员工'}{uuid.uuid4().hex[:8]}"
        user = self.auth.users.create_user(
            nickname,
            PASSWORD,
            role,
            warehouses=warehouses,
        )
        if status != "active":
            self.auth.users.set_status(user.id, status)
            user = self.auth.users.get(user.id)
        return user

    def _login_account(self, nickname: str) -> None:
        response = self.client.post(
            "/auth/login",
            json={"nickname": nickname, "password": PASSWORD},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(response.status_code, 200, response.text)

    def _logout(self) -> None:
        response = self.client.post(
            "/auth/logout",
            headers=ORIGIN_HEADERS,
            follow_redirects=False,
        )
        self.assertIn(response.status_code, {200, 303})

    def test_eligible_endpoint_filters_role_status_self_and_warehouses(self):
        requester = self._create_user("supervisor", ["WH-A", "WH-B"])
        allowed = self._create_user("supervisor", ["WH-A", "WH-B"])
        partial = self._create_user("supervisor", ["WH-B"])
        employee = self._create_user("warehouse_keeper", ["WH-A", "WH-B"])
        disabled = self._create_user("supervisor", ["WH-A", "WH-B"], status="disabled")
        self._login_account(requester.nickname)

        all_rows = self.client.get("/approvers/eligible").json()["rows"]
        ids = {row["user_id"] for row in all_rows}
        self.assertIn(allowed.id, ids)
        self.assertIn(partial.id, ids)
        self.assertNotIn(requester.id, ids)
        self.assertNotIn(employee.id, ids)
        self.assertNotIn(disabled.id, ids)
        for row in all_rows:
            self.assertNotIn("password_hash", row)

        filtered = self.client.get(
            "/approvers/eligible?warehouses=WH-A,WH-B"
        ).json()["rows"]
        self.assertIn(allowed.id, {row["user_id"] for row in filtered})
        self.assertNotIn(partial.id, {row["user_id"] for row in filtered})

    def test_designated_ticket_only_accepts_assigned_supervisor(self):
        employee = self._create_user("warehouse_keeper", ["WH-A", "WH-B"])
        assigned = self._create_user("supervisor", ["WH-A", "WH-B"])
        other = self._create_user("supervisor", ["WH-A", "WH-B"])
        self._login_account(employee.nickname)

        response = self.client.post(
            "/chat",
            json={
                "text": "从A仓调120箱牛奶到B仓",
                "session_id": "designated-chat",
                "approver_id": assigned.id,
            },
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["status"], "need_approval")
        self.assertEqual(payload["assignment_mode"], "designated")
        self.assertEqual(payload["assigned_approver_id"], assigned.id)
        self.assertEqual(payload["assigned_approver_name"], assigned.nickname)
        ticket_id = payload["ticket_id"]
        ticket = self.agent.store.get_ticket(ticket_id)
        self.assertEqual(ticket["assignment_mode"], "designated")
        self.assertEqual(ticket["assigned_approver_id"], assigned.id)
        self.assertTrue(ticket["assigned_at"])
        before = self.agent.store.total("SKU-1001", "WH-A")

        self._logout()
        self._login_account(other.nickname)
        denied = self.client.post(
            "/approve",
            json={"ticket_id": ticket_id, "expected_version": 1},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(denied.status_code, 403)
        self.assertIn(assigned.nickname, denied.json()["reply"])
        denied_reject = self.client.post(
            "/reject",
            json={
                "ticket_id": ticket_id,
                "comment": "尝试越权驳回",
                "expected_version": 1,
            },
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(denied_reject.status_code, 403)
        self.assertEqual(self.agent.store.total("SKU-1001", "WH-A"), before)
        self.assertEqual(self.agent.store.get_ticket(ticket_id)["status"], "pending")

        self._logout()
        self._login_account(assigned.nickname)
        approved = self.client.post(
            "/approve",
            json={
                "ticket_id": ticket_id,
                "comment": "指定审批通过",
                "expected_version": 1,
            },
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()["status"], "ok")
        self.assertLess(self.agent.store.total("SKU-1001", "WH-A"), before)

    def test_invalid_or_out_of_scope_approver_cannot_create_ticket(self):
        employee = self._create_user("warehouse_keeper", ["WH-A", "WH-B"])
        other_employee = self._create_user("warehouse_keeper", ["WH-A", "WH-B"])
        only_b = self._create_user("supervisor", ["WH-B"])
        disabled = self._create_user("supervisor", ["WH-A", "WH-B"], status="disabled")
        self._login_account(employee.nickname)
        initial_tickets = len(self.agent.store.list_tickets(1000))

        cases = [
            (employee.id, 403),
            ("0" * 32, 404),
            (other_employee.id, 403),
            (only_b.id, 403),
            (disabled.id, 403),
        ]
        for approver_id, expected_status in cases:
            with self.subTest(approver_id=approver_id):
                response = self.client.post(
                    "/chat",
                    json={
                        "text": "从A仓调120箱牛奶到B仓",
                        "session_id": f"invalid-{uuid.uuid4().hex}",
                        "approver_id": approver_id,
                    },
                    headers=ORIGIN_HEADERS,
                )
                self.assertEqual(response.status_code, expected_status, response.text)
        self.assertEqual(
            len(self.agent.store.list_tickets(1000)),
            initial_tickets,
        )

    def test_auto_assignment_preserves_any_supervisor_mode(self):
        employee = self._create_user("warehouse_keeper", ["WH-A", "WH-B"])
        self._login_account(employee.nickname)
        response = self.client.post(
            "/chat",
            json={
                "text": "从A仓调120箱牛奶到B仓",
                "session_id": "auto-assignment",
            },
            headers=ORIGIN_HEADERS,
        )
        payload = response.json()
        self.assertEqual(payload["status"], "need_approval")
        ticket = self.agent.store.get_ticket(payload["ticket_id"])
        self.assertEqual(ticket["assignment_mode"], "any")
        self.assertIsNone(ticket["assigned_approver_id"])

    def test_supervisor_can_reassign_with_version_lock(self):
        employee = self._create_user("warehouse_keeper", ["WH-A", "WH-B"])
        first = self._create_user("supervisor", ["WH-A", "WH-B"])
        second = self._create_user("supervisor", ["WH-A", "WH-B"])
        self._login_account(employee.nickname)
        created = self.client.post(
            "/chat",
            json={
                "text": "从A仓调120箱牛奶到B仓",
                "session_id": "reassign",
                "approver_id": first.id,
            },
            headers=ORIGIN_HEADERS,
        ).json()
        ticket_id = created["ticket_id"]
        self._logout()
        self._login_account(first.nickname)

        stale = self.client.post(
            f"/tickets/{ticket_id}/assign",
            json={
                "approver_id": second.id,
                "expected_version": 99,
                "reason": "原审批人无法及时处理",
            },
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(stale.status_code, 409)
        reassigned = self.client.post(
            f"/tickets/{ticket_id}/assign",
            json={
                "approver_id": second.id,
                "expected_version": 1,
                "reason": "原审批人无法及时处理",
            },
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(reassigned.status_code, 200, reassigned.text)
        ticket = reassigned.json()["ticket"]
        self.assertEqual(ticket["assigned_approver_id"], second.id)
        self.assertEqual(ticket["version"], 2)
        denied = self.client.post(
            "/approve",
            json={"ticket_id": ticket_id, "expected_version": 2},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(denied.status_code, 403)

        self._logout()
        self._login_account(second.nickname)
        approved = self.client.post(
            "/approve",
            json={"ticket_id": ticket_id, "expected_version": 2},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()["status"], "ok")


class TestDesignatedApproverPersistence(unittest.TestCase):
    def test_snapshot_keeps_assigned_approver(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "snapshot.json"
            store = Store(snapshot_path=path)
            assignment = {
                "assignment_mode": "designated",
                "assigned_approver_id": "a" * 32,
                "assigned_approver_name": "王主管",
                "assigned_by_id": "b" * 32,
            }
            ticket_id = store.create_ticket(
                {"intent": "outbound", "slots": {}},
                assignment=assignment,
            )
            reloaded = Store(snapshot_path=path)
            ticket = reloaded.get_ticket(ticket_id)
            self.assertEqual(ticket["assignment_mode"], "designated")
            self.assertEqual(ticket["assigned_approver_id"], "a" * 32)
            self.assertEqual(ticket["assigned_approver_name"], "王主管")

            updated = reloaded.assign_ticket(
                ticket_id,
                approver_id="c" * 32,
                approver_name="李主管",
                assigned_by_id="a" * 32,
                reason="值班调整",
                expected_version=1,
            )
            self.assertTrue(updated)
            ticket = reloaded.get_ticket(ticket_id)
            self.assertEqual(ticket["assigned_approver_name"], "李主管")
            self.assertEqual(ticket["reassignment_reason"], "值班调整")
            self.assertEqual(ticket["version"], 2)


if __name__ == "__main__":
    unittest.main()
