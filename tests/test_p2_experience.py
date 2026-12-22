"""P2 体验与可观测性：CSP/静态资源、可访问性、指标、筛选导出与 RAG 评测。"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import unittest
import uuid
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from cargo_agent_lc.app import app
from cargo_agent_lc.audit import AuditLog
from cargo_agent_lc.knowledge import KnowledgeBase
from cargo_agent_lc.observability import (
    METRICS,
    JsonFormatter,
    log_context,
    percentile,
)

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"
ORIGIN_HEADERS = {"Origin": "http://testserver"}
EMPLOYEE_PASSWORD = os.environ["EMPLOYEE_PASSWORD"]
SUPERVISOR_PASSWORD = os.environ["SUPERVISOR_PASSWORD"]


class TestStaticAssetsAndAccessibility(unittest.TestCase):
    def test_pages_have_no_inline_scripts_styles_or_event_handlers(self):
        for name in ("login", "index", "admin", "system", "docs"):
            html = (STATIC / f"{name}.html").read_text(encoding="utf-8")
            with self.subTest(page=name):
                self.assertNotRegex(html, r"<style\b")
                self.assertNotRegex(html, r"<script(?![^>]*\bsrc=)[^>]*>")
                self.assertNotRegex(html, r"\sstyle\s*=")
                self.assertNotRegex(html, r"\son(?:click|change|submit|load)\s*=")
                for asset in re.findall(r'(?:href|src)="(/static/(?:css|js)/[^"]+)"', html):
                    self.assertTrue(
                        (ROOT / asset.split("?", 1)[0].lstrip("/")).is_file(),
                        f"missing asset {asset}",
                    )

    def test_accessibility_basics_are_present(self):
        for name in ("login", "index", "admin", "system"):
            html = (STATIC / f"{name}.html").read_text(encoding="utf-8")
            css = (STATIC / "css" / f"{name}.css").read_text(encoding="utf-8")
            script = (STATIC / "js" / f"{name}.js").read_text(encoding="utf-8")
            with self.subTest(page=name):
                self.assertIn('lang="zh-CN"', html)
                self.assertIn('name="viewport"', html)
                self.assertIn('class="skip-link" href="#main"', html)
                self.assertIn('id="main"', html)
                self.assertIn("focus-visible", css)
                self.assertIn("prefers-reduced-motion", css)
                self.assertIn("@media", css)
                self.assertIn("aria-live", html)
                self.assertNotIn(".style.", script)
                label_targets = set(
                    re.findall(r'<label\b[^>]*\bfor="([^"]+)"', html)
                )
                for control in re.findall(
                    r"<(?:input|select|textarea)\b[^>]*>", html, re.S
                ):
                    id_match = re.search(r'\bid="([^"]+)"', control)
                    self.assertTrue(
                        bool(re.search(r"\baria-label(?:ledby)?=", control))
                        or (id_match and id_match.group(1) in label_targets),
                        f"unlabelled control in {name}: {control[:120]}",
                    )
        login_js = (STATIC / "js" / "login.js").read_text(encoding="utf-8")
        self.assertIn("ArrowRight", login_js)
        self.assertIn("tabIndex", login_js)

    def test_login_assets_are_public_and_csp_is_strict(self):
        with TestClient(app) as client:
            self.assertEqual(client.get("/login").status_code, 200)
            self.assertEqual(client.get("/static/css/login.css").status_code, 200)
            self.assertEqual(client.get("/static/js/login.js").status_code, 200)
            for asset in ("/static/css/login.css", "/static/js/login.js"):
                self.assertEqual(
                    client.get(asset).headers.get("cache-control"),
                    "no-cache",
                )
            protected = client.get("/static/css/index.css", follow_redirects=False)
            self.assertEqual(protected.status_code, 303)
            headers = client.get("/health").headers
            csp = headers["content-security-policy"]
            self.assertNotIn("unsafe-inline", csp)
            self.assertNotIn("cdn.jsdelivr.net", csp)
            self.assertIn("script-src 'self'", csp)
            self.assertIn("style-src 'self'", csp)
            self.assertEqual(headers["cross-origin-opener-policy"], "same-origin")

    def test_docs_are_self_hosted_and_require_login(self):
        with TestClient(app) as client:
            docs = client.get("/docs", follow_redirects=False)
            self.assertEqual(docs.status_code, 303)
            self.assertEqual(
                client.post(
                    "/auth/login",
                    json={"password": EMPLOYEE_PASSWORD},
                    headers=ORIGIN_HEADERS,
                ).status_code,
                200,
            )
            page = client.get("/docs")
            self.assertEqual(page.status_code, 200)
            self.assertIn("/static/js/docs.js", page.text)
            self.assertNotIn("cdn.jsdelivr.net", page.text)
            script = client.get("/static/js/docs.js")
            self.assertEqual(script.status_code, 200)
            self.assertIn("/openapi.json", script.text)


class TestObservability(unittest.TestCase):
    def test_request_id_trace_id_and_metrics_endpoint(self):
        with TestClient(app) as client:
            app.state.auth.rate_limiter.clear("testclient")
            self.assertEqual(client.post(
                "/auth/login",
                json={"password": EMPLOYEE_PASSWORD},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)
            nickname = f"指标用户{uuid.uuid4().hex[:6]}"
            response = client.post(
                "/auth/register",
                json={
                    "nickname": nickname,
                    "password": "metrics-password-123",
                    "role": "warehouse_keeper",
                    "avatar_data_url": None,
                },
                headers=ORIGIN_HEADERS,
            )
            self.assertEqual(response.status_code, 201)
            request_id = "req-test-12345678"
            chat = client.post(
                "/chat",
                json={"text": "查一下A仓牛奶库存", "session_id": "metrics-chat"},
                headers={**ORIGIN_HEADERS, "X-Request-ID": request_id},
            )
            self.assertEqual(chat.status_code, 200)
            self.assertEqual(chat.headers["x-request-id"], request_id)
            self.assertTrue(chat.json()["trace"])
            self.assertEqual(
                chat.headers["x-trace-id"],
                chat.json()["trace"][0]["trace_id"],
            )
            nlu = [
                event for event in app.state.agent.audit.recent(50)
                if event["event"] == "nlu"
            ][-1]
            self.assertEqual(nlu["request_id"], request_id)

            self.assertEqual(client.get("/metrics").status_code, 403)
            client.cookies.clear()
            self.assertEqual(client.post(
                "/auth/login",
                json={"password": SUPERVISOR_PASSWORD},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)
            metrics = client.get("/metrics")
            self.assertEqual(metrics.status_code, 200)
            self.assertIn("http_requests_total", metrics.text)
            self.assertIn("http_request_duration_seconds_bucket", metrics.text)
            self.assertIn("cargo_http_p50_ms", metrics.text)
            self.assertIn("cargo_http_p95_ms", metrics.text)
            self.assertIn("tool_calls_total", metrics.text)

    def test_metrics_token_allows_scraping_without_session(self):
        with patch.dict(os.environ, {"METRICS_TOKEN": "metrics-test-token"}):
            with TestClient(app) as client:
                denied = client.get("/metrics")
                self.assertEqual(denied.status_code, 401)
                allowed = client.get(
                    "/metrics",
                    headers={"Authorization": "Bearer metrics-test-token"},
                )
                self.assertEqual(allowed.status_code, 200)

    def test_readiness_degrades_when_audit_is_not_writable(self):
        with TestClient(app) as client:
            original = app.state.agent.audit
            with tempfile.TemporaryDirectory() as temp_dir:
                blocker = Path(temp_dir) / "blocked"
                blocker.write_text("file", encoding="utf-8")
                broken = AuditLog(
                    blocker / "audit.jsonl",
                    fallback_path=blocker / "fallback.jsonl",
                )
                app.state.agent.audit = broken
                try:
                    ready = client.get("/health/ready")
                finally:
                    app.state.agent.audit = original
                self.assertEqual(ready.status_code, 503)
                self.assertFalse(ready.json()["checks"]["audit"]["health"]["ok"])
                snapshot = METRICS.snapshot()
                self.assertGreaterEqual(snapshot["audit_write_failures"], 1)

    def test_json_formatter_and_percentile(self):
        formatter = JsonFormatter()
        with log_context("req-format-123456"):
            record = logging_record("hello", extra={"event": "unit_test"})
            payload = json.loads(formatter.format(record))
        self.assertEqual(payload["message"], "hello")
        self.assertEqual(payload["request_id"], "req-format-123456")
        self.assertEqual(payload["event"], "unit_test")
        self.assertEqual(percentile([1, 2, 3, 4, 5], 0.5), 3)
        self.assertEqual(percentile([], 0.95), 0)


def logging_record(message: str, *, extra: dict | None = None) -> "logging.LogRecord":
    record = logging.getLogger("cargo_agent_lc.test").makeRecord(
        "cargo_agent_lc.test",
        20,
        __file__,
        1,
        message,
        (),
        None,
        extra=extra,
    )
    return record


class TestAdminServerSideFilters(unittest.TestCase):
    def test_admin_audit_filters_pagination_and_streaming_csv(self):
        with TestClient(app) as client:
            app.state.auth.rate_limiter.clear("testclient")
            nickname = f"筛选员工{uuid.uuid4().hex[:6]}"
            self.assertEqual(client.post(
                "/auth/register",
                json={
                    "nickname": nickname,
                    "password": "filter-password-123",
                    "role": "warehouse_keeper",
                    "avatar_data_url": None,
                },
                headers=ORIGIN_HEADERS,
            ).status_code, 201)
            for index in range(2):
                self.assertEqual(client.post(
                    "/chat",
                    json={
                        "text": f"从A仓调{index + 1}箱牛奶到B仓",
                        "session_id": f"filter-{index}",
                    },
                    headers=ORIGIN_HEADERS,
                ).status_code, 200)
            today = date.today().isoformat()
            page = client.get(
                "/admin/audit",
                params={
                    "start": today,
                    "end": today,
                    "event": "tool_call",
                    "warehouse": "WH-A",
                    "status": "done",
                    "q": nickname,
                    "page": 1,
                    "page_size": 1,
                },
            )
            self.assertEqual(page.status_code, 200)
            data = page.json()
            self.assertEqual(data["page_size"], 1)
            self.assertEqual(len(data["items"]), 1)
            self.assertGreaterEqual(data["total"], 2)
            self.assertEqual(data["items"][0]["event"], "tool_call")
            self.assertEqual(data["items"][0]["status"], "done")

            second = client.get(
                "/admin/audit",
                params={
                    "event": "tool_call",
                    "warehouse": "WH-A",
                    "status": "done",
                    "page": 2,
                    "page_size": 1,
                },
            ).json()
            self.assertEqual(second["page"], 2)
            self.assertNotEqual(
                data["items"][0]["event_id"],
                second["items"][0]["event_id"],
            )

            overview_filtered = client.get(
                "/admin/overview",
                params={
                    "start": today,
                    "end": today,
                    "event": "tool_call",
                    "warehouse": "WH-A",
                    "status": "done",
                    "page": 1,
                    "page_size": 1,
                },
            )
            self.assertEqual(overview_filtered.status_code, 200)
            overview_payload = overview_filtered.json()
            self.assertEqual(len(overview_payload["events"]), 1)
            self.assertGreaterEqual(overview_payload["pagination"]["total"], 2)
            self.assertEqual(overview_payload["pagination"]["page_size"], 1)

            exported = client.get(
                "/admin/audit/export",
                params={
                    "event": "tool_call",
                    "warehouse": "WH-A",
                    "status": "done",
                },
            )
            self.assertEqual(exported.status_code, 200)
            self.assertTrue(exported.content.startswith(b"\xef\xbb\xbfts,event"))
            self.assertIn("tool_call", exported.text)
            self.assertLessEqual(len(exported.text.splitlines()), 3)


class TestKnowledgeGovernance(unittest.TestCase):
    def test_metadata_and_evaluation_metrics(self):
        knowledge = KnowledgeBase(ROOT / "knowledge")
        status = knowledge.status()
        self.assertEqual(len(status["document_metadata"]), status["documents"])
        for document in status["document_metadata"]:
            self.assertTrue(document["version"])
            self.assertTrue(document["owner"])
            self.assertTrue(document["effective_from"])
            self.assertTrue(document["expires_at"])
            self.assertEqual(document["status"], "active")
            self.assertTrue(document["indexed"])
        evaluation = knowledge.evaluate(top_k=3)
        metrics = evaluation["metrics"]
        self.assertGreaterEqual(metrics["recall_at_k"], 0.9)
        self.assertGreaterEqual(metrics["mrr"], 0.9)
        self.assertGreaterEqual(metrics["source_accuracy"], 0.9)
        self.assertEqual(metrics["no_answer_refusal_rate"], 1.0)

    def test_deprecated_and_expired_documents_are_not_retrieved(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "active.md").write_text(
                "---\nversion: 2.0\nowner: 运营组\n"
                "effective_from: 2026-01-01\nexpires_at: 2027-12-31\n"
                "status: active\n---\n# 有效流程\n\n有效流程要求核对批次。\n",
                encoding="utf-8",
            )
            (root / "expired.md").write_text(
                "---\nversion: 1.0\nowner: 运营组\n"
                "effective_from: 2024-01-01\nexpires_at: 2025-01-01\n"
                "status: active\n---\n# 旧流程\n\n旧流程已经作废销毁。\n",
                encoding="utf-8",
            )
            (root / "deprecated.md").write_text(
                "---\nversion: 1.0\nowner: 运营组\n"
                "effective_from: 2026-01-01\nexpires_at: 2027-12-31\n"
                "status: deprecated\n---\n# 淘汰规则\n\n淘汰规则不再适用。\n",
                encoding="utf-8",
            )
            knowledge = KnowledgeBase(root, today=date(2026, 12, 15))
            status = knowledge.status()
            self.assertEqual(status["documents"], 3)
            self.assertEqual(status["indexed_documents"], 1)
            metadata = {item["source"]: item for item in status["document_metadata"]}
            self.assertFalse(metadata["expired.md"]["indexed"])
            self.assertFalse(metadata["deprecated.md"]["indexed"])
            self.assertTrue(knowledge.search("有效流程核对批次"))
            self.assertFalse(knowledge.search("作废销毁"))
            self.assertFalse(knowledge.search("淘汰规则不再适用"))

    def test_knowledge_evaluation_endpoint_requires_supervisor(self):
        with TestClient(app) as client:
            app.state.auth.rate_limiter.clear("testclient")
            self.assertEqual(client.post(
                "/auth/login",
                json={"password": EMPLOYEE_PASSWORD},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)
            self.assertEqual(client.get("/knowledge/evaluation").status_code, 403)
            client.cookies.clear()
            self.assertEqual(client.post(
                "/auth/login",
                json={"password": SUPERVISOR_PASSWORD},
                headers=ORIGIN_HEADERS,
            ).status_code, 200)
            response = client.get("/knowledge/evaluation")
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json()["available"])
            self.assertIn("mrr", response.json()["metrics"])


if __name__ == "__main__":
    unittest.main()
