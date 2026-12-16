from __future__ import annotations

import unittest
from dataclasses import replace

from langchain_core.runnables import RunnableLambda
from langchain_openai import ChatOpenAI

from insight_mas.agents.llm_planner import (
    LLMPlanDraft,
    LangChainPlannerAgent,
    build_chat_model,
)
from insight_mas.config import RuntimeConfig
from insight_mas.domain.models import Principal, TaskState
from insight_mas.tools.catalog import CatalogTool
from tests.support import PROJECT_ROOT


class _FakeStructuredModel:
    def __init__(self, draft: LLMPlanDraft) -> None:
        self.draft = draft

    def with_structured_output(self, schema):
        assert schema is LLMPlanDraft
        return RunnableLambda(lambda _input: self.draft)


class LangChainPlannerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.config = RuntimeConfig.for_project(PROJECT_ROOT)
        cls.catalog = CatalogTool(
            cls.config.catalog_path, cls.config.root_dir
        )
        cls.principal = Principal(user_id="u", roles=["analyst"])

    def _state(self, question: str) -> TaskState:
        return TaskState(question=question, principal=self.principal)

    def test_langchain_structured_draft_maps_to_validated_plan(self) -> None:
        draft = LLMPlanDraft(
            metric_keys=["sales_amount"],
            dimension_keys=["region"],
            operations=["share"],
            intent="breakdown",
        )
        planner = LangChainPlannerAgent(
            self.catalog,
            model=_FakeStructuredModel(draft),
        )
        plan = planner.run(
            self._state("按地区统计销售额，并给出占比")
        )
        self.assertFalse(plan.requires_clarification)
        self.assertEqual(plan.dataset_id, "sales_demo")
        self.assertEqual(plan.metrics[0].key, "sales_amount")
        self.assertEqual(plan.dimensions[0].key, "region")
        self.assertEqual(plan.operations, ["share"])

    def test_langchain_trend_draft_adds_year_filter_and_line_intent(self) -> None:
        draft = LLMPlanDraft(
            metric_keys=["sales_amount"],
            dimension_keys=["month"],
            years=[2025],
            intent="trend",
        )
        planner = LangChainPlannerAgent(
            self.catalog,
            model=_FakeStructuredModel(draft),
        )
        plan = planner.run(self._state("看看 2025 年每月销售额"))
        self.assertEqual(plan.intent, "trend")
        self.assertEqual(plan.filters[0].operator, "between")
        self.assertEqual(
            plan.filters[0].value,
            ["2025-01-01", "2025-12-31"],
        )
        self.assertEqual(plan.dimensions[0].key, "month")

    def test_invalid_llm_selection_falls_back_to_deterministic_planner(self) -> None:
        draft = LLMPlanDraft(
            metric_keys=["not_a_metric"],
            dimension_keys=["region"],
        )
        planner = LangChainPlannerAgent(
            self.catalog,
            model=_FakeStructuredModel(draft),
        )
        state = self._state("按地区统计销售额，并给出占比")
        plan = planner.run(state)
        self.assertEqual(plan.metrics[0].key, "sales_amount")
        self.assertEqual(plan.dimensions[0].key, "region")
        self.assertTrue(
            any("LangChain" in warning for warning in state.warnings)
        )

    def test_chat_model_is_optional(self) -> None:
        disabled = replace(
            self.config,
            llm_api_key=None,
            llm_model=None,
            llm_base_url=None,
        )
        self.assertIsNone(build_chat_model(disabled))
        configured = replace(
            self.config,
            llm_api_key="sk-test",
            llm_model="gpt-4o-mini",
            llm_base_url="https://example.invalid/v1",
        )
        model = build_chat_model(configured)
        self.assertIsInstance(model, ChatOpenAI)


if __name__ == "__main__":
    unittest.main()

