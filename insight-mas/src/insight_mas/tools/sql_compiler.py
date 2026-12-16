from __future__ import annotations

from typing import Any

from insight_mas.domain.errors import PlanValidationError
from insight_mas.domain.models import AnalysisPlan, DiscoveryResult
from insight_mas.tools.sql_utils import quote_identifier


class SqlCompiler:
    """Compiles a validated logical plan into parameterized PostgreSQL SQL."""

    def compile(
        self, plan: AnalysisPlan, discovery: DiscoveryResult
    ) -> tuple[str, list[Any]]:
        select_parts: list[str] = []
        selected_aliases: set[str] = set()
        for dimension in discovery.dimensions:
            select_parts.append(
                f"{dimension.expression} AS {quote_identifier(dimension.alias)}"
            )
            selected_aliases.add(dimension.alias)
        for metric in discovery.metrics:
            select_parts.append(f"{metric.expression} AS {quote_identifier(metric.alias)}")
            selected_aliases.add(metric.alias)

        if not select_parts:
            raise PlanValidationError("分析计划缺少可查询的指标或维度。")

        sql_parts = [
            f"SELECT {', '.join(select_parts)}",
            (
                f"FROM {quote_identifier(discovery.schema_name)}."
                f"{quote_identifier(discovery.table)}"
            ),
        ]
        params: list[Any] = []

        if discovery.filters:
            clauses: list[str] = []
            for item in discovery.filters:
                if item.operator == "eq":
                    clauses.append(f"{item.expression} = %s")
                    params.append(item.values[0])
                elif item.operator == "gte":
                    clauses.append(f"{item.expression} >= %s")
                    params.append(item.values[0])
                elif item.operator == "lte":
                    clauses.append(f"{item.expression} <= %s")
                    params.append(item.values[0])
                elif item.operator == "between":
                    clauses.append(f"{item.expression} BETWEEN %s AND %s")
                    params.extend(item.values)
                elif item.operator == "in":
                    placeholders = ", ".join("%s" for _ in item.values)
                    clauses.append(f"{item.expression} IN ({placeholders})")
                    params.extend(item.values)
                else:  # pragma: no cover - Literal types protect this branch
                    raise PlanValidationError("不支持的筛选条件。")
            sql_parts.append("WHERE " + " AND ".join(clauses))

        if discovery.dimensions:
            group_expressions = ", ".join(
                dimension.expression for dimension in discovery.dimensions
            )
            sql_parts.append(f"GROUP BY {group_expressions}")

        if plan.order_by:
            order_parts: list[str] = []
            for order in plan.order_by:
                if order.field not in selected_aliases:
                    raise PlanValidationError(f"排序字段「{order.field}」不在查询结果中。")
                direction = "ASC" if order.direction == "asc" else "DESC"
                order_parts.append(f"{quote_identifier(order.field)} {direction}")
            sql_parts.append("ORDER BY " + ", ".join(order_parts))

        if plan.limit is not None:
            sql_parts.append("LIMIT %s")
            params.append(plan.limit)

        return "\n".join(sql_parts), params

