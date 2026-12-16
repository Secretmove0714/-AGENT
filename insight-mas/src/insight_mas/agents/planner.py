from __future__ import annotations

import re

from insight_mas.agents.base import BaseAgent
from insight_mas.domain.models import (
    AgentRole,
    AnalysisPlan,
    DatasetDefinition,
    DimensionRequest,
    FilterRequest,
    MetricDefinition,
    MetricRequest,
    OrderSpec,
    PlanStep,
    TaskState,
)
from insight_mas.tools.catalog import CatalogTool


class HeuristicPlannerAgent(BaseAgent):
    """Deterministic planner for the demo. Replaceable by an LLM planner adapter."""

    role = AgentRole.PLANNER

    def __init__(self, catalog: CatalogTool) -> None:
        self.catalog = catalog

    @staticmethod
    def _clarification(question: str, message: str) -> AnalysisPlan:
        return AnalysisPlan(
            question=question,
            requires_clarification=True,
            clarification_question=message,
        )

    @staticmethod
    def _steps() -> list[PlanStep]:
        specs = [
            ("plan", AgentRole.PLANNER, "解析问题并形成分析计划"),
            ("discover", AgentRole.DATA_STEWARD, "解析指标口径并检查数据权限"),
            ("query", AgentRole.QUERY, "编译并执行只读查询"),
            ("analyze", AgentRole.ANALYTICS, "基于查询结果计算并提取结论"),
            ("visualize", AgentRole.VISUALIZATION, "生成受约束的图表规格"),
            ("review", AgentRole.REVIEWER, "校验结论、数值与图表的证据链"),
            ("report", AgentRole.REPORTER, "撰写可追溯的分析报告"),
        ]
        steps: list[PlanStep] = []
        previous: str | None = None
        for step_id, owner, action in specs:
            steps.append(
                PlanStep(
                    step_id=step_id,
                    owner=owner,
                    action=action,
                    depends_on=[previous] if previous else [],
                )
            )
            previous = step_id
        return steps

    def _match_metrics(
        self, question: str
    ) -> list[tuple[DatasetDefinition, MetricDefinition]]:
        matches: list[tuple[DatasetDefinition, MetricDefinition]] = []
        seen: set[tuple[str, str]] = set()
        for dataset in self.catalog.spec.datasets:
            for metric in dataset.metrics:
                aliases = sorted(
                    {alias for alias in [metric.name, *metric.aliases] if alias},
                    key=len,
                    reverse=True,
                )
                if any(alias in question for alias in aliases):
                    token = (dataset.source_id, metric.key)
                    if token not in seen:
                        matches.append((dataset, metric))
                        seen.add(token)
        return matches

    @staticmethod
    def _dimension_requested(question: str, aliases: list[str]) -> bool:
        for alias in sorted({alias for alias in aliases if alias}, key=len, reverse=True):
            pattern = r"(?:按|各|分|每)(?:个)?\s*" + re.escape(alias)
            if re.search(pattern, question):
                return True
        return False

    def run(self, state: TaskState) -> AnalysisPlan:
        question = state.question.strip()
        metric_matches = self._match_metrics(question)
        if not metric_matches:
            return self._clarification(
                question,
                "请明确要分析的指标和范围，例如“按地区统计销售额，并给出占比”或“2025 年各月销售额趋势”。",
            )

        dataset_ids = {dataset.source_id for dataset, _ in metric_matches}
        if len(dataset_ids) > 1:
            metric_names = "、".join(metric.name for _, metric in metric_matches)
            return self._clarification(
                question,
                f"问题涉及多个数据源（{metric_names}），请先指定本次要分析的数据源或拆分问题。",
            )

        dataset = metric_matches[0][0]
        metrics: list[MetricRequest] = []
        for _, metric in metric_matches:
            metrics.append(MetricRequest(key=metric.key, alias=metric.key))

        dimensions: list[DimensionRequest] = []
        for dimension in dataset.dimensions:
            if self._dimension_requested(
                question, [dimension.name, *dimension.aliases]
            ):
                dimensions.append(
                    DimensionRequest(key=dimension.key, alias=dimension.key)
                )

        if "趋势" in question and not any(dim.key == "month" for dim in dimensions):
            if any(dim.key == "month" for dim in dataset.dimensions):
                dimensions.append(DimensionRequest(key="month", alias="month"))

        share_requested = any(
            token in question for token in ("占比", "比例", "份额", "贡献度")
        )
        if share_requested and not dimensions:
            return self._clarification(
                question,
                "计算占比需要明确分组维度，例如“按地区”或“按品类”。",
            )

        filters: list[FilterRequest] = []
        years = sorted({int(year) for year in re.findall(r"(?<!\d)(20\d{2})\s*年", question)})
        if years:
            filters.append(
                FilterRequest(
                    field="order_date",
                    operator="between",
                    value=[f"{years[0]}-01-01", f"{years[-1]}-12-31"],
                )
            )

        is_trend = len(dimensions) == 1 and dimensions[0].key == "month"
        if is_trend:
            intent = "trend"
        elif dimensions:
            intent = "breakdown"
        else:
            intent = "aggregate"

        limit: int | None = None
        limit_match = re.search(r"(?:前|top\s*)(\d+)", question, re.IGNORECASE)
        if limit_match and dimensions and not is_trend:
            limit = min(max(int(limit_match.group(1)), 1), 100)

        order_by: list[OrderSpec] = []
        if is_trend:
            order_by.append(OrderSpec(field=dimensions[0].alias, direction="asc"))
        elif dimensions:
            order_by.append(OrderSpec(field=metrics[0].alias, direction="desc"))

        operations: list[str] = ["share"] if share_requested else []

        return AnalysisPlan(
            question=question,
            dataset_id=dataset.source_id,
            intent=intent,
            metrics=metrics,
            dimensions=dimensions,
            filters=filters,
            order_by=order_by,
            limit=limit,
            operations=operations,
            steps=self._steps(),
        )

