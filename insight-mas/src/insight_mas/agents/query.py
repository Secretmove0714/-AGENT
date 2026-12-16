from __future__ import annotations

from insight_mas.agents.base import BaseAgent
from insight_mas.domain.errors import PlanValidationError
from insight_mas.domain.models import (
    AgentRole,
    EvidenceKind,
    QueryArtifact,
    TaskState,
)
from insight_mas.tools.catalog import CatalogTool
from insight_mas.tools.evidence import build_evidence
from insight_mas.tools.postgres import ReadOnlyPostgresTool
from insight_mas.tools.sql_compiler import SqlCompiler


class QueryAgent(BaseAgent):
    """Compiles a logical plan to SQL and executes it through the guarded tool."""

    role = AgentRole.QUERY

    def __init__(
        self,
        catalog: CatalogTool,
        executor: ReadOnlyPostgresTool,
        compiler: SqlCompiler,
        *,
        max_rows: int = 100,
    ) -> None:
        self.catalog = catalog
        self.executor = executor
        self.compiler = compiler
        self.max_rows = max_rows

    def run(self, state: TaskState) -> QueryArtifact:
        plan = state.plan
        discovery = state.discovery
        if plan is None or discovery is None:
            raise PlanValidationError("缺少查询所需的计划或数据发现结果。")
        if plan.limit is not None and plan.limit > self.max_rows:
            raise PlanValidationError(f"查询行数上限不得超过 {self.max_rows} 行。")
        if getattr(self.executor, "backend", None) != discovery.backend:
            raise PlanValidationError("数据源后端与治理结果不一致，已拒绝执行查询。")

        sql, params = self.compiler.compile(plan, discovery)
        dataset = self.catalog.get_dataset(discovery.dataset_id)
        allowed_tables = self.catalog.allowed_tables(dataset, state.principal)
        result = self.executor.execute(
            sql,
            params,
            allowed_tables=allowed_tables,
            max_rows=self.max_rows,
        )

        attempt = state.budget.repair_attempts
        evidence = build_evidence(
            f"ev-query-r{attempt}",
            EvidenceKind.QUERY_RESULT,
            title="只读查询结果",
            source=(
                f"postgresql:{dataset.source_id}."
                f"{discovery.schema_name}.{discovery.table}"
            ),
            generated_by=self.role,
            sql=result.sql,
            params=result.params,
            columns=result.columns,
            rows=result.rows,
            details={
                "duration_ms": result.duration_ms,
                "truncated": result.truncated,
                "repair_attempt": attempt,
            },
        )
        return QueryArtifact(result=result, evidence=evidence)

