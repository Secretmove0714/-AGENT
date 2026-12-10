"""密码登录、Session、权限和 CSRF 回归测试。"""
from __future__ import annotations

import base64
import os
import sqlite3
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from cargo_agent_lc.app import app
from cargo_agent_lc.auth import (
    AuthConfig,
    AuthConfigurationError,
    AuthManager,
    SESSION_COOKIE,
)
from cargo_agent_lc.user_store import UserStore


EMPLOYEE_PASSWORD = os.environ["EMPLOYEE_PASSWORD"]
SUPERVISOR_PASSWORD = os.environ["SUPERVISOR_PASSWORD"]
APPROVER_REGISTRATION_CODE = os.environ["APPROVER_REGISTRATION_CODE"]
ORIGIN_HEADERS = {"Origin": "http://testserver"}
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUB"
    "AScY42YAAAAASUVORK5CYII="
)
PNG_DATA_URL = "data:image/png;base64," + base64.b64encode(TINY_PNG).decode("ascii")


def login(client: TestClient, password: str, nickname: str | None = None):
    body = {"password": password}
    if nickname is not None:
        body["nickname"] = nickname
    return client.post(
        "/auth/login",
        json=body,
        headers=ORIGIN_HEADERS,
    )


def register(
    client: TestClient,
    nickname: str,
    password: str = "account-password-123",
    avatar_data_url: str | None = PNG_DATA_URL,
    role: str = "warehouse_keeper",
    approver_code: str | None = None,
):
    return client.post(
        "/auth/register",
        json={
            "nickname": nickname,
            "password": password,
            "role": role,
            "approver_code": approver_code,
            "avatar_data_url": avatar_data_url,
        },
        headers=ORIGIN_HEADERS,
    )


class TestAuthentication(unittest.TestCase):
    def setUp(self) -> None:
        self.client_context = TestClient(app)
        self.client = self.client_context.__enter__()
        app.state.auth.rate_limiter.clear("testclient")
        app.state.auth.registration_limiter.clear("testclient")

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

    def test_admin_console_requires_login_and_serves_both_roles(self) -> None:
        page = self.client.get("/admin", follow_redirects=False)
        self.assertEqual(page.status_code, 303)
        self.assertEqual(page.headers["location"], "/login")
        self.assertEqual(self.client.get("/admin/overview").status_code, 401)

        nickname = f"后台员工{uuid.uuid4().hex[:8]}"
        register(self.client, nickname, avatar_data_url=None)
        chat = self.client.post(
            "/chat",
            json={
                "text": "查一下A仓的牛奶库存",
                "session_id": f"admin-{uuid.uuid4().hex[:8]}",
            },
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(chat.status_code, 200)

        employee_page = self.client.get("/admin")
        self.assertEqual(employee_page.status_code, 200)
        self.assertIn("调用与使用控制台", employee_page.text)
        overview = self.client.get("/admin/overview?limit=100")
        self.assertEqual(overview.status_code, 200)
        payload = overview.json()
        self.assertGreaterEqual(payload["summary"]["chat_calls"], 1)
        self.assertEqual(payload["scope"], "self")
        self.assertEqual(len(payload["users"]), 1)
        self.assertEqual(payload["users"][0]["nickname"], nickname)
        self.assertIsNotNone(payload["users"][0]["last_login_at"])
        self.assertTrue(any(
            event.get("operator") == nickname
            for event in payload["events"]
        ))

        self.client.post(
            "/auth/logout",
            headers=ORIGIN_HEADERS,
            follow_redirects=False,
        )
        login(self.client, SUPERVISOR_PASSWORD, "主管")
        self.assertEqual(self.client.get("/admin").status_code, 200)
        supervisor_payload = self.client.get("/admin/overview?limit=100").json()
        self.assertEqual(supervisor_payload["scope"], "all")
        self.assertGreaterEqual(len(supervisor_payload["users"]), 1)

    def test_system_blueprint_requires_login_and_exposes_real_boundaries(self) -> None:
        page = self.client.get("/system", follow_redirects=False)
        self.assertEqual(page.status_code, 303)
        self.assertEqual(page.headers["location"], "/login")
        self.assertEqual(self.client.get("/system/overview").status_code, 401)

        login(self.client, EMPLOYEE_PASSWORD)
        page = self.client.get("/system")
        self.assertEqual(page.status_code, 200)
        self.assertIn("框架、能力与边界", page.text)

        payload = self.client.get("/system/overview").json()
        self.assertEqual(len(payload["layers"]), 5)
        self.assertGreaterEqual(len(payload["agents"]), 7)
        self.assertGreaterEqual(len(payload["tools"]), 6)
        self.assertEqual(
            {item["role"] for item in payload["role_limits"]},
            {"warehouse_keeper", "supervisor"},
        )
        self.assertTrue(any(
            "模型不能直接调用库存写入方法" in item
            for group in payload["boundaries"]
            for item in group["items"]
        ))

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

    def test_registration_creates_account_avatar_and_session(self) -> None:
        nickname = f"测试用户{uuid.uuid4().hex[:8]}"
        response = register(self.client, nickname)
        self.assertEqual(response.status_code, 201)
        self.assertIn(SESSION_COOKIE, response.cookies)

        me = self.client.get("/auth/me")
        self.assertEqual(me.status_code, 200)
        profile = me.json()
        self.assertEqual(profile["nickname"], nickname)
        self.assertEqual(profile["display_name"], nickname)
        self.assertEqual(profile["role"], "warehouse_keeper")
        self.assertEqual(profile["role_display_name"], "员工")
        self.assertFalse(profile["can_approve"])
        self.assertEqual(profile["avatar_url"], f"/avatars/{profile['user_id']}")

        avatar = self.client.get(profile["avatar_url"])
        self.assertEqual(avatar.status_code, 200)
        self.assertEqual(avatar.content, TINY_PNG)
        self.assertEqual(avatar.headers["content-type"], "image/png")

        self.client.post(
            "/auth/logout",
            headers=ORIGIN_HEADERS,
            follow_redirects=False,
        )
        relogin = login(self.client, "account-password-123", nickname)
        self.assertEqual(relogin.status_code, 200)
        self.assertEqual(relogin.json()["nickname"], nickname)

    def test_registered_password_is_hashed_and_nickname_is_unique(self) -> None:
        nickname = f"哈希测试{uuid.uuid4().hex[:8]}"
        password = "unique-account-password"
        first = register(self.client, nickname, password, avatar_data_url=None)
        self.assertEqual(first.status_code, 201)

        duplicate = register(
            self.client,
            nickname.upper(),
            "another-password-123",
            avatar_data_url=None,
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(duplicate.json()["reply"], "该昵称已被使用")

        with sqlite3.connect(os.environ["USER_DB_PATH"]) as connection:
            row = connection.execute(
                "SELECT password_hash FROM users WHERE nickname = ?",
                (nickname,),
            ).fetchone()
        self.assertIsNotNone(row)
        self.assertNotIn(password.encode("utf-8"), bytes(row[0]))

    def test_registration_rejects_role_injection_and_invalid_avatar(self) -> None:
        nickname = f"安全测试{uuid.uuid4().hex[:8]}"
        injected = self.client.post(
            "/auth/register",
            json={
                "nickname": nickname,
                "password": "account-password-123",
                "avatar_data_url": None,
                "role": "admin",
            },
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(injected.status_code, 422)

        denied = register(
            self.client,
            f"审批测试{uuid.uuid4().hex[:8]}",
            avatar_data_url=None,
            role="supervisor",
            approver_code="wrong-approver-code",
        )
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied.json()["reply"], "审批人注册码错误")
        self.assertNotIn(SESSION_COOKIE, denied.cookies)

        invalid_avatar = register(
            self.client,
            f"图片测试{uuid.uuid4().hex[:8]}",
            avatar_data_url="data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
        )
        self.assertEqual(invalid_avatar.status_code, 400)
        self.assertNotIn(SESSION_COOKIE, invalid_avatar.cookies)

    def test_approver_registration_with_code_can_approve(self) -> None:
        employee_nickname = f"申请人{uuid.uuid4().hex[:8]}"
        register(
            self.client,
            employee_nickname,
            avatar_data_url=None,
        )
        request = self.client.post(
            "/chat",
            json={
                "text": "从A仓出库600箱牛奶",
                "session_id": f"approver-{uuid.uuid4().hex[:8]}",
            },
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(request.status_code, 200)
        self.assertEqual(request.json()["status"], "need_approval")
        ticket_id = request.json()["ticket_id"]
        self.client.post(
            "/auth/logout",
            headers=ORIGIN_HEADERS,
            follow_redirects=False,
        )

        nickname = f"审批人{uuid.uuid4().hex[:8]}"
        response = register(
            self.client,
            nickname,
            avatar_data_url=None,
            role="supervisor",
            approver_code=APPROVER_REGISTRATION_CODE,
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["role"], "supervisor")
        self.assertTrue(response.json()["can_approve"])

        me = self.client.get("/auth/me").json()
        self.assertEqual(me["nickname"], nickname)
        self.assertEqual(me["role_display_name"], "主管")
        self.assertTrue(me["can_approve"])

        approved = self.client.post(
            "/approve",
            json={"ticket_id": ticket_id},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(approved.json()["status"], "ok")

    def test_approver_cannot_approve_own_ticket(self) -> None:
        nickname = f"自审测试{uuid.uuid4().hex[:8]}"
        register(
            self.client,
            nickname,
            avatar_data_url=None,
            role="supervisor",
            approver_code=APPROVER_REGISTRATION_CODE,
        )
        request = self.client.post(
            "/chat",
            json={
                "text": "从A仓出库600箱牛奶",
                "session_id": f"self-approval-{uuid.uuid4().hex[:8]}",
            },
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(request.status_code, 200)
        denied = self.client.post(
            "/approve",
            json={"ticket_id": request.json()["ticket_id"]},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied.json()["reply"], "申请人不能审批自己的工单")

    def test_account_login_failure_is_uniform(self) -> None:
        response = login(self.client, "wrong-password", "不存在的昵称")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["reply"], "账号或密码错误")
        self.assertNotIn(SESSION_COOKIE, response.cookies)

    def test_supervisor_nickname_keeps_legacy_approval_login(self) -> None:
        response = login(self.client, SUPERVISOR_PASSWORD, "主管")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["role"], "supervisor")

    def test_approver_registration_does_not_fall_back_to_supervisor_password(self) -> None:
        with patch.dict(os.environ, {"APPROVER_REGISTRATION_CODE": ""}):
            manager = AuthManager.from_env()
        self.assertFalse(manager.approver_registration_configured)
        self.assertFalse(
            manager.verify_approver_registration_code(SUPERVISOR_PASSWORD)
        )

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
        old_token = self.client.cookies.get(SESSION_COOKIE)
        self.assertTrue(old_token)
        response = self.client.post(
            "/auth/logout", headers=ORIGIN_HEADERS, follow_redirects=False
        )
        self.assertEqual(response.status_code, 303)
        self.assertEqual(self.client.get("/dashboard").status_code, 401)
        self.client.cookies.set(SESSION_COOKIE, old_token)
        self.assertEqual(self.client.get("/dashboard").status_code, 401)

    def test_same_client_session_label_is_isolated_by_account(self) -> None:
        first_nickname = f"隔离甲{uuid.uuid4().hex[:8]}"
        password = "session-isolation-password"
        register(
            self.client,
            first_nickname,
            password=password,
            avatar_data_url=None,
        )
        chat = self.client.post(
            "/chat",
            json={"text": "查一下A仓的牛奶库存", "session_id": "shared-label"},
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(chat.status_code, 200)
        self.assertEqual(
            self.client.get("/history?session_id=shared-label").json()["turns"],
            1,
        )
        self.client.post(
            "/auth/logout",
            headers=ORIGIN_HEADERS,
            follow_redirects=False,
        )

        second_nickname = f"隔离乙{uuid.uuid4().hex[:8]}"
        register(
            self.client,
            second_nickname,
            password=password,
            avatar_data_url=None,
        )
        self.assertEqual(
            self.client.get("/history?session_id=shared-label").json()["turns"],
            0,
        )

        self.client.post(
            "/auth/logout",
            headers=ORIGIN_HEADERS,
            follow_redirects=False,
        )
        login(self.client, password, first_nickname)
        self.assertEqual(
            self.client.get("/history?session_id=shared-label").json()["turns"],
            1,
        )

    def test_employee_ticket_and_audit_views_are_scoped_to_self(self) -> None:
        first_name = f"单据甲{uuid.uuid4().hex[:8]}"
        password = "ticket-scope-password"
        register(self.client, first_name, password=password, avatar_data_url=None)
        first_ticket = self.client.post(
            "/chat",
            json={"text": "从A仓调120箱牛奶到B仓", "session_id": "ticket-a"},
            headers=ORIGIN_HEADERS,
        ).json()["ticket_id"]
        self.client.post(
            "/auth/logout",
            headers=ORIGIN_HEADERS,
            follow_redirects=False,
        )

        second_name = f"单据乙{uuid.uuid4().hex[:8]}"
        register(self.client, second_name, password=password, avatar_data_url=None)
        second_ticket = self.client.post(
            "/chat",
            json={"text": "从A仓调120箱牛奶到B仓", "session_id": "ticket-b"},
            headers=ORIGIN_HEADERS,
        ).json()["ticket_id"]
        second_rows = self.client.get("/tickets").json()["rows"]
        self.assertIn(second_ticket, {row["ticket_id"] for row in second_rows})
        self.assertNotIn(first_ticket, {row["ticket_id"] for row in second_rows})
        second_audit = self.client.get("/audit?limit=100").json()
        self.assertTrue(second_audit)
        self.assertNotIn(first_name, {event.get("operator") for event in second_audit})

        self.client.post(
            "/auth/logout",
            headers=ORIGIN_HEADERS,
            follow_redirects=False,
        )
        login(self.client, password, first_name)
        first_rows = self.client.get("/tickets").json()["rows"]
        self.assertIn(first_ticket, {row["ticket_id"] for row in first_rows})
        self.assertNotIn(second_ticket, {row["ticket_id"] for row in first_rows})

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
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertIn("default-src 'self'", health.headers["content-security-policy"])
        self.assertEqual(health.headers["x-content-type-options"], "nosniff")
        self.assertEqual(health.headers["x-frame-options"], "DENY")
        self.assertEqual(self.client.get("/login").status_code, 200)
        self.assertEqual(self.client.get("/static/login.html").status_code, 200)
        approver_entry = self.client.get(
            "/register/approver",
            follow_redirects=False,
        )
        self.assertEqual(approver_entry.status_code, 303)
        self.assertEqual(
            approver_entry.headers["location"],
            "/login?mode=approver",
        )
        login_page = self.client.get("/login?mode=approver")
        self.assertEqual(login_page.status_code, 200)
        self.assertIn("审批人注册", login_page.text)
        self.assertIn('id="register-approver-link"', login_page.text)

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

    def test_existing_user_database_is_migrated_for_session_security(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "users.sqlite3"
            connection = sqlite3.connect(path)
            try:
                connection.execute(
                    """
                    CREATE TABLE users (
                        id TEXT PRIMARY KEY,
                        nickname TEXT NOT NULL,
                        nickname_key TEXT NOT NULL UNIQUE,
                        password_hash BLOB NOT NULL,
                        password_salt BLOB NOT NULL,
                        password_iterations INTEGER NOT NULL,
                        role TEXT NOT NULL,
                        avatar_filename TEXT,
                        created_at INTEGER NOT NULL
                    )
                    """
                )
                connection.commit()
            finally:
                connection.close()
            UserStore(path)
            connection = sqlite3.connect(path)
            try:
                columns = {
                    row[1]
                    for row in connection.execute("PRAGMA table_info(users)")
                }
                revoked_table = connection.execute(
                    "SELECT name FROM sqlite_master "
                    "WHERE type='table' AND name='revoked_sessions'"
                ).fetchone()
            finally:
                connection.close()
            self.assertTrue(
                {"status", "last_login_at", "session_version"} <= columns
            )
            self.assertIsNotNone(revoked_table)

    def test_secure_cookie_in_production_mode(self) -> None:
        with patch.dict(os.environ, {"APP_ENV": "production"}):
            response = login(self.client, EMPLOYEE_PASSWORD)
        self.assertEqual(response.status_code, 200)
        self.assertIn("secure", response.headers["set-cookie"].lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
