"""主管审批收件箱 API 与权限回归。"""
from __future__ import annotations

import unittest
import uuid

from fastapi.testclient import TestClient

from cargo_agent_lc.app import app


ORIGIN = {"Origin": "http://testserver"}
PASSWORD = "approval-inbox-password"


class TestApprovalInbox(unittest.TestCase):
    def setUp(self):
        self.ctx = TestClient(app)
        self.client = self.ctx.__enter__()
        self.auth = app.state.auth
        self.auth.rate_limiter.clear("testclient")

    def tearDown(self):
        self.ctx.__exit__(None, None, None)

    def _user(self, role: str, warehouses=None):
        name = f"{'审批' if role == 'supervisor' else '员工'}{uuid.uuid4().hex[:8]}"
        return self.auth.users.create_user(name, PASSWORD, role, warehouses=warehouses)

    def _login(self, nickname: str):
        response = self.client.post(
            "/auth/login",
            json={"nickname": nickname, "password": PASSWORD},
            headers=ORIGIN,
        )
        self.assertEqual(response.status_code, 200, response.text)

    def _logout(self):
        self.client.post("/auth/logout", headers=ORIGIN, follow_redirects=False)

    def test_inbox_is_supervisor_only_and_page_entry_redirects(self):
        employee = self._user("warehouse_keeper", ["WH-A", "WH-B"])
        supervisor = self._user("supervisor", ["WH-A", "WH-B"])
        self.assertEqual(self.client.get("/approvals/inbox").status_code, 401)
        self.assertEqual(self.client.get("/approvals/summary").status_code, 401)
        self._login(employee.nickname)
        self.assertEqual(self.client.get("/approvals/inbox").status_code, 403)
        self.assertEqual(self.client.get("/approvals/summary").status_code, 403)
        self.assertEqual(self.client.get("/approvals", follow_redirects=False).status_code, 403)
        self._logout()
        self._login(supervisor.nickname)
        entry = self.client.get("/approvals", follow_redirects=False)
        self.assertEqual(entry.status_code, 303)
        self.assertEqual(entry.headers["location"], "/?open=approvals")
        self.assertEqual(self.client.get("/static/js/approvals.js").status_code, 200)
        self.assertEqual(self.client.get("/static/css/approvals.css").status_code, 200)

    def test_scopes_search_warehouse_and_designated_visibility(self):
        employee = self._user("warehouse_keeper", ["WH-A", "WH-B"])
        assigned = self._user("supervisor", ["WH-A", "WH-B"])
        other = self._user("supervisor", ["WH-A", "WH-B"])
        self._login(employee.nickname)
        designated = self.client.post(
            "/chat",
            json={
                "text": "从A仓调120箱牛奶到B仓",
                "session_id": "inbox-designated",
                "approver_id": assigned.id,
            },
            headers=ORIGIN,
        ).json()
        auto = self.client.post(
            "/chat",
            json={"text": "从A仓调120箱牛奶到B仓", "session_id": "inbox-auto"},
            headers=ORIGIN,
        ).json()
        self.assertEqual(designated["status"], "need_approval")
        self.assertEqual(auto["status"], "need_approval")
        self._logout()

        self._login(assigned.nickname)
        mine = self.client.get("/approvals/inbox?scope=pending_for_me").json()
        ids = {item["ticket_id"] for item in mine["items"]}
        self.assertIn(designated["ticket_id"], ids)
        self.assertIn(auto["ticket_id"], ids)
        self.assertEqual(mine["summary"]["pending_for_me"], 2)
        designated_view = next(
            item for item in mine["items"]
            if item["ticket_id"] == designated["ticket_id"]
        )
        self.assertTrue(designated_view["can_approve"])
        self.assertEqual(designated_view["access_label"], "等待你审批")
        searched = self.client.get(
            f"/approvals/inbox?scope=pending_all&q={designated['ticket_id']}"
        ).json()
        self.assertEqual([item["ticket_id"] for item in searched["items"]],
                         [designated["ticket_id"]])
        self.assertEqual(searched["items"][0]["product_name"], "全脂牛奶 250ml×24")
        self.assertIn("WH-A", searched["items"][0]["warehouses"])
        self._logout()

        self._login(other.nickname)
        other_mine = self.client.get("/approvals/inbox?scope=pending_for_me").json()
        other_ids = {item["ticket_id"] for item in other_mine["items"]}
        self.assertNotIn(designated["ticket_id"], other_ids)
        self.assertIn(auto["ticket_id"], other_ids)
        team = self.client.get("/approvals/inbox?scope=pending_all").json()
        readonly = next(
            item for item in team["items"]
            if item["ticket_id"] == designated["ticket_id"]
        )
        self.assertFalse(readonly["can_approve"])
        self.assertFalse(readonly["can_reject"])
        self.assertTrue(readonly["can_reassign"])
        self.assertIn(assigned.nickname, readonly["access_label"])
        self.assertEqual(team["summary"]["pending_all"], 2)


if __name__ == "__main__":
    unittest.main()
