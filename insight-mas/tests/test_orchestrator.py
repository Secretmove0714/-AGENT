from __future__ import annotations

import unittest
from dataclasses import replace

from langgraph.checkpoint.memory import MemorySaver

from insight_mas.domain.errors import QueryTimeoutError
from insight_mas.domain.models import (
    EvidenceKind,
    Principal,
    ReviewIssue,
    ReviewResult,
    TaskStatus,
)
from insight_mas.agents.reviewer import ReviewerAgent
from tests.support import DemoProjectMixin, build_test_orchestrator


class OrchestratorTests(DemoProjectMixin, unittest.TestCase):
    analyst = Principal(user_id="u-analyst", roles=["analyst"])

    def test_region_share_analysis_end_to_end(self) -> None:
        state = self.orchestrator.run(
            "按地区统计销售额，并给出占比",
            self.analyst,
        )
        self.assertEqual(state.status, TaskStatus.COMPLETED, state.error)
        self.assertIsNone(state.error)
        self.assertIsNotNone(state.report)
        self.assertIsNotNone(state.review)
        self.assertTrue(state.review.passed)
        self.assertGreater(state.review.checked_claims, 0)
        self.assertEqual(len(state.charts), 1)
        self.assertEqual(state.charts[0].kind, "bar")
        self.assertEqual(state.charts[0].x_field, "region")
        self.assertEqual(state.charts[0].y_field, "sales_amount")
        self.assertTrue(
            any(item.kind == EvidenceKind.COMPUTATION for item in state.evidence)
        )
        self.assertIn("3,358,500.00", state.report.markdown)
        self.assertIn("30.71%", state.report.markdown)
        self.assertIn("查询复现", state.report.markdown)
        self.assertIn("证据索引", state.report.markdown)
        self.assertEqual(state.budget.sql_queries, 1)
        self.assertEqual(state.budget.repair_attempts, 0)
        self.assertLessEqual(state.budget.steps_used, self.config.max_steps)
        self.assertEqual(
            self.orchestrator.task_store.get_task(state.task_id).status,
            TaskStatus.COMPLETED,
        )

    def test_orchestrator_compiles_langgraph_state_graph_with_checkpointer(self) -> None:
        graph_nodes = set(self.orchestrator.graph.get_graph().nodes)
        self.assertTrue(
            {
                "planning",
                "discovering",
                "querying",
                "analyzing",
                "visualizing",
                "reviewing",
                "repairing",
                "reporting",
            }.issubset(graph_nodes)
        )
        self.assertIsInstance(self.orchestrator.checkpointer, MemorySaver)

    def test_dated_trend_uses_parameterized_year_filter_and_line_chart(self) -> None:
        state = self.orchestrator.run("2025 年各月销售额趋势", self.analyst)
        self.assertEqual(state.status, TaskStatus.COMPLETED, state.error)
        self.assertEqual(len(state.evidence), 2)
        query = next(
            item for item in state.evidence if item.kind == EvidenceKind.QUERY_RESULT
        )
        self.assertEqual(query.row_count, 12)
        self.assertEqual(query.params, ["2025-01-01", "2025-12-31"])
        self.assertIn('"order_date"', query.sql or "")
        self.assertEqual(len(state.charts), 1)
        self.assertEqual(state.charts[0].kind, "line")
        self.assertEqual(state.charts[0].x_field, "month")
        self.assertIn("2025 年各月销售额趋势", state.report.markdown)

    def test_ambiguous_request_pauses_for_clarification_without_querying(self) -> None:
        state = self.orchestrator.run("分析一下业绩", self.analyst)
        self.assertEqual(state.status, TaskStatus.NEEDS_CLARIFICATION)
        self.assertIsNotNone(state.clarification)
        self.assertIn("指标", state.clarification.question)
        self.assertIsNone(state.report)
        self.assertEqual(state.budget.sql_queries, 0)
        self.assertEqual(state.evidence, [])

    def test_confidential_metric_is_blocked_for_analyst(self) -> None:
        state = self.orchestrator.run("按地区统计毛利", self.analyst)
        self.assertEqual(state.status, TaskStatus.FAILED)
        self.assertIsNotNone(state.error)
        self.assertEqual(state.error.code, "ACCESS_DENIED")
        self.assertIn("毛利", state.error.message)
        self.assertIsNone(state.report)
        self.assertEqual(state.budget.sql_queries, 0)

    def test_confidential_metric_runs_for_finance_role(self) -> None:
        finance = Principal(user_id="u-finance", roles=["finance"])
        state = self.orchestrator.run("按地区统计毛利", finance)
        self.assertEqual(state.status, TaskStatus.COMPLETED, state.error)
        self.assertIn("毛利", state.report.markdown)
        query = next(
            item for item in state.evidence if item.kind == EvidenceKind.QUERY_RESULT
        )
        self.assertIn('"cost"', query.sql or "")

    def test_non_additive_metric_share_is_rejected(self) -> None:
        state = self.orchestrator.run("按地区统计客单价占比", self.analyst)
        self.assertEqual(state.status, TaskStatus.FAILED)
        self.assertIsNotNone(state.error)
        self.assertEqual(state.error.code, "INVALID_PLAN")
        self.assertEqual(state.budget.sql_queries, 0)

    def test_transient_query_failure_is_retried_once(self) -> None:
        orchestrator = build_test_orchestrator(self.config)
        self.addCleanup(orchestrator.close)
        original_execute = orchestrator.query.executor.execute
        calls = {"count": 0}

        def flaky_execute(*args, **kwargs):
            calls["count"] += 1
            if calls["count"] == 1:
                raise QueryTimeoutError()
            return original_execute(*args, **kwargs)

        orchestrator.query.executor.execute = flaky_execute  # type: ignore[method-assign]
        state = orchestrator.run("按地区统计销售额", self.analyst)
        self.assertEqual(state.status, TaskStatus.COMPLETED, state.error)
        self.assertEqual(calls["count"], 2)
        self.assertEqual(state.budget.sql_queries, 1)
        self.assertTrue(
            any(item.action == "agent_retry" for item in state.audit)
        )

    def test_reviewer_can_trigger_one_visualization_repair(self) -> None:
        orchestrator = build_test_orchestrator(self.config)
        self.addCleanup(orchestrator.close)

        class FlakyReviewer(ReviewerAgent):
            def __init__(self) -> None:
                self.calls = 0

            def run(self, state):
                self.calls += 1
                if self.calls == 1:
                    return ReviewResult(
                        passed=False,
                        issues=[
                            ReviewIssue(
                                code="CHART_TEST_FAILURE",
                                message="simulated chart issue",
                            )
                        ],
                        checked_claims=len(state.findings),
                        retry_from=TaskStatus.VISUALIZING,
                    )
                return super().run(state)

        orchestrator.reviewer = FlakyReviewer()  # type: ignore[assignment]
        state = orchestrator.run("按地区统计销售额", self.analyst)
        self.assertEqual(state.status, TaskStatus.COMPLETED, state.error)
        self.assertEqual(state.budget.repair_attempts, 1)
        self.assertTrue(state.charts[0].chart_id.endswith("-r1"))
        self.assertTrue(
            any(item.action == "transition" and item.details.get("to") == "repairing" for item in state.audit)
        )

    def test_review_failure_after_repair_budget_blocks_report(self) -> None:
        orchestrator = build_test_orchestrator(self.config)
        self.addCleanup(orchestrator.close)

        class AlwaysFailReviewer(ReviewerAgent):
            def run(self, state):
                return ReviewResult(
                    passed=False,
                    issues=[
                        ReviewIssue(
                            code="TEST_REVIEW_FAILURE",
                            message="simulated persistent review failure",
                        )
                    ],
                    checked_claims=len(state.findings),
                    retry_from=TaskStatus.VISUALIZING,
                )

        orchestrator.reviewer = AlwaysFailReviewer()  # type: ignore[assignment]
        state = orchestrator.run("按地区统计销售额", self.analyst)
        self.assertEqual(state.status, TaskStatus.FAILED)
        self.assertIsNotNone(state.error)
        self.assertEqual(state.error.code, "REVIEW_FAILED")
        self.assertIsNone(state.report)
        self.assertEqual(state.budget.repair_attempts, 1)

    def test_step_budget_is_enforced(self) -> None:
        tiny_config = replace(self.config, max_steps=2)
        orchestrator = build_test_orchestrator(tiny_config)
        self.addCleanup(orchestrator.close)
        state = orchestrator.run("按地区统计销售额", self.analyst)
        self.assertEqual(state.status, TaskStatus.FAILED)
        self.assertIsNotNone(state.error)
        self.assertEqual(state.error.code, "BUDGET_EXHAUSTED")
        self.assertEqual(state.budget.sql_queries, 0)


if __name__ == "__main__":
    unittest.main()

