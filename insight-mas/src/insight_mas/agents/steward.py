from __future__ import annotations

from insight_mas.agents.base import BaseAgent
from insight_mas.domain.errors import PlanValidationError
from insight_mas.domain.models import (
    AgentRole,
    DimensionDefinition,
    DiscoveryResult,
    EvidenceKind,
    MetricDefinition,
    ResolvedDimension,
    ResolvedFilter,
    ResolvedMetric,
    StewardArtifact,
    TaskState,
)
from insight_mas.tools.catalog import CatalogTool
from insight_mas.tools.evidence import build_evidence
from insight_mas.tools.sql_utils import quote_identifier


class DataStewardAgent(BaseAgent):
    """Resolves trusted metric definitions and enforces role-level data access."""

    role = AgentRole.DATA_STEWARD

    def __init__(self, catalog: CatalogTool) -> None:
        self.catalog = catalog

    def run(self, state: TaskState) -> StewardArtifact:
        plan = state.plan
        if plan is None or plan.requires_clarification:
            raise PlanValidationError("缺少可执行的分析计划。")
        try:
            dataset = self.catalog.get_dataset(plan.dataset_id)
        except KeyError as exc:
            raise PlanValidationError("分析计划引用了不可用的数据源。") from exc

        metric_defs = {metric.key: metric for metric in dataset.metrics}
        dimension_defs = {dimension.key: dimension for dimension in dataset.dimensions}

        resolved_metrics: list[ResolvedMetric] = []
        tables: set[str] = set()
        definition_evidence = []

        for request in plan.metrics:
            definition = metric_defs.get(request.key)
            if definition is None:
                raise PlanValidationError(f"当前数据源不支持指标「{request.key}」。")
            self.catalog.ensure_metric_allowed(dataset, definition, state.principal)
            if "share" in plan.operations and definition.aggregation not in {"sum", "count"}:
                raise PlanValidationError(
                    f"「{definition.name}」不是可加总指标，暂不支持自动计算占比。"
                )
            resolved_metrics.append(
                ResolvedMetric(
                    key=definition.key,
                    name=definition.name,
                    alias=request.alias,
                    expression=definition.expression,
                    aggregation=definition.aggregation,
                    description=definition.description,
                )
            )
            tables.add(definition.table)
            definition_evidence.append(
                build_evidence(
                    f"ev-def-{dataset.source_id}-{definition.key}",
                    EvidenceKind.METRIC_DEFINITION,
                    title=f"指标口径：{definition.name}",
                    source=f"catalog:{dataset.source_id}",
                    generated_by=self.role,
                    columns=["metric", "expression", "aggregation", "description"],
                    rows=[
                        [
                            definition.name,
                            definition.expression,
                            definition.aggregation,
                            definition.description,
                        ]
                    ],
                    details={"table": definition.table, "key": definition.key},
                )
            )

        resolved_dimensions: list[ResolvedDimension] = []
        for request in plan.dimensions:
            definition = dimension_defs.get(request.key)
            if definition is None:
                raise PlanValidationError(f"当前数据源不支持维度「{request.key}」。")
            self.catalog.ensure_dimension_allowed(dataset, definition, state.principal)
            resolved_dimensions.append(
                ResolvedDimension(
                    key=definition.key,
                    name=definition.name,
                    alias=request.alias,
                    expression=definition.expression,
                )
            )
            tables.add(definition.table)

        if len(tables) != 1:
            raise PlanValidationError("当前最小实现仅支持同一张表内的指标、维度和筛选。")
        table_name = next(iter(tables))
        table_definition = self.catalog.get_table(dataset, table_name)

        resolved_filters: list[ResolvedFilter] = []
        for request in plan.filters:
            dimension = dimension_defs.get(request.field)
            if dimension is not None and dimension.table == table_name:
                self.catalog.ensure_dimension_allowed(dataset, dimension, state.principal)
                expression = dimension.expression
            else:
                column = next(
                    (item for item in table_definition.columns if item.name == request.field),
                    None,
                )
                if column is None:
                    raise PlanValidationError(f"当前数据源不支持筛选字段「{request.field}」。")
                self.catalog.ensure_required_columns_allowed(
                    dataset,
                    table_name,
                    [column.name],
                    state.principal,
                    label=column.name,
                )
                expression = quote_identifier(column.name)

            if request.operator in {"in", "between"}:
                values = list(request.value)
            else:
                values = [request.value]
            resolved_filters.append(
                ResolvedFilter(
                    field=request.field,
                    expression=expression,
                    operator=request.operator,
                    values=values,
                )
            )

        discovery = DiscoveryResult(
            dataset_id=dataset.source_id,
            backend=dataset.backend,
            schema_name=dataset.schema_name,
            table=table_name,
            metrics=resolved_metrics,
            dimensions=resolved_dimensions,
            filters=resolved_filters,
        )
        return StewardArtifact(discovery=discovery, evidence=definition_evidence)

