"""密码登录、Session、权限和 CSRF 回归测试。"""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from cargo_agent_lc.app import app
from cargo_agent_lc.auth import AuthConfig, AuthConfigurationError, SESSION_COOKIE


EMPLOYEE_PASSWORD = os.environ["EMPLOYEE_PASSWORD"]
SUPERVISOR_PASSWORD = os.environ["SUPERVISOR_PASSWORD"]
ORIGIN_HEADERS = {"Origin": "http://testserver"}


def login(client: TestClient, password: str):
    return client.post(
        "/auth/login",
        json={"password": password},
        headers=ORIGIN_HEADERS,
    )


class TestAuthentication(unittest.TestCase):
    def setUp(self) -> None:
        self.client_context = TestClient(app)
        self.client = self.client_context.__enter__()
        app.state.auth.rate_limiter.clear("testclient")

    def tearDown(self) -> None:
        self.client_context.__exit__(None, None, None)

    def test_unauthenticated_dashboard_returns_401_json(self) -> None:
        response = self.client.get("/dashboard")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {
            "status": "unauthorized",
            "reply": "请先登录",
        })

    def test_unauthenticated_home_redirects_to_login(self) -> None:
        response = self.client.get("/", follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["location"], "/login")

    def test_all_business_endpoints_require_login(self) -> None:
        get_paths = ["/history", "/stock", "/dashboard", "/tickets",
                     "/tools", "/agents", "/audit", "/knowledge/status",
                     "/knowledge/search?q=FEFO"]
        for path in get_paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json()["reply"], "请先登录")

        post_cases = [
            ("/chat", {"text": "查库存", "session_id": "unauth"}),
            ("/approve", {"ticket_id": "fake"}),
            ("/reject", {"ticket_id": "fake"}),
        ]
        for path, body in post_cases:
            with self.subTest(path=path):
                response = self.client.post(path, json=body, headers=ORIGIN_HEADERS)
                self.assertEqual(response.status_code, 401)

        self.assertEqual(
            self.client.get("/static/index.html", follow_redirects=False).status_code,
            303,
        )

    def test_wrong_password_is_uniform_and_sets_no_cookie(self) -> None:
        response = login(self.client, "definitely-wrong-password")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["reply"], "密码错误")
        self.assertNotIn(SESSION_COOKIE, response.cookies)
        self.assertNotIn("set-cookie", {key.lower() for key in response.headers})

    def test_malformed_login_does_not_echo_password(self) -> None:
        response = self.client.post(
            "/auth/login",
            json={"password": 123456789, "role": "supervisor"},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["reply"], "密码错误")
        self.assertNotIn("123456789", response.text)
        self.assertNotIn("supervisor", response.text.lower())

    def test_employee_login_and_me(self) -> None:
        response = login(self.client, EMPLOYEE_PASSWORD)
        self.assertEqual(response.status_code, 200)
        cookie = response.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=lax", cookie)
        me = self.client.get("/auth/me")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["role"], "warehouse_keeper")
        self.assertEqual(me.json()["display_name"], "员工")
        self.assertFalse(me.json()["can_approve"])

    def test_supervisor_login_and_me(self) -> None:
        response = login(self.client, SUPERVISOR_PASSWORD)
        self.assertEqual(response.status_code, 200)
        me = self.client.get("/auth/me").json()
        self.assertEqual(me["role"], "supervisor")
        self.assertEqual(me["display_name"], "主管")
        self.assertTrue(me["can_approve"])

    def test_employee_cannot_approve_and_supervisor_can_continue(self) -> None:
        login(self.client, EMPLOYEE_PASSWORD)
        request = self.client.post(
            "/chat",
            json={"text": "从A仓调120箱牛奶到B仓", "session_id": "auth-approval"},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(request.status_code, 200)
        ticket = request.json()["ticket_id"]

        denied = self.client.post(
            "/approve",
            json={"ticket_id": ticket},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied.json()["status"], "forbidden")

        self.client.post("/auth/logout", headers=ORIGIN_HEADERS,
                         follow_redirects=False)
        login(self.client, SUPERVISOR_PASSWORD)
        approved = self.client.post(
            "/approve",
            json={"ticket_id": ticket},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(approved.json()["status"], "ok")

    def test_identity_fields_in_body_are_rejected_and_cannot_escalate(self) -> None:
        login(self.client, EMPLOYEE_PASSWORD)
        injected_chat = self.client.post(
            "/chat",
            json={
                "text": "查一下A仓的牛奶库存",
                "session_id": "inject",
                "role": "supervisor",
                "operator": "forged",
            },
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(injected_chat.status_code, 422)

        injected_approve = self.client.post(
            "/approve",
            json={"ticket_id": "fake", "role": "supervisor", "approver": "forged"},
            headers=ORIGIN_HEADERS,
        )
        # 员工在进入请求体校验前就会被服务端角色拦截。
        self.assertEqual(injected_approve.status_code, 403)

        self.client.post("/auth/logout", headers=ORIGIN_HEADERS,
                         follow_redirects=False)
        login(self.client, SUPERVISOR_PASSWORD)
        supervisor_injected = self.client.post(
            "/approve",
            json={"ticket_id": "fake", "role": "warehouse_keeper", "approver": "forged"},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(supervisor_injected.status_code, 422)

    def test_logout_invalidates_session(self) -> None:
        login(self.client, EMPLOYEE_PASSWORD)
        response = self.client.post(
            "/auth/logout", headers=ORIGIN_HEADERS, follow_redirects=False
        )
        self.assertEqual(response.status_code, 303)
        self.assertEqual(self.client.get("/dashboard").status_code, 401)

    def test_login_rate_limit_after_five_failures(self) -> None:
        for _ in range(5):
            self.assertEqual(
                login(self.client, "wrong-password").status_code,
                401,
            )
        limited = login(self.client, "wrong-password")
        self.assertEqual(limited.status_code, 429)
        self.assertNotIn("employee", limited.text.lower())
        self.assertNotIn("supervisor", limited.text.lower())

    def test_mutating_request_requires_same_origin(self) -> None:
        login(self.client, EMPLOYEE_PASSWORD)
        missing = self.client.post(
            "/chat",
            json={"text": "查一下A仓库存", "session_id": "csrf"},
        )
        self.assertEqual(missing.status_code, 403)
        cross_site = self.client.post(
            "/chat",
            json={"text": "查一下A仓库存", "session_id": "csrf"},
            headers={"Origin": "http://evil.example"},
        )
        self.assertEqual(cross_site.status_code, 403)

    def test_health_login_page_and_socket_are_public(self) -> None:
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(self.client.get("/login").status_code, 200)
        self.assertEqual(self.client.get("/static/login.html").status_code, 200)

    def test_api_documentation_requires_login(self) -> None:
        docs = self.client.get("/docs", follow_redirects=False)
        self.assertEqual(docs.status_code, 303)
        self.assertEqual(docs.headers["location"], "/login")
        self.assertEqual(self.client.get("/openapi.json").status_code, 401)
        login(self.client, EMPLOYEE_PASSWORD)
        self.assertEqual(self.client.get("/docs").status_code, 200)
        self.assertEqual(self.client.get("/openapi.json").status_code, 200)

    def test_cookie_is_signed_and_contains_no_password(self) -> None:
        login(self.client, EMPLOYEE_PASSWORD)
        token = self.client.cookies.get(SESSION_COOKIE)
        self.assertTrue(token)
        self.assertNotIn(EMPLOYEE_PASSWORD, token)
        self.assertNotIn("password", token.lower())

    def test_missing_auth_configuration_has_clear_error(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(AuthConfigurationError) as context:
                AuthConfig.from_env()
        message = str(context.exception)
        self.assertIn("EMPLOYEE_PASSWORD", message)
        self.assertIn("SUPERVISOR_PASSWORD", message)
        self.assertIn("SESSION_SECRET", message)

    def test_secure_cookie_in_production_mode(self) -> None:
        with patch.dict(os.environ, {"APP_ENV": "production"}):
            response = login(self.client, EMPLOYEE_PASSWORD)
        self.assertEqual(response.status_code, 200)
        self.assertIn("secure", response.headers["set-cookie"].lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
