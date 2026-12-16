from __future__ import annotations

from insight_mas.agents.base import BaseAgent
from insight_mas.domain.errors import PlanValidationError
from insight_mas.domain.models import (
    AgentRole,
    AnalyticsResult,
    EvidenceKind,
    Finding,
    TaskState,
)
from insight_mas.tools.analytics import SafeAnalyticsTool
from insight_mas.tools.evidence import build_evidence
from insight_mas.tools.formatting import format_number, format_percent


class AnalyticsAgent(BaseAgent):
    """Computes bounded aggregate claims and attaches explicit evidence references."""

    role = AgentRole.ANALYTICS

    def __init__(self, tool: SafeAnalyticsTool | None = None) -> None:
        self.tool = tool or SafeAnalyticsTool()

    def run(self, state: TaskState) -> AnalyticsResult:
        plan = state.plan
        discovery = state.discovery
        result = state.query_result
        query_evidence_id = state.query_evidence_id
        if (
            plan is None
            or discovery is None
            or result is None
            or query_evidence_id is None
        ):
            raise PlanValidationError("缺少统计分析所需的查询结果。")

        attempt = state.budget.repair_attempts
        if result.truncated:
            finding = Finding(
                finding_id=f"find-truncated-r{attempt}",
                statement="查询结果超过行数上限，未生成汇总或占比结论；请增加筛选条件后重试。",
                evidence_ids=[query_evidence_id],
            )
            return AnalyticsResult(
                findings=[finding],
                warnings=["查询结果已截断，禁止基于不完整样本计算合计或占比。"],
            )

        if not result.rows:
            names = "、".join(metric.name for metric in discovery.metrics)
            return AnalyticsResult(
                findings=[
                    Finding(
                        finding_id=f"find-empty-r{attempt}",
                        statement=f"在所选范围内未查询到「{names}」相关数据。",
                        evidence_ids=[query_evidence_id],
                    )
                ],
                warnings=["查询未返回符合条件的数据。"],
            )

        dimension_count = len(discovery.dimensions)
        findings: list[Finding] = []

        if dimension_count == 0:
            for index, metric in enumerate(discovery.metrics):
                value = result.rows[0][index]
                cited_values: list[float] = []
                try:
                    cited_values.append(self.tool.numeric(value))
                except ValueError:
                    pass
                findings.append(
                    Finding(
                        finding_id=f"find-total-{metric.key}-r{attempt}",
                        statement=f"「{metric.name}」为 {format_number(value)}。",
                        evidence_ids=[query_evidence_id],
                        cited_values=cited_values,
                    )
                )
            return AnalyticsResult(findings=findings)

        share_requested = "share" in plan.operations
        repair = state.budget.repair_attempts
        share_evidence_id = f"ev-calc-share-r{repair}"
        summary_evidence_id = f"ev-calc-summary-r{repair}"
        share_rows: list[list[object]] = []
        summary_rows: list[list[object]] = []
        warnings: list[str] = []

        for index, metric in enumerate(discovery.metrics):
            column_index = dimension_count + index
            values: list[float] = []
            try:
                values = [self.tool.numeric(row[column_index]) for row in result.rows]
            except ValueError:
                warnings.append(f"指标「{metric.name}」包含非数值结果，未生成自动结论。")
                continue

            max_position = max(range(len(result.rows)), key=lambda pos: values[pos])
            top_row = result.rows[max_position]
            display_values = [row[column_index] for row in result.rows]
            group_label = " / ".join(str(top_row[pos]) for pos in range(dimension_count))

            if share_requested and metric.aggregation in {"sum", "count"}:
                try:
                    total, shares = self.tool.compute_shares(result.rows, column_index)
                except ValueError:
                    warnings.append(f"指标「{metric.name}」合计为零，无法计算占比。")
                else:
                    for row_index, row in enumerate(result.rows):
                        share_rows.append(
                            [
                                metric.alias,
                                *row[:dimension_count],
                                display_values[row_index],
                                shares[row_index],
                            ]
                        )
                    summary_rows.append([metric.alias, "total", total])
                    findings.append(
                        Finding(
                            finding_id=f"find-total-{metric.key}-r{repair}",
                            statement=f"所选范围内，「{metric.name}」合计为 {format_number(total)}。",
                            evidence_ids=[summary_evidence_id],
                            cited_values=[total],
                        )
                    )
                    findings.append(
                        Finding(
                            finding_id=f"find-top-{metric.key}-r{repair}",
                            statement=(
                                f"「{metric.name}」最高的是 {group_label}，"
                                f"为 {format_number(display_values[max_position])}，"
                                f"占合计的 {format_percent(shares[max_position])}。"
                            ),
                            evidence_ids=[share_evidence_id],
                            cited_values=[values[max_position], shares[max_position]],
                        )
                    )
                    continue

            findings.append(
                Finding(
                    finding_id=f"find-top-{metric.key}-r{repair}",
                    statement=(
                        f"「{metric.name}」最高的是 {group_label}，"
                        f"为 {format_number(display_values[max_position])}。"
                    ),
                    evidence_ids=[query_evidence_id],
                    cited_values=[values[max_position]],
                )
            )

        share_evidence = None
        summary_evidence = None
        if share_rows:
            share_evidence = build_evidence(
                share_evidence_id,
                EvidenceKind.COMPUTATION,
                title="占比计算结果",
                source=f"computation:{query_evidence_id}",
                generated_by=self.role,
                columns=[
                    "metric",
                    *[dimension.alias for dimension in discovery.dimensions],
                    "value",
                    "share",
                ],
                rows=share_rows,
                details={
                    "formula": "share = value / sum(value over all groups)",
                    "query_evidence_id": query_evidence_id,
                },
            )
        if summary_rows:
            summary_evidence = build_evidence(
                summary_evidence_id,
                EvidenceKind.COMPUTATION,
                title="合计计算结果",
                source=f"computation:{query_evidence_id}",
                generated_by=self.role,
                columns=["metric", "statistic", "value"],
                rows=summary_rows,
                details={
                    "formula": "total = sum(value over all groups)",
                    "query_evidence_id": query_evidence_id,
                },
            )

        return AnalyticsResult(
            findings=findings,
            summary_evidence=summary_evidence,
            share_evidence=share_evidence,
            warnings=warnings,
        )

