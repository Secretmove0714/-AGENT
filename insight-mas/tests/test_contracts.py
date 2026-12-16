from __future__ import annotations

import unittest

from pydantic import ValidationError

from insight_mas.domain.models import (
    AnalysisPlan,
    FilterRequest,
    Principal,
    TaskState,
    TaskStatus,
)


class ContractTests(unittest.TestCase):
    def test_clarification_plan_requires_a_question(self) -> None:
        with self.assertRaises(ValidationError):
            AnalysisPlan(question="分析业绩", requires_clarification=True)

    def test_executable_plan_requires_metric_and_safe_dataset_id(self) -> None:
        with self.assertRaises(ValidationError):
            AnalysisPlan(question="总销售额", dataset_id="sales_demo")
        with self.assertRaises(ValidationError):
            AnalysisPlan(
                question="总销售额",
                dataset_id="sales; DROP TABLE sales",
                metrics=[{"key": "sales_amount", "alias": "sales_amount"}],
            )

    def test_filter_value_shape_is_validated(self) -> None:
        with self.assertRaises(ValidationError):
            FilterRequest(field="order_date", operator="between", value=["2025-01-01"])
        with self.assertRaises(ValidationError):
            FilterRequest(field="region", operator="in", value=[])
        valid = FilterRequest(
            field="order_date",
            operator="between",
            value=["2025-01-01", "2025-12-31"],
        )
        self.assertEqual(valid.operator, "between")

    def test_task_state_json_roundtrip(self) -> None:
        state = TaskState(
            question="按地区统计销售额",
            principal=Principal(user_id="u-1", roles=["Analyst", "analyst"]),
            status=TaskStatus.RECEIVED,
        )
        restored = TaskState.model_validate_json(state.model_dump_json())
        self.assertEqual(restored.question, state.question)
        self.assertEqual(restored.principal.roles, ["analyst"])
        self.assertEqual(restored.schema_version, "1.0")


if __name__ == "__main__":
    unittest.main()

