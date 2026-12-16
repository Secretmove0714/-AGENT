from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from insight_mas.web.app import create_app
from tests.support import build_test_runtime, clone_demo_project


class WebAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_dir = tempfile.TemporaryDirectory(prefix="insight-mas-web-")
        cls.root = Path(cls.temp_dir.name) / "workspace"
        config = clone_demo_project(cls.root)
        cls.runtime, cls.executor = build_test_runtime(config)
        cls.client = TestClient(create_app(cls.root, runtime=cls.runtime))

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.close()
        cls.runtime.close()
        cls.temp_dir.cleanup()

    def test_home_page_and_static_assets(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers["content-type"])
        self.assertIn("Insight MAS", response.text)
        self.assertIn("/static/app.css", response.text)
        self.assertIn('type="module"', response.text)
        self.assertIn("/static/app.js?v=0.5.0", response.text)
        self.assertIn("/static/js/theme-init.js?v=0.5.0", response.text)
        self.assertIn('id="themeToggle"', response.text)
        self.assertIn('id="stopWaitBtn"', response.text)
        self.assertIn('class="skip-link"', response.text)
        self.assertIn('class="loading-note"', response.text)
        self.assertIn("流程示意", response.text)

        css = self.client.get("/static/app.css")
        self.assertEqual(css.status_code, 200)
        self.assertIn("--sidebar-width", css.text)
        self.assertIn(":focus-visible", css.text)
        self.assertIn(".table-toolbar", css.text)
        self.assertIn(".evidence-toolbar", css.text)
        self.assertIn('html[data-theme="dark"]', css.text)
        self.assertIn(".result-outline", css.text)
        self.assertIn(".chart-tooltip", css.text)

        js = self.client.get("/static/app.js")
        self.assertEqual(js.status_code, 200)
        self.assertIn('from "./js/dom.js"', js.text)
        self.assertIn("AbortController", js.text)
        self.assertIn("IntersectionObserver", js.text)
        self.assertIn("reduceRequestState", js.text)
        self.assertIn("attachChartInteractions", js.text)
        self.assertIn("function trapSidebarFocus", js.text)
        self.assertIn("handleRoleSwitchKeydown", js.text)
        self.assertIn("function focusComposer", js.text)
        self.assertIn("function buildResultOutline", js.text)
        self.assertNotIn("innerHTML", js.text)
        self.assertNotIn("outerHTML", js.text)

        modules = {
            "/static/js/dom.js": ["export function el", "textContent", "export function icon"],
            "/static/js/format.js": [
                "export function escapeCsvCell",
                "export function compareTableRows",
                "export function niceScale",
            ],
            "/static/js/export.js": ["export function downloadTableCsv", "export function downloadChartSvg"],
            "/static/js/charts.js": ["export function createChartSvg", "data-point-index"],
            "/static/js/table.js": ["export function buildTablePanel", "aria-sort"],
            "/static/js/evidence.js": ["export function buildEvidenceTracePanel", "applyKindFilter"],
            "/static/js/theme.js": ["export function applyTheme", "resolveTheme"],
            "/static/js/theme-init.js": ["dataset.theme"],
            "/static/js/request.js": ["export function reduceRequestState"],
        }
        for path, snippets in modules.items():
            asset = self.client.get(path)
            self.assertEqual(asset.status_code, 200, path)
            self.assertIn("javascript", asset.headers["content-type"], path)
            for snippet in snippets:
                self.assertIn(snippet, asset.text, f"{path} missing {snippet}")
            self.assertNotIn("innerHTML", asset.text, path)
            self.assertNotIn("outerHTML", asset.text, path)

        module_package = self.client.get("/static/package.json")
        self.assertEqual(module_package.status_code, 200)
        self.assertEqual(module_package.json()["type"], "module")

        favicon = self.client.get("/favicon.svg")
        self.assertEqual(favicon.status_code, 200)
        self.assertIn("image/svg+xml", favicon.headers["content-type"])

    def test_health_meta_and_docs(self) -> None:
        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "ok")
        self.assertEqual(health.json()["version"], "0.5.0")
        self.assertEqual(health.json()["dataset_rows"], 36)
        self.assertTrue(health.json()["readonly"])
        self.assertEqual(health.json()["database_backend"], "postgresql")
        self.assertEqual(health.json()["graph_engine"], "langgraph")

        meta = self.client.get("/api/meta")
        self.assertEqual(meta.status_code, 200)
        payload = meta.json()
        self.assertEqual(payload["app_name"], "Insight MAS")
        self.assertEqual([role["id"] for role in payload["roles"]], ["analyst", "finance", "viewer"])
        self.assertEqual(len(payload["agents"]), 7)
        self.assertEqual(payload["dataset"]["metrics"], 5)
        self.assertTrue(payload["prompts"])
        self.assertIn("演示模式", payload["mode_notice"])

        docs = self.client.get("/docs")
        self.assertEqual(docs.status_code, 200)
        self.assertIn("Swagger", docs.text)

    def test_region_share_analysis_response(self) -> None:
        response = self.client.post(
            "/api/analyze",
            json={
                "question": "按地区统计销售额，并给出占比",
                "role": "analyst",
                "session_id": "web-test-session",
            },
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "completed")
        self.assertEqual(payload["role_label"], "分析师")
        self.assertEqual(payload["session_id"], "web-test-session")
        self.assertIsNone(payload["error"])
        self.assertGreaterEqual(len(payload["findings"]), 2)
        self.assertGreaterEqual(len(payload["charts"]), 1)

        chart = payload["charts"][0]
        self.assertEqual(chart["kind"], "bar")
        self.assertEqual(chart["x_field"], "region")
        self.assertEqual(chart["y_field"], "sales_amount")
        self.assertEqual(len(chart["points"]), 4)
        self.assertTrue(all(isinstance(point["value"], (int, float)) for point in chart["points"]))

        table = payload["table"]
        self.assertEqual([column["label"] for column in table["columns"]], ["指标", "地区", "指标值", "占比"])
        self.assertEqual(len(table["rows"]), 4)
        self.assertIn("30.71%", [cell for row in table["rows"] for cell in row])

        kinds = [item["kind"] for item in payload["evidence"]]
        self.assertIn("metric_definition", kinds)
        self.assertIn("query_result", kinds)
        self.assertIn("computation", kinds)
        self.assertEqual(payload["query"]["params_text"], "[]")
        self.assertIn("SELECT", payload["query"]["sql"])
        self.assertIn("GROUP BY", payload["query"]["sql"])
        self.assertTrue(payload["trace"])
        self.assertTrue(any("30.71%" in item["statement"] for item in payload["findings"]))
        self.assertIn("按地区统计销售额，并给出占比", payload["report_markdown"])
        self.assertEqual(payload["budget"]["sql_queries"], 1)

    def test_trend_response_contains_line_chart_points(self) -> None:
        response = self.client.post(
            "/api/analyze",
            json={"question": "2025 年各月销售额趋势", "role": "analyst"},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "completed")
        self.assertEqual(len(payload["charts"]), 1)
        chart = payload["charts"][0]
        self.assertEqual(chart["kind"], "line")
        self.assertEqual(len(chart["points"]), 12)
        self.assertEqual(chart["points"][0]["label"], "2025-01")
        self.assertEqual(payload["query"]["params_text"], '["2025-01-01", "2025-12-31"]')
        self.assertEqual(payload["filters"][0]["label"], "下单日期")
        self.assertEqual(payload["filters"][0]["operator_label"], "介于")

    def test_ambiguous_request_returns_clarification_without_data(self) -> None:
        response = self.client.post(
            "/api/analyze",
            json={"question": "分析一下业绩", "role": "analyst"},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "needs_clarification")
        self.assertIsNotNone(payload["clarification"])
        self.assertIn("指标", payload["clarification"]["question"])
        self.assertEqual(payload["findings"], [])
        self.assertEqual(payload["charts"], [])
        self.assertIsNone(payload["table"])
        self.assertEqual(payload["evidence"], [])
        self.assertEqual(payload["budget"]["sql_queries"], 0)

    def test_role_permissions_are_enforced_and_failed_response_hides_results(self) -> None:
        denied = self.client.post(
            "/api/analyze",
            json={"question": "按地区统计毛利", "role": "analyst"},
        )
        self.assertEqual(denied.status_code, 200)
        payload = denied.json()
        self.assertEqual(payload["status"], "failed")
        self.assertEqual(payload["error"]["code"], "ACCESS_DENIED")
        self.assertIn("毛利", payload["error"]["message"])
        self.assertEqual(payload["findings"], [])
        self.assertEqual(payload["charts"], [])
        self.assertIsNone(payload["table"])
        self.assertIsNone(payload["query"])
        self.assertEqual(payload["evidence"], [])
        self.assertIsNone(payload["report_markdown"])
        self.assertTrue(payload["trace"])

        allowed = self.client.post(
            "/api/analyze",
            json={"question": "按地区统计毛利", "role": "finance"},
        )
        self.assertEqual(allowed.status_code, 200)
        finance_payload = allowed.json()
        self.assertEqual(finance_payload["status"], "completed")
        self.assertEqual(finance_payload["role_label"], "财务")
        self.assertIn("cost", finance_payload["query"]["sql"])
        self.assertIn("毛利", finance_payload["report_markdown"])

    def test_request_validation(self) -> None:
        blank = self.client.post("/api/analyze", json={"question": "   ", "role": "analyst"})
        self.assertEqual(blank.status_code, 422)

        too_long = self.client.post(
            "/api/analyze",
            json={"question": "销" * 401, "role": "analyst"},
        )
        self.assertEqual(too_long.status_code, 422)

        invalid_role = self.client.post(
            "/api/analyze",
            json={"question": "按地区统计销售额", "role": "super_admin"},
        )
        self.assertEqual(invalid_role.status_code, 422)

        extra_field = self.client.post(
            "/api/analyze",
            json={"question": "按地区统计销售额", "role": "analyst", "is_admin": True},
        )
        self.assertEqual(extra_field.status_code, 422)


if __name__ == "__main__":
    unittest.main()
