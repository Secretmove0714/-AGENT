from __future__ import annotations

from insight_mas.agents.base import BaseAgent
from insight_mas.domain.errors import PlanValidationError
from insight_mas.domain.models import (
    AgentRole,
    ChartSpec,
    TaskState,
    VisualizationArtifact,
)
from insight_mas.tools.analytics import SafeAnalyticsTool
from insight_mas.tools.formatting import format_number


class VisualizationAgent(BaseAgent):
    """Produces declarative, dataset-bound chart specifications only."""

    role = AgentRole.VISUALIZATION

    def __init__(self, analytics_tool: SafeAnalyticsTool | None = None) -> None:
        self.analytics_tool = analytics_tool or SafeAnalyticsTool()

    def run(self, state: TaskState) -> VisualizationArtifact:
        plan = state.plan
        discovery = state.discovery
        result = state.query_result
        evidence_id = state.query_evidence_id
        if plan is None or discovery is None or result is None or evidence_id is None:
            raise PlanValidationError("缺少可视化所需的查询结果。")

        if result.truncated:
            return VisualizationArtifact(
                warnings=["查询结果已截断，已跳过自动图表生成。"]
            )
        if not result.rows or len(discovery.dimensions) != 1:
            return VisualizationArtifact()
        if len(result.rows) < 2:
            return VisualizationArtifact()
        if len(result.rows) > 30:
            return VisualizationArtifact(
                warnings=["结果行数超过 30，已跳过自动图表生成；请缩小范围或查看数据表。"]
            )

        dimension = discovery.dimensions[0]
        charts: list[ChartSpec] = []
        warnings: list[str] = []
        attempt = state.budget.repair_attempts

        for index, metric in enumerate(discovery.metrics):
            column_index = 1 + index
            try:
                values = [
                    self.analytics_tool.numeric(row[column_index])
                    for row in result.rows
                ]
            except ValueError:
                warnings.append(f"指标「{metric.name}」不是数值列，未生成图表。")
                continue

            is_trend = plan.intent == "trend"
            kind = "line" if is_trend else "bar"
            title = (
                f"{metric.name}月度趋势"
                if is_trend
                else f"{metric.name}按{dimension.name}分布"
            )
            charts.append(
                ChartSpec(
                    chart_id=f"chart-{metric.key}-r{attempt}",
                    kind=kind,
                    title=title,
                    x_field=dimension.alias,
                    y_field=metric.alias,
                    dataset_evidence_id=evidence_id,
                    alt_text=(
                        f"{title}，共 {len(values)} 个数据点；"
                        f"最高值 {format_number(max(values))}，"
                        f"最低值 {format_number(min(values))}。"
                    ),
                )
            )
        return VisualizationArtifact(charts=charts, warnings=warnings)

