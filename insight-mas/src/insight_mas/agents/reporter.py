from __future__ import annotations

import json
from typing import Any

from insight_mas.agents.base import BaseAgent
from insight_mas.domain.errors import PlanValidationError
from insight_mas.domain.models import (
    AgentRole,
    Evidence,
    FinalReport,
    TaskState,
)
from insight_mas.tools.formatting import (
    escape_markdown_cell,
    format_number,
    format_percent,
)


class ReporterAgent(BaseAgent):
    """Renders a Markdown report strictly from verified state and evidence."""

    role = AgentRole.REPORTER

    @staticmethod
    def _cell_text(
        column: str,
        value: Any,
        metric_names: dict[str, str],
        dimension_names: dict[str, str],
    ) -> str:
        if column == "metric":
            return metric_names.get(str(value), str(value))
        if column == "share":
            return format_percent(value)
        if column in dimension_names:
            return str(value)
        if column in metric_names:
            return format_number(value)
        if column == "value":
            return format_number(value)
        return format_number(value)

    def run(self, state: TaskState) -> FinalReport:
        plan = state.plan
        discovery = state.discovery
        if plan is None or discovery is None or state.query_evidence_id is None:
            raise PlanValidationError("缺少撰写报告所需的已核验结果。")

        evidence_by_id = {item.evidence_id: item for item in state.evidence}
        query_evidence = evidence_by_id.get(state.query_evidence_id)
        if query_evidence is None:
            raise PlanValidationError("缺少查询结果证据，无法生成报告。")

        metric_names: dict[str, str] = {}
        dimension_names: dict[str, str] = {}
        for metric in discovery.metrics:
            metric_names[metric.key] = metric.name
            metric_names[metric.alias] = metric.name
        for dimension in discovery.dimensions:
            dimension_names[dimension.key] = dimension.name
            dimension_names[dimension.alias] = dimension.name

        lines: list[str] = []
        title = f"{plan.question} · 分析报告"
        lines.append(f"# {title}")
        lines.append("")
        lines.append(
            f"> 任务 `{state.task_id}` ｜ 已通过证据复核 ｜ 证据 {len(state.evidence)} 条"
        )
        lines.append("")
        lines.append("## 核心结论")
        lines.append("")
        if state.findings:
            for finding in state.findings:
                citations = " ".join(f"[{item}]" for item in finding.evidence_ids)
                lines.append(f"- {finding.statement} {citations}")
        else:
            lines.append("- 当前没有可报告的结构化结论。")
        lines.append("")

        table_evidence = (
            state.analytics.share_evidence
            if state.analytics is not None and state.analytics.share_evidence is not None
            else query_evidence
        )
        lines.append("## 数据明细")
        lines.append("")
        if table_evidence.rows:
            headers: list[str] = []
            for column in table_evidence.columns:
                if column == "metric":
                    headers.append("指标")
                elif column == "value":
                    headers.append("指标值")
                elif column == "share":
                    headers.append("占比")
                elif column in dimension_names:
                    headers.append(dimension_names[column])
                elif column in metric_names:
                    headers.append(metric_names[column])
                else:
                    headers.append(column)
            lines.append("| " + " | ".join(escape_markdown_cell(item) for item in headers) + " |")
            lines.append("| " + " | ".join("---" for _ in headers) + " |")
            display_rows = table_evidence.rows[:30]
            for row in display_rows:
                cells = [
                    escape_markdown_cell(
                        self._cell_text(column, value, metric_names, dimension_names)
                    )
                    for column, value in zip(table_evidence.columns, row)
                ]
                lines.append("| " + " | ".join(cells) + " |")
            if len(table_evidence.rows) > len(display_rows):
                lines.append("")
                lines.append(
                    f"> 表格仅展示前 {len(display_rows)} 行，共 {len(table_evidence.rows)} 行；完整数据见证据 `{table_evidence.evidence_id}`。"
                )
        else:
            lines.append("查询未返回符合条件的数据。")
        lines.append("")

        lines.append("## 可视化")
        lines.append("")
        if state.charts:
            lines.append("以下为前端可直接渲染的图表规格摘要（CLI 不直接输出图片）：")
            lines.append("")
            for chart in state.charts:
                lines.append(
                    f"- **{chart.title}**：`{chart.kind}` 图，横轴 `{chart.x_field}`，"
                    f"纵轴 `{chart.y_field}`，数据证据 `{chart.dataset_evidence_id}`。"
                    f"{chart.alt_text}"
                )
        else:
            lines.append("- 本次结果未生成图表（单值汇总、结果为空或数据不适合自动可视化）。")
        lines.append("")

        lines.append("## 口径与限制")
        lines.append("")
        for metric in discovery.metrics:
            lines.append(f"- 指标「{metric.name}」口径：`{metric.expression}`。")
        if discovery.filters:
            filter_parts = [
                f"`{item.field} {item.operator} {json.dumps(item.values, ensure_ascii=False)}`"
                for item in discovery.filters
            ]
            lines.append("- 筛选条件：" + "；".join(filter_parts) + "。")
        lines.append("- 分析结果描述当前数据快照中的事实与汇总关系，不构成因果结论。")
        if state.query_result is not None and state.query_result.truncated:
            lines.append("- 查询结果已截断，当前结论仅覆盖返回的部分数据。")
        for warning in state.warnings:
            lines.append(f"- 告警：{warning}")
        lines.append(
            "- 当前脚手架使用确定性规则规划器演示受控流程；生产环境可在相同契约下接入受控 LLM 适配器。"
        )
        lines.append("")

        if query_evidence.sql:
            lines.append("## 查询复现")
            lines.append("")
            lines.append("```sql")
            lines.append(query_evidence.sql)
            lines.append("```")
            lines.append("")
            lines.append(
                "参数：`" + json.dumps(query_evidence.params, ensure_ascii=False) + "`"
            )
            lines.append("")

        lines.append("## 证据索引")
        lines.append("")
        lines.append("| 证据 ID | 类型 | 生成者 | 行数 | SHA-256 摘要 |")
        lines.append("| --- | --- | --- | ---: | --- |")
        for evidence in state.evidence:
            digest = f"`{evidence.digest[:12]}…`" if evidence.digest else "—"
            lines.append(
                f"| `{evidence.evidence_id}` | `{evidence.kind.value}` | "
                f"`{evidence.generated_by.value}` | {evidence.row_count} | {digest} |"
            )
        lines.append("")

        markdown = "\n".join(lines).rstrip() + "\n"
        return FinalReport(
            task_id=state.task_id,
            title=title,
            markdown=markdown,
            evidence_ids=[item.evidence_id for item in state.evidence],
            chart_ids=[item.chart_id for item in state.charts],
        )
