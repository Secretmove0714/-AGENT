"""P0 安全与正确性回归：原子幂等、邀请、审计、账号生命周期和仓库授权。"""
from __future__ import annotations

import base64
import io
import json
import os
import struct
import tempfile
import threading
import time
import unittest
import uuid
import zlib
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from cargo_agent_lc.agent import CargoAgentLC
from cargo_agent_lc.app import app
from cargo_agent_lc.audit import (
    AuditLog,
    AuditWriteError,
    verify_jsonl_integrity,
)
from cargo_agent_lc.auth import SESSION_COOKIE, AuthConfig, AuthManager
from cargo_agent_lc.image_safety import (
    sanitize_avatar_image,
    sanitize_png,
    sanitize_with_pillow,
)
from cargo_agent_lc.models import Intent
from cargo_agent_lc.network import client_ip
from cargo_agent_lc.rate_limit import SQLiteRateLimiter
from cargo_agent_lc.store import Store
from cargo_agent_lc.tools import ToolContext, _guarded_write, build_tools, fingerprint
from cargo_agent_lc.user_store import (
    InvalidInviteCode,
    UserStore,
)

ORIGIN_HEADERS = {"Origin": "http://testserver"}
EMPLOYEE_PASSWORD = os.environ["EMPLOYEE_PASSWORD"]
SUPERVISOR_PASSWORD = os.environ["SUPERVISOR_PASSWORD"]
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUB"
    "AScY42YAAAAASUVORK5CYII="
)


def _parallel_writes(store: Store, count: int = 20) -> list[dict]:
    agent = CargoAgentLC(store=store, model=None, audit_path=None)
    barrier = threading.Barrier(count)
    results: list[dict | None] = [None] * count
    errors: list[BaseException] = []

    def worker(index: int) -> None:
        ctx = ToolContext(
            store=store,
            gate=agent.gate,
            memory=agent.memory,
            audit=agent.audit,
            operator="并发测试",
            operator_id="user-concurrent",
            session_id="same-session",
            role="supervisor",
        )
        tool = next(
            item for item in build_tools(ctx) if item.name == "create_transfer"
        )
        try:
            barrier.wait(timeout=10)
            results[index] = json.loads(tool.invoke({
                "sku": "SKU-1001",
                "from_wh": "WH-A",
                "to_wh": "WH-B",
                "qty": 5,
            }))
        except BaseException as exc:  # pragma: no cover - diagnostic
            errors.append(exc)

    threads = [
        threading.Thread(target=worker, args=(index,))
        for index in range(count)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    if errors:
        raise AssertionError(f"并发执行出现异常：{errors!r}")
    return [item for item in results if item is not None]


class TestAtomicIdempotency(unittest.TestCase):
    def test_twenty_concurrent_requests_create_one_order_and_one_delta(self):
        store = Store()
        before = store.total("SKU-1001", "WH-A")
        results = _parallel_writes(store, 20)
        statuses = [item["status"] for item in results]
        self.assertEqual(statuses.count("done"), 1)
        self.assertTrue(
            all(status in {"done", "replayed", "processing"} for status in statuses)
        )
        self.assertEqual(len(store.orders), 1)
        self.assertEqual(before - store.total("SKU-1001", "WH-A"), 5)

    def test_json_snapshot_keeps_single_order_across_reload(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "snapshot.json"
            store = Store(snapshot_path=path)
            results = _parallel_writes(store, 20)
            self.assertEqual(
                [item["status"] for item in results].count("done"), 1
            )
            reloaded = Store(snapshot_path=path)
            self.assertEqual(len(reloaded.orders), 1)
            self.assertEqual(reloaded.total("SKU-1001", "WH-A"), 815)

    def test_failed_execution_releases_claim_for_retry(self):
        store = Store()
        agent = CargoAgentLC(store=store, model=None, audit_path=None)
        ctx = ToolContext(
            store=store,
            gate=agent.gate,
            memory=agent.memory,
            audit=agent.audit,
            operator="tester",
            session_id="retry-session",
            role="warehouse_keeper",
        )
        params = {
            "sku": "SKU-1001",
            "warehouse": "WH-C",
            "qty": 10,
            "batch": None,
            "exp_days": 180,
        }

        def broken() -> dict:
            raise ValueError("模拟执行失败")

        first = json.loads(_guarded_write(
            ctx,
            tool_name="create_inbound",
            intent=Intent.INBOUND,
            params=params,
            execute=broken,
        ))
        self.assertEqual(first["status"], "error")
        second = json.loads(_guarded_write(
            ctx,
            tool_name="create_inbound",
            intent=Intent.INBOUND,
            params=params,
            execute=lambda: store.apply_inbound(
                sku="SKU-1001",
                warehouse="WH-C",
                qty=10,
                operator="tester",
                idem_key="retry-session",
                exp_days=180,
            ),
        ))
        self.assertEqual(second["status"], "done")
        self.assertEqual(store.total("SKU-1001", "WH-C"), 10)

    def test_fingerprint_fields_remain_compatible(self):
        params = {
            "sku": "SKU-1001",
            "warehouse": "WH-A",
            "from_wh": "WH-A",
            "to_wh": "WH-B",
            "qty": 10,
            "batch": None,
        }
        self.assertEqual(
            fingerprint("transfer", params),
            fingerprint("transfer", {**params, "warehouse": "WH-C"}),
        )


class TestApprovalInvites(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "users.sqlite3"
        self.store = UserStore(self.db_path)
        self.now = int(time.time())

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_plaintext_code_is_returned_once_and_only_hash_is_persisted(self):
        invite = self.store.create_invite(
            created_by="主管",
            expires_at=self.now + 600,
            max_uses=1,
            now=self.now,
        )
        code = invite["code"]
        with closing(self.store._connect()) as connection:
            rows = connection.execute("SELECT * FROM approval_invites").fetchall()
        serialized = json.dumps([dict(row) for row in rows], ensure_ascii=False)
        self.assertNotIn(code, serialized)
        self.assertNotIn("code", self.store.list_invites(now=self.now)[0])
        self.assertEqual(len(rows), 1)

    def test_expired_revoked_wrong_and_reused_codes_fail(self):
        expired = self.store.create_invite(
            created_by="主管", expires_at=self.now + 10, now=self.now
        )
        with self.assertRaises(InvalidInviteCode):
            self.store.consume_invite(expired["code"], "u1", now=self.now + 11)

        revoked = self.store.create_invite(
            created_by="主管", expires_at=self.now + 600, now=self.now
        )
        self.assertTrue(
            self.store.revoke_invite(revoked["invite_id"], "主管", now=self.now)
        )
        with self.assertRaises(InvalidInviteCode):
            self.store.consume_invite(revoked["code"], "u1", now=self.now)

        with self.assertRaises(InvalidInviteCode):
            self.store.consume_invite("definitely-wrong", "u1", now=self.now)

        once = self.store.create_invite(
            created_by="主管", expires_at=self.now + 600, now=self.now
        )
        self.store.consume_invite(once["code"], "u1", now=self.now)
        with self.assertRaises(InvalidInviteCode):
            self.store.consume_invite(once["code"], "u2", now=self.now)

    def test_concurrent_invite_use_succeeds_only_once(self):
        invite = self.store.create_invite(
            created_by="主管",
            expires_at=self.now + 600,
            max_uses=1,
            now=self.now,
        )
        barrier = threading.Barrier(12)
        outcomes: list[str] = []
        lock = threading.Lock()

        def worker(index: int) -> None:
            barrier.wait(timeout=10)
            try:
                user = self.store.create_user_with_invite(
                    f"并发审批人{index}{uuid.uuid4().hex[:5]}",
                    "strong-password-123",
                    invite["code"],
                    now=self.now,
                )
                outcome = "ok:" + user.id
            except InvalidInviteCode:
                outcome = "rejected"
            with lock:
                outcomes.append(outcome)

        threads = [
            threading.Thread(target=worker, args=(index,))
            for index in range(12)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertEqual(sum(item.startswith("ok:") for item in outcomes), 1)
        self.assertEqual(outcomes.count("rejected"), 11)
        listed = self.store.list_invites(now=self.now)[0]
        self.assertEqual(listed["used_count"], 1)
        self.assertEqual(listed["status"], "exhausted")
        self.assertIsNotNone(listed["last_used_by"])

    def test_production_does_not_accept_legacy_static_code(self):
        env = {
            "EMPLOYEE_PASSWORD": EMPLOYEE_PASSWORD,
            "SUPERVISOR_PASSWORD": SUPERVISOR_PASSWORD,
            "SESSION_SECRET": "x" * 48,
            "APPROVER_REGISTRATION_CODE": "legacy-static-code",
            "USER_DB_PATH": str(self.db_path),
            "AVATAR_DIR": str(Path(self.temp_dir.name) / "avatars"),
        }
        with patch.dict(os.environ, env, clear=False):
            manager = AuthManager(
                AuthConfig.from_env(), rate_limit_backend="memory"
            )
            with patch.dict(os.environ, {"APP_ENV": "production"}):
                with self.assertRaises(InvalidInviteCode):
                    manager.register_account(
                        f"生产审批{uuid.uuid4().hex[:6]}",
                        "strong-password-123",
                        "supervisor",
                        invite_code="legacy-static-code",
                    )

    def test_http_invite_admin_requires_supervisor_and_masks_code(self):
        with TestClient(app) as client:
            app.state.auth.rate_limiter.clear("testclient")
            app.state.auth.registration_limiter.clear("testclient")
            self.assertEqual(client.post(
                "/auth/login",
                json={"password": EMPLOYEE_PASSWORD},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)
            self.assertEqual(client.post(
                "/admin/invites",
                json={"expires_in_minutes": 10, "max_uses": 1},
                headers=ORIGIN_HEADERS,
            ).status_code, 403)
            client.post("/auth/logout", headers=ORIGIN_HEADERS)
            self.assertEqual(client.post(
                "/auth/login",
                json={"password": SUPERVISOR_PASSWORD},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)
            created = client.post(
                "/admin/invites",
                json={"expires_in_minutes": 10, "max_uses": 1},
                headers=ORIGIN_HEADERS,
            )
            self.assertEqual(created.status_code, 201)
            code = created.json()["invite"]["code"]
            listing = client.get("/admin/invites")
            self.assertEqual(listing.status_code, 200)
            self.assertNotIn(code, listing.text)
            self.assertNotIn("code_hash", listing.text)
            invite_id = created.json()["invite"]["invite_id"]
            revoked = client.post(
                f"/admin/invites/{invite_id}/revoke",
                headers=ORIGIN_HEADERS,
            )
            self.assertEqual(revoked.status_code, 200)


class TestReliableAudit(unittest.TestCase):
    def test_failure_switches_to_jsonl_fallback_and_degrades_health(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            blocker = root / "blocked"
            blocker.write_text("not a directory", encoding="utf-8")
            primary = blocker / "audit.jsonl"
            fallback = root / "audit-fallback.jsonl"
            audit = AuditLog(primary, fallback_path=fallback)
            event = audit.write("approval_done", ticket="AP-1", critical=True)
            self.assertIn("event_hash", event)
            self.assertTrue(audit.degraded)
            self.assertGreaterEqual(audit.write_failures, 1)
            self.assertEqual(audit.last_error["event"], "audit_write_failed")
            self.assertTrue(fallback.is_file())
            self.assertIn("AP-1", fallback.read_text(encoding="utf-8"))
            self.assertFalse(audit.health()["ok"])

    def test_critical_write_raises_when_primary_and_fallback_fail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            blocker = root / "blocked"
            blocker.write_text("not a directory", encoding="utf-8")
            audit = AuditLog(
                blocker / "audit.jsonl",
                fallback_path=blocker / "fallback.jsonl",
            )
            with self.assertRaises(AuditWriteError):
                audit.write("tool_call", critical=True, order="OB-1")
            self.assertTrue(audit.degraded)
            self.assertGreaterEqual(len(audit._memory_outbox), 1)

    def test_hash_chain_detects_tampering_and_accepts_legacy_prefix(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "audit.jsonl"
            legacy = {
                "ts": "2026-01-01T00:00:00",
                "event": "nlu",
                "operator": "旧记录",
            }
            path.write_text(
                json.dumps(legacy, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            audit = AuditLog(path)
            audit.write("tool_call", operator="审计员", order="OB-1")
            audit.write("approval_done", operator="主管", ticket="AP-1")
            report = verify_jsonl_integrity(path)
            self.assertTrue(report["valid"])
            self.assertEqual(report["legacy_events"], 1)

            lines = path.read_text(encoding="utf-8").splitlines()
            changed = json.loads(lines[-1])
            changed["ticket"] = "AP-TAMPERED"
            lines[-1] = json.dumps(changed, ensure_ascii=False)
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            tampered = verify_jsonl_integrity(path)
            self.assertFalse(tampered["valid"])
            self.assertTrue(tampered["errors"])

    def test_query_filters_and_server_pagination(self):
        audit = AuditLog(None)
        audit.write(
            "tool_call",
            operator="员工甲",
            user_id="u1",
            session="s1",
            ticket="AP-1",
            order="TR-1",
            warehouse="WH-A",
        )
        audit.write(
            "approval_done",
            approver="主管",
            operator_id="m1",
            session="s2",
            ticket="AP-1",
            order="TR-1",
            warehouse="WH-B",
        )
        audit.write("nlu", operator="员工乙", session="s1")
        page = audit.query(
            event="tool_call",
            user="员工甲",
            session="s1",
            ticket="AP-1",
            order="TR-1",
            warehouse="WH-A",
            start=date.today().isoformat(),
            end=date.today().isoformat(),
            page=1,
            page_size=1,
        )
        self.assertEqual(page["total"], 1)
        self.assertEqual(page["items"][0]["order"], "TR-1")
        all_rows = audit.query(page=2, page_size=2)
        self.assertEqual(all_rows["total"], 3)
        self.assertEqual(len(all_rows["items"]), 1)
        future = audit.query(
            start=(date.today() + timedelta(days=1)).isoformat()
        )
        self.assertEqual(future["total"], 0)


class TestAccountLifecycleAndSharedRateLimit(unittest.TestCase):
    def _register(self, client: TestClient, nickname: str, password: str) -> str:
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
        token = client.cookies.get(SESSION_COOKIE)
        self.assertTrue(token)
        return token

    def test_password_change_invalidates_old_cookie(self):
        with TestClient(app) as client:
            app.state.auth.rate_limiter.clear("testclient")
            app.state.auth.registration_limiter.clear("testclient")
            nickname = f"改密用户{uuid.uuid4().hex[:6]}"
            old_password = "old-password-123"
            new_password = "new-password-456"
            old_token = self._register(client, nickname, old_password)
            wrong = client.post(
                "/auth/password",
                json={
                    "current_password": "wrong-password",
                    "new_password": new_password,
                },
                headers=ORIGIN_HEADERS,
            )
            self.assertEqual(wrong.status_code, 400)
            self.assertEqual(client.get("/auth/me").status_code, 200)
            changed = client.post(
                "/auth/password",
                json={
                    "current_password": old_password,
                    "new_password": new_password,
                },
                headers=ORIGIN_HEADERS,
            )
            self.assertEqual(changed.status_code, 200)
            client.cookies.set(SESSION_COOKIE, old_token)
            self.assertEqual(client.get("/auth/me").status_code, 401)
            self.assertEqual(client.post(
                "/auth/login",
                json={"nickname": nickname, "password": old_password},
                headers=ORIGIN_HEADERS,
            ).status_code, 401)
            self.assertEqual(client.post(
                "/auth/login",
                json={"nickname": nickname, "password": new_password},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)

    def test_disable_reenable_reset_and_revoke_all_devices(self):
        with TestClient(app) as employee_client, TestClient(app) as manager_client:
            app.state.auth.rate_limiter.clear("testclient")
            app.state.auth.registration_limiter.clear("testclient")
            nickname = f"生命周期{uuid.uuid4().hex[:6]}"
            password = "initial-password-123"
            employee_token = self._register(employee_client, nickname, password)
            user_id = employee_client.get("/auth/me").json()["user_id"]
            self.assertEqual(manager_client.post(
                "/auth/login",
                json={"password": SUPERVISOR_PASSWORD},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)

            disabled = manager_client.post(
                f"/admin/users/{user_id}/status",
                json={"status": "disabled"},
                headers=ORIGIN_HEADERS,
            )
            self.assertEqual(disabled.status_code, 200)
            employee_client.cookies.set(SESSION_COOKIE, employee_token)
            self.assertEqual(employee_client.get("/auth/me").status_code, 401)

            self.assertEqual(manager_client.post(
                f"/admin/users/{user_id}/status",
                json={"status": "active"},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)
            employee_client.cookies.set(SESSION_COOKIE, employee_token)
            self.assertEqual(employee_client.get("/auth/me").status_code, 401)

            reset_password = "reset-password-789"
            self.assertEqual(manager_client.post(
                f"/admin/users/{user_id}/reset-password",
                json={"new_password": reset_password},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)
            employee_client.cookies.clear()
            self.assertEqual(employee_client.post(
                "/auth/login",
                json={"nickname": nickname, "password": reset_password},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)
            first_device = employee_client.cookies.get(SESSION_COOKIE)
            self.assertTrue(first_device)
            self.assertEqual(manager_client.post(
                f"/admin/users/{user_id}/revoke-sessions",
                headers=ORIGIN_HEADERS,
            ).status_code, 200)
            employee_client.cookies.clear()
            employee_client.cookies.set(SESSION_COOKIE, first_device)
            self.assertEqual(employee_client.get("/auth/me").status_code, 401)

    def test_shared_sqlite_rate_limit_seen_by_second_worker_returns_429(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "limits.sqlite3"
            first = SQLiteRateLimiter(path, limit=5, window_seconds=60)
            second = SQLiteRateLimiter(path, limit=5, window_seconds=60)
            for _ in range(5):
                first.record_failure("worker-client")
            self.assertTrue(second.is_limited("worker-client"))

            with TestClient(app) as client:
                app.state.auth.rate_limiter.clear("testclient")
                config = app.state.auth.config
                manager = AuthManager(
                    config, rate_limit_backend="sqlite"
                )
                manager.rate_limiter.clear("testclient")
                for _ in range(5):
                    manager.rate_limiter.record_failure("testclient")
                other_worker = AuthManager(
                    config, rate_limit_backend="sqlite"
                )
                old_auth = app.state.auth
                app.state.auth = other_worker
                try:
                    response = client.post(
                        "/auth/login",
                        json={"password": "wrong-password"},
                        headers=ORIGIN_HEADERS,
                    )
                finally:
                    app.state.auth = old_auth
                    manager.close()
                    other_worker.close()
                self.assertEqual(response.status_code, 429)

    def test_trusted_proxy_is_required_to_use_forwarded_for(self):
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [(b"x-forwarded-for", b"203.0.113.9, 10.0.0.3")],
            "client": ("10.0.0.2", 1234),
            "scheme": "http",
            "server": ("testserver", 80),
            "query_string": b"",
        }
        from starlette.requests import Request

        request = Request(scope)
        with patch.dict(os.environ, {"TRUSTED_PROXIES": ""}):
            self.assertEqual(client_ip(request), "10.0.0.2")
        with patch.dict(os.environ, {"TRUSTED_PROXIES": "10.0.0.0/8"}):
            self.assertEqual(client_ip(request), "203.0.113.9")


class TestWarehouseAuthorization(unittest.TestCase):
    def test_employee_cross_warehouse_query_and_writes_return_403(self):
        with TestClient(app) as employee, TestClient(app) as manager:
            app.state.auth.rate_limiter.clear("testclient")
            app.state.auth.registration_limiter.clear("testclient")
            nickname = f"仓库员工{uuid.uuid4().hex[:6]}"
            password = "warehouse-password-123"
            response = employee.post(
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
            user_id = employee.get("/auth/me").json()["user_id"]
            self.assertEqual(manager.post(
                "/auth/login",
                json={"password": SUPERVISOR_PASSWORD},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)
            assigned = manager.post(
                f"/admin/users/{user_id}/warehouses",
                json={"warehouses": ["WH-A"]},
                headers=ORIGIN_HEADERS,
            )
            self.assertEqual(assigned.status_code, 200)

            stock = employee.get("/stock")
            self.assertEqual(stock.status_code, 200)
            self.assertTrue(stock.json()["rows"])
            self.assertEqual(
                {row["warehouse"] for row in stock.json()["rows"]}, {"WH-A"}
            )
            self.assertEqual(
                employee.get("/stock?warehouse=WH-B").status_code, 403
            )
            self.assertEqual(employee.post(
                "/chat",
                json={"text": "查一下B仓的牛奶库存", "session_id": "scope-query"},
                headers=ORIGIN_HEADERS,
            ).status_code, 403)
            self.assertEqual(employee.post(
                "/chat",
                json={
                    "text": "从A仓调10箱牛奶到B仓",
                    "session_id": "scope-transfer",
                },
                headers=ORIGIN_HEADERS,
            ).status_code, 403)
            self.assertEqual(employee.post(
                "/chat",
                json={
                    "text": "入库10箱洗衣液到B仓",
                    "session_id": "scope-inbound",
                },
                headers=ORIGIN_HEADERS,
            ).status_code, 403)
            self.assertEqual(employee.post(
                "/chat",
                json={"text": "盘点B仓", "session_id": "scope-stocktake"},
                headers=ORIGIN_HEADERS,
            ).status_code, 403)
            self.assertEqual(app.state.agent.store.total("SKU-1001", "WH-B"), 120)

    def test_transfer_ticket_requires_approver_access_to_both_warehouses(self):
        with TestClient(app) as employee, TestClient(app) as manager:
            app.state.auth.rate_limiter.clear("testclient")
            app.state.auth.registration_limiter.clear("testclient")
            password = "scope-password-123"
            employee_nickname = f"调拨申请{uuid.uuid4().hex[:6]}"
            supervisor_nickname = f"仓库主管{uuid.uuid4().hex[:6]}"
            self.assertEqual(employee.post(
                "/auth/register",
                json={
                    "nickname": employee_nickname,
                    "password": password,
                    "role": "warehouse_keeper",
                    "avatar_data_url": None,
                },
                headers=ORIGIN_HEADERS,
            ).status_code, 201)
            employee_id = employee.get("/auth/me").json()["user_id"]
            self.assertEqual(employee.post(
                "/auth/logout",
                headers=ORIGIN_HEADERS,
                follow_redirects=False,
            ).status_code, 303)
            created_supervisor = manager.post(
                "/auth/register",
                json={
                    "nickname": supervisor_nickname,
                    "password": password,
                    "role": "supervisor",
                    "approver_code": os.environ["APPROVER_REGISTRATION_CODE"],
                    "avatar_data_url": None,
                },
                headers=ORIGIN_HEADERS,
            )
            self.assertEqual(created_supervisor.status_code, 201)
            supervisor_id = manager.get("/auth/me").json()["user_id"]
            # 直接通过存储逻辑授权员工跨两仓，测试主管侧边界。
            app.state.auth.users.assign_warehouses(employee_id, ["WH-A", "WH-B"])
            app.state.auth.users.assign_warehouses(supervisor_id, ["WH-A"])
            self.assertEqual(employee.post(
                "/auth/login",
                json={"nickname": employee_nickname, "password": password},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)
            requested = employee.post(
                "/chat",
                json={
                    "text": "从A仓调600箱牛奶到B仓",
                    "session_id": "scoped-approval",
                },
                headers=ORIGIN_HEADERS,
            )
            self.assertEqual(requested.status_code, 200)
            self.assertEqual(requested.json()["status"], "need_approval")
            ticket_id = requested.json()["ticket_id"]
            denied = manager.post(
                "/approve",
                json={"ticket_id": ticket_id},
                headers=ORIGIN_HEADERS,
            )
            self.assertEqual(denied.status_code, 403)
            self.assertEqual(
                app.state.agent.store.total("SKU-1001", "WH-A"), 820
            )
            app.state.auth.users.assign_warehouses(
                supervisor_id, ["WH-A", "WH-B"]
            )
            # 仓库范围来自账号数据库，同一有效 Session 立即生效。
            approved = manager.post(
                "/approve",
                json={"ticket_id": ticket_id},
                headers=ORIGIN_HEADERS,
            )
            self.assertEqual(approved.status_code, 200)
            self.assertEqual(approved.json()["status"], "ok")

    def test_production_unconfigured_account_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "users.sqlite3"
            cfg = AuthConfig(
                employee_password=EMPLOYEE_PASSWORD,
                supervisor_password=SUPERVISOR_PASSWORD,
                session_secret="x" * 48,
                approver_registration_code="",
                user_db_path=str(db_path),
                avatar_dir=str(Path(temp_dir) / "avatars"),
            )
            manager = AuthManager(cfg, rate_limit_backend="memory")
            user = manager.users.create_user(
                f"生产员工{uuid.uuid4().hex[:5]}",
                "strong-password-123",
            )
            with patch.dict(os.environ, {"APP_ENV": "production"}):
                identity = manager.identity_for_user(user)
                self.assertEqual(identity.warehouses, ())
                with TestClient(app) as client:
                    app.state.auth = manager
                    token = manager.issue_session(identity)
                    client.cookies.set(SESSION_COOKIE, token)
                    self.assertEqual(client.get("/stock").status_code, 403)


class TestAvatarSanitization(unittest.TestCase):
    @staticmethod
    def _chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    def test_png_decoding_strips_metadata_and_rejects_bad_crc(self):
        # 在迷你 PNG 中注入文本元数据，验证完整解码并重编码时被移除。
        chunks = []
        offset = 8
        while offset + 12 <= len(TINY_PNG):
            length = struct.unpack(">I", TINY_PNG[offset:offset + 4])[0]
            kind = TINY_PNG[offset + 4:offset + 8]
            data = TINY_PNG[offset + 8:offset + 8 + length]
            chunks.append((kind, data))
            offset += 12 + length
        metadata = self._chunk(b"tEXt", b"Comment\x00secret")
        with_metadata = TINY_PNG[:33] + metadata + TINY_PNG[33:]
        sanitized = sanitize_png(with_metadata)
        self.assertNotIn(b"tEXt", sanitized)
        self.assertNotIn(b"secret", sanitized)
        self.assertTrue(verify_png_chunks(sanitized))
        broken = bytearray(TINY_PNG)
        broken[-5] ^= 0xFF
        with self.assertRaises(ValueError):
            sanitize_png(bytes(broken))

    def test_png_pixel_dimension_limit(self):
        ihdr = struct.pack(">IIBBBBB", 5000, 1, 8, 0, 0, 0, 0)
        oversized = (
            TINY_PNG[:8]
            + self._chunk(b"IHDR", ihdr)
            + self._chunk(b"IDAT", zlib.compress(b"\x00\x00"))
            + self._chunk(b"IEND", b"")
        )
        with self.assertRaises(ValueError):
            sanitize_png(oversized)

    def test_pillow_reencodes_jpeg_without_exif_and_limits_pixels(self):
        from PIL import Image

        image = Image.new("RGB", (32, 24), (20, 120, 200))
        exif = Image.Exif()
        exif[0x010E] = "private-camera-metadata"
        source = io.BytesIO()
        image.save(source, format="JPEG", exif=exif)
        original = source.getvalue()
        self.assertIn(b"private-camera-metadata", original)
        sanitized = sanitize_avatar_image(original, "jpg")
        self.assertNotIn(b"private-camera-metadata", sanitized)
        with Image.open(io.BytesIO(sanitized)) as decoded:
            self.assertEqual(decoded.format, "JPEG")
            self.assertEqual(decoded.size, (32, 24))
            self.assertEqual(len(decoded.getexif()), 0)

        oversized = io.BytesIO()
        Image.new("RGB", (5000, 1), (0, 0, 0)).save(oversized, format="JPEG")
        with self.assertRaises(ValueError):
            sanitize_with_pillow(oversized.getvalue(), "jpg")


class TestPasswordHashing(unittest.TestCase):
    def test_argon2id_is_default_and_pbkdf2_is_upgraded_transparently(self):
        from cargo_agent_lc.user_store import (
            PASSWORD_ITERATIONS,
            _ARGON2_HASHER,
            _hash_password,
        )

        self.assertIsNotNone(_ARGON2_HASHER)
        with tempfile.TemporaryDirectory() as temp_dir:
            store = UserStore(Path(temp_dir) / "users.sqlite3")
            user = store.create_user(
                f"哈希升级{uuid.uuid4().hex[:5]}",
                "argon-password-123",
            )
            with closing(store._connect()) as connection:
                row = connection.execute(
                    "SELECT password_algo, password_hash FROM users WHERE id = ?",
                    (user.id,),
                ).fetchone()
            self.assertEqual(row["password_algo"], "argon2id")
            self.assertTrue(bytes(row["password_hash"]).startswith(b"$argon2id$"))

            # 模拟旧 PBKDF2 数据，下一次成功登录后应透明升级。
            salt = b"legacy-salt-1234"
            legacy_hash = _hash_password(
                "legacy-password-123", salt, PASSWORD_ITERATIONS
            )
            with closing(store._connect()) as connection:
                with connection:
                    connection.execute(
                        """
                        UPDATE users SET password_hash = ?, password_salt = ?,
                            password_iterations = ?, password_algo = 'pbkdf2_sha256'
                        WHERE id = ?
                        """,
                        (legacy_hash, salt, PASSWORD_ITERATIONS, user.id),
                    )
            authenticated = store.authenticate(user.nickname, "legacy-password-123")
            self.assertIsNotNone(authenticated)
            self.assertEqual(authenticated.password_algo, "argon2id")


def verify_png_chunks(data: bytes) -> bool:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return False
    offset = 8
    while offset + 12 <= len(data):
        length = struct.unpack(">I", data[offset:offset + 4])[0]
        end = offset + 12 + length
        if end > len(data):
            return False
        kind = data[offset + 4:offset + 8]
        body = data[offset + 8:offset + 8 + length]
        crc = struct.unpack(">I", data[offset + 8 + length:end])[0]
        if crc != (zlib.crc32(kind + body) & 0xFFFFFFFF):
            return False
        offset = end
        if kind == b"IEND":
            return offset == len(data)
    return False


if __name__ == "__main__":
    unittest.main()
