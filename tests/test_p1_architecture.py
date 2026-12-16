"""P1 架构回归：请求预算、模型容错、版本化迁移、后台查询与配额。"""
from __future__ import annotations

import os
import sqlite3
import tempfile
import time
import unittest
import uuid
from contextlib import closing
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from cargo_agent_lc import config
from cargo_agent_lc.agent import CargoAgentLC
from cargo_agent_lc.app import app
from cargo_agent_lc.audit import AuditLog
from cargo_agent_lc.budget import BudgetExceeded, RequestBudget
from cargo_agent_lc.migrations import migrate_sqlite, sqlite_version
from cargo_agent_lc.model_runtime import (
    CircuitBreaker,
    ModelDegraded,
    ModelRuntime,
)
from cargo_agent_lc.store import Store
from cargo_agent_lc.user_store import UserStore

ORIGIN_HEADERS = {"Origin": "http://testserver"}
EMPLOYEE_PASSWORD = os.environ["EMPLOYEE_PASSWORD"]
SUPERVISOR_PASSWORD = os.environ["SUPERVISOR_PASSWORD"]


class TestRequestBudget(unittest.TestCase):
    def test_handoff_tool_model_token_and_time_limits(self):
        budget = RequestBudget(
            max_handoffs=1,
            max_tool_calls=1,
            max_model_calls=1,
            max_tokens=10,
            max_seconds=10,
        )
        budget.record_handoff("orchestrator_agent", "risk_control_agent")
        with self.assertRaises(BudgetExceeded) as handoff:
            budget.record_handoff("risk_control_agent", "execution_service")
        self.assertEqual(handoff.exception.kind, "handoffs")

        budget.record_tool_call("query_stock")
        with self.assertRaises(BudgetExceeded) as tool_error:
            budget.record_tool_call("query_stock")
        self.assertEqual(tool_error.exception.kind, "tool_calls")

        self.assertEqual(budget.begin_model_call(), 1)
        with self.assertRaises(BudgetExceeded) as model_error:
            budget.begin_model_call()
        self.assertEqual(model_error.exception.kind, "model_calls")

        with self.assertRaises(BudgetExceeded) as token_error:
            budget.record_tokens(prompt_tokens=11, completion_tokens=0)
        self.assertEqual(token_error.exception.kind, "tokens")

        expired = RequestBudget(max_seconds=0.001)
        time.sleep(0.003)
        with self.assertRaises(BudgetExceeded) as time_error:
            expired.check_deadline()
        self.assertEqual(time_error.exception.kind, "total_timeout")

    def test_snapshot_records_usage(self):
        budget = RequestBudget.from_config()
        budget.record_tool_call("query_stock")
        budget.record_tokens(
            prompt_tokens=100,
            completion_tokens=20,
            cost_usd=0.0001,
        )
        snapshot = budget.snapshot()
        self.assertEqual(snapshot["tool_calls"], 1)
        self.assertEqual(snapshot["tokens"], 120)
        self.assertAlmostEqual(snapshot["estimated_cost_usd"], 0.0001)


class RateLimitExc(Exception):
    status_code = 429


class AuthExc(Exception):
    status_code = 401


class TestModelRuntime(unittest.TestCase):
    def test_timeout_is_retried_then_succeeds_with_usage_audit(self):
        audit = AuditLog(None)
        sleeps: list[float] = []
        runtime = ModelRuntime(
            "fake-model",
            audit,
            max_attempts=3,
            backoff_seconds=0.5,
            sleep=sleeps.append,
        )
        budget = RequestBudget(max_model_calls=3)
        attempts = {"count": 0}
        response = {"messages": [AIMessage(
            content="ok",
            usage_metadata={
                "input_tokens": 100,
                "output_tokens": 20,
                "total_tokens": 120,
            },
        )]}

        def call():
            attempts["count"] += 1
            if attempts["count"] < 3:
                raise TimeoutError("request timed out")
            return response

        result = runtime.invoke(call, budget)
        self.assertIs(result, response)
        self.assertEqual(attempts["count"], 3)
        self.assertEqual(sleeps, [0.5, 1.0])
        self.assertEqual(budget.model_calls, 3)
        self.assertEqual(budget.tokens, 120)
        self.assertGreater(budget.estimated_cost_usd, 0)
        events = [event for event in audit.recent(20) if event["event"] == "model_call"]
        self.assertEqual(
            [event["status"] for event in events],
            ["retry_scheduled", "retry_scheduled", "ok"],
        )
        self.assertEqual(events[-1]["model"], "fake-model")
        self.assertEqual(events[-1]["total_tokens"], 120)
        self.assertIn("duration_ms", events[-1])
        self.assertGreaterEqual(events[-1]["duration_ms"], 0)
        self.assertGreater(events[-1]["estimated_cost_usd"], 0)

    def test_rate_limit_retries_and_auth_failure_degrades_immediately(self):
        audit = AuditLog(None)
        runtime = ModelRuntime(
            "fake-model",
            audit,
            max_attempts=3,
            backoff_seconds=0,
            sleep=lambda _: None,
        )
        budget = RequestBudget(max_model_calls=5)
        calls = {"count": 0}

        def rate_then_ok():
            calls["count"] += 1
            if calls["count"] == 1:
                raise RateLimitExc("429 too many requests")
            return {"messages": []}

        runtime.invoke(rate_then_ok, budget)
        self.assertEqual(calls["count"], 2)
        rate_event = [
            item for item in audit.recent(20)
            if item.get("event") == "model_call"
            and item.get("error_type") == "rate_limit"
        ][0]
        self.assertEqual(rate_event["status"], "retry_scheduled")

        auth_audit = AuditLog(None)
        auth_runtime = ModelRuntime(
            "fake-model",
            auth_audit,
            max_attempts=4,
            backoff_seconds=0,
            sleep=lambda _: None,
        )
        auth_budget = RequestBudget(max_model_calls=5)
        auth_calls = {"count": 0}

        def auth_fail():
            auth_calls["count"] += 1
            raise AuthExc("invalid api key")

        with self.assertRaises(ModelDegraded) as failed:
            auth_runtime.invoke(auth_fail, auth_budget)
        self.assertEqual(failed.exception.error_type, "auth")
        self.assertEqual(failed.exception.attempts, 1)
        self.assertEqual(auth_calls["count"], 1)
        auth_event = [
            item for item in auth_audit.recent(20)
            if item.get("event") == "model_call"
        ][-1]
        self.assertEqual(auth_event["status"], "degraded")
        self.assertEqual(auth_event["error_type"], "auth")

    def test_circuit_breaker_opens_and_skips_subsequent_calls(self):
        audit = AuditLog(None)
        breaker = CircuitBreaker(threshold=2, recovery_seconds=60)
        runtime = ModelRuntime(
            "fake-model",
            audit,
            breaker=breaker,
            max_attempts=2,
            backoff_seconds=0,
            sleep=lambda _: None,
        )
        budget = RequestBudget(max_model_calls=10)
        calls = {"count": 0}

        def always_fail():
            calls["count"] += 1
            raise TimeoutError("timeout")

        with self.assertRaises(ModelDegraded):
            runtime.invoke(always_fail, budget)
        self.assertEqual(calls["count"], 2)
        with self.assertRaises(ModelDegraded) as opened:
            runtime.invoke(always_fail, budget)
        self.assertEqual(opened.exception.error_type, "circuit_open")
        self.assertEqual(calls["count"], 2)
        last = [
            item for item in audit.recent(20)
            if item.get("event") == "model_call"
        ][-1]
        self.assertEqual(last["status"], "circuit_open")

    def test_token_budget_and_quota_check_prevent_acceptance(self):
        audit = AuditLog(None)
        runtime = ModelRuntime(
            "fake-model",
            audit,
            max_attempts=2,
            backoff_seconds=0,
            sleep=lambda _: None,
        )
        small_budget = RequestBudget(max_model_calls=2, max_tokens=10)
        with self.assertRaises(ModelDegraded) as exceeded:
            runtime.invoke(
                lambda: {"messages": [AIMessage(
                    content="too many tokens",
                    usage_metadata={
                        "input_tokens": 100,
                        "output_tokens": 20,
                        "total_tokens": 120,
                    },
                )]},
                small_budget,
            )
        self.assertEqual(exceeded.exception.error_type, "tokens")

        quota_budget = RequestBudget(max_model_calls=2, subject="user:1")
        calls = {"count": 0}

        def quota_check(_subject: str) -> None:
            raise BudgetExceeded("model_quota", "quota exceeded", retry_after=30)

        with self.assertRaises(ModelDegraded) as quota:
            runtime.invoke(
                lambda: calls.__setitem__("count", 1),
                quota_budget,
                quota_check=quota_check,
            )
        self.assertEqual(quota.exception.error_type, "model_quota")
        self.assertEqual(calls["count"], 0)

    def test_agent_degrades_to_rule_fast_path_when_model_breaks(self):
        class BrokenModel:
            def bind_tools(self, tools, **kwargs):
                raise TimeoutError("gateway timeout")

        audit = AuditLog(None)
        agent = CargoAgentLC(
            store=Store(),
            model=BrokenModel(),
            audit_log=audit,
            model_backoff_seconds=0,
        )
        query = agent.handle("查一下A仓的牛奶还有多少", "p1-fast")
        self.assertEqual(query["status"], "ok")
        degraded = agent.handle("调60箱牛奶到B仓", "p1-slow")
        self.assertEqual(degraded["status"], "clarify")
        self.assertIn("模型暂不可用", degraded["reply"])
        events = [event for event in audit.recent(50)
                  if event["event"] == "model_call"]
        self.assertTrue(events)
        self.assertTrue(all(event["model"] for event in events))
        self.assertTrue(any(event["status"] == "degraded" for event in events))


class TestVersionedMigrations(unittest.TestCase):
    def test_legacy_sqlite_upgrade_is_versioned_and_repeatable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "legacy.sqlite3"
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
            self.assertEqual(sqlite_version(path), 0)
            UserStore(path)
            self.assertEqual(sqlite_version(path), 3)
            self.assertEqual(migrate_sqlite(path), [])
            with closing(sqlite3.connect(path)) as connection:
                columns = {
                    row[1] for row in connection.execute("PRAGMA table_info(users)")
                }
                tables = {
                    row[0] for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
            self.assertTrue(
                {"warehouses", "password_algo", "session_version"} <= columns
            )
            self.assertTrue(
                {"approval_invites", "rate_limit_events", "schema_migrations"} <= tables
            )


class TestSplitRoutersAndAdminQueries(unittest.TestCase):
    def _register_employee(self, client: TestClient) -> tuple[str, str]:
        nickname = f"后台员工{uuid.uuid4().hex[:6]}"
        password = "admin-query-password"
        response = client.post(
            "/auth/register",
            json={
                "nickname": nickname,
                "password": password,
                "role": "warehouse_keeper",
                "avatar_data_url": None,
            },
            headers=ORIGIN_HEADERS,
        )
        self.assertEqual(response.status_code, 201)
        return nickname, password

    def test_health_live_ready_and_audit_pagination_csv(self):
        with TestClient(app) as client:
            app.state.auth.rate_limiter.clear("testclient")
            app.state.auth.registration_limiter.clear("testclient")
            self.assertEqual(client.get("/health/live").json()["status"], "live")
            ready = client.get("/health/ready")
            self.assertEqual(ready.status_code, 200)
            self.assertTrue(ready.json()["checks"]["audit"]["ok"])
            self._register_employee(client)
            client.post(
                "/chat",
                json={"text": "查一下A仓牛奶库存", "session_id": "p1-query"},
                headers=ORIGIN_HEADERS,
            )
            page = client.get(
                f"/admin/audit?event=nlu&start={date.today().isoformat()}"
                "&page=1&page_size=1"
            )
            self.assertEqual(page.status_code, 200)
            payload = page.json()
            self.assertEqual(payload["page"], 1)
            self.assertEqual(payload["page_size"], 1)
            self.assertEqual(len(payload["items"]), 1)
            self.assertGreaterEqual(payload["total"], 1)
            self.assertEqual(payload["items"][0]["event"], "nlu")
            exported = client.get(
                f"/admin/audit/export?event=nlu&start={date.today().isoformat()}"
            )
            self.assertEqual(exported.status_code, 200)
            self.assertIn("text/csv", exported.headers["content-type"])
            self.assertIn("attachment", exported.headers["content-disposition"])
            self.assertIn("ts,event,operator", exported.text)
            self.assertIn("nlu", exported.text)

    def test_employee_admin_audit_is_self_scoped(self):
        with TestClient(app) as first, TestClient(app) as second:
            app.state.auth.rate_limiter.clear("testclient")
            app.state.auth.registration_limiter.clear("testclient")
            first_name, _ = self._register_employee(first)
            first.post(
                "/chat",
                json={"text": "查一下A仓牛奶库存", "session_id": "scope-first"},
                headers=ORIGIN_HEADERS,
            )
            first_id = first.get("/auth/me").json()["user_id"]
            first.cookies.clear()
            second_name, _ = self._register_employee(second)
            second.post(
                "/chat",
                json={"text": "查一下B仓牛奶库存", "session_id": "scope-second"},
                headers=ORIGIN_HEADERS,
            )
            payload = second.get("/admin/audit?event=nlu&page_size=100").json()
            self.assertEqual(payload["scope"], "self")
            self.assertTrue(payload["items"])
            self.assertTrue(
                all(item.get("operator_id") == second.get("/auth/me").json()["user_id"]
                    for item in payload["items"])
            )
            self.assertNotIn(first_name, {item.get("operator") for item in payload["items"]})

    def test_chat_quota_returns_429_with_retry_after(self):
        with TestClient(app) as client:
            auth = app.state.auth
            auth.rate_limiter.clear("testclient")
            auth.registration_limiter.clear("testclient")
            auth.quota_limiter.clear("ip:testclient")
            auth.quota_limiter.clear("legacy:warehouse_keeper:员工")
            self.assertEqual(client.post(
                "/auth/login",
                json={"password": EMPLOYEE_PASSWORD},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)
            with patch.object(config, "CHAT_QUOTA_PER_MINUTE", 1), patch.object(
                config, "CHAT_SESSION_QUOTA_PER_MINUTE", 10
            ):
                first = client.post(
                    "/chat",
                    json={"text": "查一下A仓牛奶库存", "session_id": "quota-chat"},
                    headers=ORIGIN_HEADERS,
                )
                self.assertEqual(first.status_code, 200)
                second = client.post(
                    "/chat",
                    json={"text": "查一下A仓牛奶库存", "session_id": "quota-chat"},
                    headers=ORIGIN_HEADERS,
                )
            self.assertEqual(second.status_code, 429)
            self.assertEqual(second.json()["status"], "rate_limited")
            self.assertIn("retry-after", {key.lower() for key in second.headers})
