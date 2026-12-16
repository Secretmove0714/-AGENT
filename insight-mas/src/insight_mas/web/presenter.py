from __future__ import annotations

import json
from typing import Any

from insight_mas.domain.models import (
    Evidence,
    EvidenceKind,
    TaskState,
    TaskStatus,
)
from insight_mas.tools.formatting import format_number, format_percent
from insight_mas.web.schemas import (
    AnalysisResponse,
    BudgetView,
    ChartPointView,
    ChartView,
    ClarificationView,
    ErrorView,
    EvidenceView,
    FilterView,
    FindingView,
    MetricView,
    QueryView,
    TableColumnView,
    TableView,
    TraceStepView,
)


ROLE_LABELS: dict[str, str] = {
    "analyst": "分析师",
    "finance": "财务",
    "viewer": "访客",
}

AGENT_LABELS: dict[str, str] = {
    "planner": "规划智能体",
    "data_steward": "数据治理智能体",
    "query": "查询智能体",
    "analytics": "统计智能体",
    "visualization": "可视化智能体",
    "reviewer": "复核智能体",
    "reporter": "报告智能体",
    "orchestrator": "编排器",
}

AGENT_ACTIVITIES: dict[str, str] = {
    "planner": "解析问题并生成结构化分析计划",
    "data_steward": "解析指标口径并校验角色与字段权限",
    "query": "编译参数化 SQL 并通过只读执行器查询",
    "analytics": "基于完整结果计算汇总指标与占比",
    "visualization": "生成绑定查询证据的图表规格",
    "reviewer": "独立核验证据引用、数值与图表字段",
    "reporter": "将已核验结果渲染为可追溯报告",
    "orchestrator": "推进任务状态与预算控制",
}

EVIDENCE_KIND_LABELS: dict[str, str] = {
    EvidenceKind.METRIC_DEFINITION.value: "口径定义",
    EvidenceKind.QUERY_RESULT.value: "查询结果",
    EvidenceKind.COMPUTATION.value: "计算过程",
}

AGGREGATION_LABELS: dict[str, str] = {
    "sum": "求和 SUM",
    "count": "计数 COUNT",
    "avg": "平均 AVG",
    "min": "最小值 MIN",
    "max": "最大值 MAX",
}

OPERATOR_LABELS: dict[str, str] = {
    "eq": "等于",
    "in": "属于",
    "gte": "大于等于",
    "lte": "小于等于",
    "between": "介于",
}

METRIC_STAT_LABELS: dict[str, str] = {
    "total": "合计",
    "minimum": "最小值",
    "maximum": "最大值",
    "average": "平均值",
}

DEFINITION_COLUMN_LABELS: dict[str, str] = {
    "metric": "指标",
    "expression": "计算表达式",
    "aggregation": "聚合方式",
    "description": "口径说明",
    "statistic": "统计项",
    "value": "数值",
}

TRACE_OUTCOME_LABELS: dict[str, str] = {
    "succeeded": "完成",
    "failed": "已拦截",
    "unexpected_error": "异常",
    "scheduled": "已安排",
}

FILTER_FIELD_LABELS: dict[str, str] = {
    "order_date": "下单日期",
    "region": "地区",
    "category": "品类",
    "channel": "渠道",
}


def _name_maps(state: TaskState) -> tuple[dict[str, str], dict[str, str]]:
    metric_names: dict[str, str] = {}
    dimension_names: dict[str, str] = {}
    if state.discovery is None:
        return metric_names, dimension_names
    for metric in state.discovery.metrics:
        metric_names[metric.key] = metric.name
        metric_names[metric.alias] = metric.name
    for dimension in state.discovery.dimensions:
        dimension_names[dimension.key] = dimension.name
        dimension_names[dimension.alias] = dimension.name
    return metric_names, dimension_names


def _column_meta(
    column: str,
    metric_names: dict[str, str],
    dimension_names: dict[str, str],
) -> tuple[str, str]:
    if column == "metric":
        return "指标", "metric"
    if column == "share":
        return "占比", "percent"
    if column == "value":
        return "指标值", "number"
    if column in dimension_names:
        return dimension_names[column], "text"
    if column in metric_names:
        return metric_names[column], "number"
    if column in DEFINITION_COLUMN_LABELS:
        label = DEFINITION_COLUMN_LABELS[column]
        kind = "number" if column in {"value"} else "text"
        return label, kind
    return column, "text"


def _format_cell(
    column: str,
    value: Any,
    metric_names: dict[str, str],
    dimension_names: dict[str, str],
) -> str:
    if value is None:
        return "—"
    if column == "metric":
        return metric_names.get(str(value), str(value))
    if column == "share":
        return format_percent(value)
    if column == "statistic":
        return METRIC_STAT_LABELS.get(str(value), str(value))
    if column == "aggregation":
        return AGGREGATION_LABELS.get(str(value), str(value))
    if column in dimension_names:
        return str(value)
    if column in metric_names or column == "value":
        return format_number(value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return format_number(value)
    return str(value)


def _build_table(
    state: TaskState,
    metric_names: dict[str, str],
    dimension_names: dict[str, str],
) -> TableView | None:
    evidence_by_id = {item.evidence_id: item for item in state.evidence}
    table_evidence: Evidence | None = None
    if state.analytics is not None and state.analytics.share_evidence is not None:
        table_evidence = state.analytics.share_evidence
    elif state.query_evidence_id is not None:
        table_evidence = evidence_by_id.get(state.query_evidence_id)
    if table_evidence is None:
        return None

    columns: list[TableColumnView] = []
    for column in table_evidence.columns:
        label, kind = _column_meta(column, metric_names, dimension_names)
        columns.append(TableColumnView(key=column, label=label, kind=kind))  # type: ignore[arg-type]

    max_preview_rows = 50
    preview_rows = table_evidence.rows[:max_preview_rows]
    rows = [
        [
            _format_cell(column, value, metric_names, dimension_names)
            for column, value in zip(table_evidence.columns, row, strict=False)
        ]
        for row in preview_rows
    ]
    return TableView(
        evidence_id=table_evidence.evidence_id,
        columns=columns,
        rows=rows,
        row_count=table_evidence.row_count,
        preview_count=len(rows),
        is_preview=len(table_evidence.rows) > max_preview_rows,
        truncated=bool(state.query_result and state.query_result.truncated),
    )


def _build_charts(
    state: TaskState,
    metric_names: dict[str, str],
    dimension_names: dict[str, str],
) -> list[ChartView]:
    evidence_by_id = {item.evidence_id: item for item in state.evidence}
    charts: list[ChartView] = []
    for chart in state.charts:
        evidence = evidence_by_id.get(chart.dataset_evidence_id)
        if evidence is None:
            continue
        if chart.x_field not in evidence.columns or chart.y_field not in evidence.columns:
            continue
        x_index = evidence.columns.index(chart.x_field)
        y_index = evidence.columns.index(chart.y_field)
        points: list[ChartPointView] = []
        for row in evidence.rows[:60]:
            try:
                numeric_value = float(row[y_index])
            except (TypeError, ValueError):
                continue
            points.append(
                ChartPointView(
                    label=str(row[x_index]),
                    value=numeric_value,
                    display_value=format_number(numeric_value),
                )
            )
        if not points:
            continue
        x_label = dimension_names.get(chart.x_field, chart.x_field)
        y_label = metric_names.get(chart.y_field, chart.y_field)
        charts.append(
            ChartView(
                chart_id=chart.chart_id,
                kind=chart.kind,
                title=chart.title,
                subtitle=f"{x_label}维度 · {y_label}",
                alt_text=chart.alt_text,
                x_field=chart.x_field,
                y_field=chart.y_field,
                x_label=x_label,
                y_label=y_label,
                points=points,
                evidence_id=chart.dataset_evidence_id,
            )
        )
    return charts


def _build_metrics(state: TaskState) -> list[MetricView]:
    if state.discovery is None or state.plan is None:
        return []
    requested = {item.key for item in state.plan.metrics}
    metrics: list[MetricView] = []
    for metric in state.discovery.metrics:
        if metric.key not in requested:
            continue
        metrics.append(
            MetricView(
                key=metric.key,
                name=metric.name,
                expression=metric.expression,
                description=metric.description,
                aggregation_label=AGGREGATION_LABELS.get(
                    metric.aggregation, metric.aggregation
                ),
            )
        )
    return metrics


def _build_filters(
    state: TaskState, dimension_names: dict[str, str]
) -> list[FilterView]:
    if state.discovery is None:
        return []
    filters: list[FilterView] = []
    for item in state.discovery.filters:
        values_text = "、".join(str(value) for value in item.values)
        filters.append(
            FilterView(
                field=item.field,
                label=dimension_names.get(
                    item.field,
                    FILTER_FIELD_LABELS.get(item.field, item.field),
                ),
                operator=item.operator,
                operator_label=OPERATOR_LABELS.get(item.operator, item.operator),
                values_text=values_text,
            )
        )
    return filters


def _build_query(state: TaskState) -> QueryView | None:
    evidence_by_id = {item.evidence_id: item for item in state.evidence}
    evidence = evidence_by_id.get(state.query_evidence_id or "")
    if evidence is None or not evidence.sql or state.query_result is None:
        return None
    return QueryView(
        evidence_id=evidence.evidence_id,
        sql=evidence.sql,
        params_text=json.dumps(evidence.params, ensure_ascii=False),
        row_count=state.query_result.row_count,
        duration_ms=state.query_result.duration_ms,
        truncated=state.query_result.truncated,
    )


def _build_evidence(
    state: TaskState,
    metric_names: dict[str, str],
    dimension_names: dict[str, str],
) -> list[EvidenceView]:
    evidence_views: list[EvidenceView] = []
    preview_limit = 12
    for evidence in state.evidence:
        labels = [
            _column_meta(column, metric_names, dimension_names)[0]
            for column in evidence.columns
        ]
        preview_rows = evidence.rows[:preview_limit]
        rows = [
            [
                _format_cell(column, value, metric_names, dimension_names)
                for column, value in zip(evidence.columns, row, strict=False)
            ]
            for row in preview_rows
        ]
        preview_truncated = len(evidence.rows) > len(preview_rows)
        note = (
            f"仅展示前 {len(preview_rows)} 行，完整证据共 {evidence.row_count} 行。"
            if preview_truncated
            else ""
        )
        evidence_views.append(
            EvidenceView(
                evidence_id=evidence.evidence_id,
                kind=evidence.kind.value,
                kind_label=EVIDENCE_KIND_LABELS.get(
                    evidence.kind.value, evidence.kind.value
                ),
                title=evidence.title,
                source=evidence.source,
                generated_by=evidence.generated_by.value,
                generated_by_label=AGENT_LABELS.get(
                    evidence.generated_by.value, evidence.generated_by.value
                ),
                row_count=evidence.row_count,
                preview_count=len(rows),
                preview_truncated=preview_truncated,
                digest_short=(evidence.digest or "")[:12],
                columns=labels,
                rows=rows,
                note=note,
            )
        )
    return evidence_views


def _build_trace(state: TaskState) -> list[TraceStepView]:
    steps: list[TraceStepView] = []
    for event in state.audit:
        if event.action not in {"agent_run", "agent_retry"}:
            continue
        if event.action == "agent_retry":
            steps.append(
                TraceStepView(
                    actor="orchestrator",
                    actor_label=AGENT_LABELS["orchestrator"],
                    action=event.action,
                    outcome=event.outcome,
                    outcome_label=TRACE_OUTCOME_LABELS.get(
                        event.outcome, event.outcome
                    ),
                    summary="检测到瞬时故障，按预算自动重试一次",
                    duration_ms=event.duration_ms,
                    timestamp=event.timestamp,
                )
            )
            continue
        actor_label = AGENT_LABELS.get(event.actor, event.actor)
        if event.outcome == "succeeded":
            summary = AGENT_ACTIVITIES.get(event.actor, "完成当前阶段")
        else:
            summary = event.summary
        steps.append(
            TraceStepView(
                actor=event.actor,
                actor_label=actor_label,
                action=event.action,
                outcome=event.outcome,
                outcome_label=TRACE_OUTCOME_LABELS.get(event.outcome, event.outcome),
                summary=summary,
                duration_ms=event.duration_ms,
                timestamp=event.timestamp,
            )
        )
    return steps


def build_analysis_response(state: TaskState) -> AnalysisResponse:
    role = state.principal.roles[0]
    role_label = ROLE_LABELS.get(role, role)
    elapsed_ms = round(
        max((state.updated_at - state.created_at).total_seconds() * 1000.0, 0.0),
        1,
    )
    completed = state.status == TaskStatus.COMPLETED
    metric_names, dimension_names = _name_maps(state)

    clarification = None
    if state.clarification is not None:
        clarification = ClarificationView(
            question=state.clarification.question,
            missing_fields=list(state.clarification.missing_fields),
        )

    error = None
    if state.error is not None:
        error = ErrorView(
            code=state.error.code,
            message=state.error.message,
            retryable=state.error.retryable,
        )

    findings: list[FindingView] = []
    table: TableView | None = None
    charts: list[ChartView] = []
    metrics: list[MetricView] = []
    filters: list[FilterView] = []
    query: QueryView | None = None
    evidence: list[EvidenceView] = []
    warnings: list[str] = []
    report_markdown: str | None = None

    if completed:
        findings = [
            FindingView(
                finding_id=item.finding_id,
                statement=item.statement,
                evidence_ids=list(item.evidence_ids),
                cited_values=list(item.cited_values),
            )
            for item in state.findings
        ]
        table = _build_table(state, metric_names, dimension_names)
        charts = _build_charts(state, metric_names, dimension_names)
        metrics = _build_metrics(state)
        filters = _build_filters(state, dimension_names)
        query = _build_query(state)
        evidence = _build_evidence(state, metric_names, dimension_names)
        warnings = list(state.warnings)
        report_markdown = state.report.markdown if state.report is not None else None

    return AnalysisResponse(
        task_id=state.task_id,
        session_id=state.session_id,
        question=state.question,
        role=role,  # type: ignore[arg-type]
        role_label=role_label,
        status=state.status.value,
        elapsed_ms=elapsed_ms,
        clarification=clarification,
        error=error,
        findings=findings,
        table=table,
        charts=charts,
        metrics=metrics,
        filters=filters,
        query=query,
        evidence=evidence,
        warnings=warnings,
        trace=_build_trace(state),
        budget=BudgetView(
            steps_used=state.budget.steps_used,
            repair_attempts=state.budget.repair_attempts,
            sql_queries=state.budget.sql_queries,
            rows_returned=state.budget.rows_returned,
        ),
        report_markdown=report_markdown,
    )

