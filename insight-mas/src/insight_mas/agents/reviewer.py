from __future__ import annotations

import math
from decimal import Decimal
from typing import Any

from insight_mas.agents.base import BaseAgent
from insight_mas.domain.models import (
    AgentRole,
    Evidence,
    EvidenceKind,
    ReviewIssue,
    ReviewResult,
    TaskState,
    TaskStatus,
)


class ReviewerAgent(BaseAgent):
    """Independently verifies traceability and numeric grounding before reporting."""

    role = AgentRole.REVIEWER

    @staticmethod
    def _numeric_cells(evidence: Evidence) -> list[float]:
        values: list[float] = []
        for row in evidence.rows:
            for cell in row:
                if isinstance(cell, (int, float, Decimal)) and not isinstance(
                    cell, bool
                ):
                    number = float(cell)
                    if math.isfinite(number):
                        values.append(number)
        return values

    @staticmethod
    def _is_numeric(value: Any) -> bool:
        return (
            isinstance(value, (int, float, Decimal))
            and not isinstance(value, bool)
            and math.isfinite(float(value))
        )

    def run(self, state: TaskState) -> ReviewResult:
        evidence_by_id = {item.evidence_id: item for item in state.evidence}
        errors: list[ReviewIssue] = []
        warnings: list[ReviewIssue] = []
        checked_claims = 0

        query_evidence = evidence_by_id.get(state.query_evidence_id or "")
        if (
            state.query_result is None
            or query_evidence is None
            or query_evidence.kind != EvidenceKind.QUERY_RESULT
        ):
            errors.append(
                ReviewIssue(
                    code="QUERY_EVIDENCE_MISSING",
                    message="缺少可追溯的查询结果证据。",
                )
            )

        if state.query_result is not None and state.query_result.rows and not state.findings:
            errors.append(
                ReviewIssue(
                    code="NO_FINDINGS",
                    message="查询返回了数据，但没有可报告的结构化结论。",
                )
            )

        for finding in state.findings:
            checked_claims += 1
            missing = [
                evidence_id
                for evidence_id in finding.evidence_ids
                if evidence_id not in evidence_by_id
            ]
            if missing:
                errors.append(
                    ReviewIssue(
                        code="MISSING_EVIDENCE",
                        message=f"结论「{finding.finding_id}」引用了不存在的证据。",
                        evidence_id=missing[0],
                    )
                )
                continue

            numeric_cells: list[float] = []
            for evidence_id in finding.evidence_ids:
                numeric_cells.extend(
                    self._numeric_cells(evidence_by_id[evidence_id])
                )
            for cited in finding.cited_values:
                if not any(
                    math.isclose(
                        float(cited),
                        candidate,
                        rel_tol=1e-6,
                        abs_tol=1e-9,
                    )
                    for candidate in numeric_cells
                ):
                    errors.append(
                        ReviewIssue(
                            code="UNVERIFIED_NUMBER",
                            message=(
                                f"结论「{finding.finding_id}」中的数值 "
                                f"{cited} 无法在所引证据中核验。"
                            ),
                            evidence_id=finding.evidence_ids[0],
                        )
                    )
                    break

        for chart in state.charts:
            evidence = evidence_by_id.get(chart.dataset_evidence_id)
            if evidence is None or evidence.kind != EvidenceKind.QUERY_RESULT:
                errors.append(
                    ReviewIssue(
                        code="CHART_DATASET_MISSING",
                        message=f"图表「{chart.chart_id}」没有绑定有效的查询证据。",
                        evidence_id=chart.dataset_evidence_id,
                    )
                )
                continue
            if (
                chart.x_field not in evidence.columns
                or chart.y_field not in evidence.columns
            ):
                errors.append(
                    ReviewIssue(
                        code="CHART_FIELD_MISSING",
                        message=f"图表「{chart.chart_id}」引用了结果中不存在的字段。",
                        evidence_id=chart.dataset_evidence_id,
                    )
                )
                continue
            y_index = evidence.columns.index(chart.y_field)
            y_values = [row[y_index] for row in evidence.rows]
            if not y_values or not all(self._is_numeric(value) for value in y_values):
                errors.append(
                    ReviewIssue(
                        code="CHART_NON_NUMERIC",
                        message=f"图表「{chart.chart_id}」的纵轴不是有效的数值列。",
                        evidence_id=chart.dataset_evidence_id,
                    )
                )
            elif len(y_values) < 2:
                errors.append(
                    ReviewIssue(
                        code="CHART_INSUFFICIENT_DATA",
                        message=f"图表「{chart.chart_id}」的数据点不足以绘图。",
                        evidence_id=chart.dataset_evidence_id,
                    )
                )

        if state.query_result is not None and state.query_result.truncated:
            if state.charts:
                errors.append(
                    ReviewIssue(
                        code="CHART_ON_TRUNCATED_RESULT",
                        message="查询结果已截断，不应基于不完整数据生成图表。",
                    )
                )
            warnings.append(
                ReviewIssue(
                    code="QUERY_RESULT_TRUNCATED",
                    message="查询结果已截断，报告仅覆盖返回的部分数据。",
                    severity="warning",
                )
            )

        passed = not errors
        retry_from: TaskStatus | None = None
        if not passed:
            if all(issue.code.startswith("CHART_") for issue in errors):
                retry_from = TaskStatus.VISUALIZING
            else:
                retry_from = TaskStatus.QUERYING

        return ReviewResult(
            passed=passed,
            issues=[*errors, *warnings],
            checked_claims=checked_claims,
            retry_from=retry_from,
        )

