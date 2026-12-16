from __future__ import annotations

import re
from datetime import datetime, timezone
from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


IDENTIFIER_PATTERN = re.compile(r"^[a-z_][a-z0-9_]*$")


def _validate_identifier(value: str) -> str:
    if not IDENTIFIER_PATTERN.fullmatch(value):
        raise ValueError("must be a lowercase SQL-safe identifier")
    return value


Identifier = Annotated[str, AfterValidator(_validate_identifier)]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentRole(StrEnum):
    PLANNER = "planner"
    DATA_STEWARD = "data_steward"
    QUERY = "query"
    ANALYTICS = "analytics"
    VISUALIZATION = "visualization"
    REVIEWER = "reviewer"
    REPORTER = "reporter"


class TaskStatus(StrEnum):
    RECEIVED = "received"
    PLANNING = "planning"
    NEEDS_CLARIFICATION = "needs_clarification"
    DISCOVERING = "discovering"
    QUERYING = "querying"
    ANALYZING = "analyzing"
    VISUALIZING = "visualizing"
    REVIEWING = "reviewing"
    REPAIRING = "repairing"
    REPORTING = "reporting"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class EvidenceKind(StrEnum):
    METRIC_DEFINITION = "metric_definition"
    QUERY_RESULT = "query_result"
    COMPUTATION = "computation"


class Principal(ContractModel):
    user_id: str = Field(min_length=1, max_length=128)
    roles: list[str] = Field(default_factory=lambda: ["analyst"], min_length=1)

    @model_validator(mode="after")
    def _normalise_roles(self) -> Principal:
        self.roles = sorted({role.strip().lower() for role in self.roles if role.strip()})
        if not self.roles:
            raise ValueError("at least one role is required")
        return self


class MetricRequest(ContractModel):
    key: Identifier
    alias: Identifier


class DimensionRequest(ContractModel):
    key: Identifier
    alias: Identifier


class FilterRequest(ContractModel):
    field: Identifier
    operator: Literal["eq", "in", "gte", "lte", "between"]
    value: Any

    @model_validator(mode="after")
    def _validate_value_shape(self) -> FilterRequest:
        if self.operator == "in":
            if not isinstance(self.value, list) or not self.value:
                raise ValueError("'in' filters require a non-empty list")
        elif self.operator == "between":
            if not isinstance(self.value, list) or len(self.value) != 2:
                raise ValueError("'between' filters require a two-item list")
        elif isinstance(self.value, (list, dict)):
            raise ValueError("scalar filters require a scalar value")
        return self


class OrderSpec(ContractModel):
    field: Identifier
    direction: Literal["asc", "desc"] = "desc"


class PlanStep(ContractModel):
    step_id: str
    owner: AgentRole
    action: str
    depends_on: list[str] = Field(default_factory=list)


class AnalysisPlan(ContractModel):
    plan_id: str = Field(default_factory=lambda: f"plan-{uuid4().hex[:12]}")
    question: str
    dataset_id: str = ""
    intent: Literal["aggregate", "breakdown", "trend", "comparison"] = "aggregate"
    metrics: list[MetricRequest] = Field(default_factory=list)
    dimensions: list[DimensionRequest] = Field(default_factory=list)
    filters: list[FilterRequest] = Field(default_factory=list)
    order_by: list[OrderSpec] = Field(default_factory=list)
    limit: int | None = Field(default=None, ge=1, le=500)
    operations: list[Literal["share", "rank"]] = Field(default_factory=list)
    requires_clarification: bool = False
    clarification_question: str | None = None
    steps: list[PlanStep] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_plan(self) -> AnalysisPlan:
        if self.requires_clarification:
            if not self.clarification_question:
                raise ValueError("clarification plans require a question")
            return self
        if not self.metrics:
            raise ValueError("executable plans require at least one metric")
        _validate_identifier(self.dataset_id)
        if len({metric.key for metric in self.metrics}) != len(self.metrics):
            raise ValueError("metric keys must be unique")
        if len({dimension.key for dimension in self.dimensions}) != len(self.dimensions):
            raise ValueError("dimension keys must be unique")
        return self


class ColumnDefinition(ContractModel):
    name: Identifier
    data_type: str
    description: str = ""
    sensitivity: Literal["public", "internal", "confidential"] = "internal"
    allowed_roles: list[str] = Field(default_factory=list)


class TableDefinition(ContractModel):
    name: Identifier
    description: str = ""
    columns: list[ColumnDefinition] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_columns(self) -> TableDefinition:
        if len({column.name for column in self.columns}) != len(self.columns):
            raise ValueError(f"duplicate columns in table {self.name}")
        return self


class MetricDefinition(ContractModel):
    key: Identifier
    name: str
    aliases: list[str] = Field(default_factory=list)
    table: Identifier
    expression: str
    aggregation: Literal["sum", "count", "avg", "min", "max"]
    required_columns: list[Identifier] = Field(min_length=1)
    allowed_roles: list[str] = Field(default_factory=list)
    description: str = ""


class DimensionDefinition(ContractModel):
    key: Identifier
    name: str
    aliases: list[str] = Field(default_factory=list)
    table: Identifier
    expression: str
    required_columns: list[Identifier] = Field(min_length=1)
    allowed_roles: list[str] = Field(default_factory=list)


class DatasetDefinition(ContractModel):
    source_id: Identifier
    name: str
    backend: Literal["postgres"]
    schema_name: Identifier = "public"
    tables: list[TableDefinition] = Field(min_length=1)
    metrics: list[MetricDefinition] = Field(min_length=1)
    dimensions: list[DimensionDefinition] = Field(default_factory=list)


class CatalogSpec(ContractModel):
    datasets: list[DatasetDefinition] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_source_ids(self) -> CatalogSpec:
        source_ids = [dataset.source_id for dataset in self.datasets]
        if len(set(source_ids)) != len(source_ids):
            raise ValueError("dataset source_id values must be unique")
        for dataset in self.datasets:
            table_names = {table.name for table in dataset.tables}
            metric_keys = [metric.key for metric in dataset.metrics]
            dimension_keys = [dimension.key for dimension in dataset.dimensions]
            if len(set(metric_keys)) != len(metric_keys):
                raise ValueError(f"duplicate metric keys in dataset {dataset.source_id}")
            if len(set(dimension_keys)) != len(dimension_keys):
                raise ValueError(f"duplicate dimension keys in dataset {dataset.source_id}")
            for item in [*dataset.metrics, *dataset.dimensions]:
                if item.table not in table_names:
                    raise ValueError(f"unknown table {item.table!r} in dataset {dataset.source_id}")
            if set(metric_keys) & set(dimension_keys):
                raise ValueError(f"metric and dimension keys overlap in dataset {dataset.source_id}")
        return self


class ResolvedMetric(ContractModel):
    key: Identifier
    name: str
    alias: Identifier
    expression: str
    aggregation: Literal["sum", "count", "avg", "min", "max"]
    description: str = ""


class ResolvedDimension(ContractModel):
    key: Identifier
    name: str
    alias: Identifier
    expression: str


class ResolvedFilter(ContractModel):
    field: Identifier
    expression: str
    operator: Literal["eq", "in", "gte", "lte", "between"]
    values: list[Any]


class DiscoveryResult(ContractModel):
    dataset_id: Identifier
    backend: Literal["postgres"]
    schema_name: Identifier
    table: Identifier
    metrics: list[ResolvedMetric] = Field(min_length=1)
    dimensions: list[ResolvedDimension] = Field(default_factory=list)
    filters: list[ResolvedFilter] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class Evidence(ContractModel):
    evidence_id: str
    kind: EvidenceKind
    title: str
    source: str
    generated_by: AgentRole
    sql: str | None = None
    params: list[Any] = Field(default_factory=list)
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    row_count: int = 0
    digest: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utcnow)


class QueryResult(ContractModel):
    sql: str
    params: list[Any] = Field(default_factory=list)
    columns: list[str]
    rows: list[list[Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    duration_ms: float = 0.0


class StewardArtifact(ContractModel):
    discovery: DiscoveryResult
    evidence: list[Evidence] = Field(default_factory=list)


class QueryArtifact(ContractModel):
    result: QueryResult
    evidence: Evidence


class Finding(ContractModel):
    finding_id: str
    statement: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)
    cited_values: list[float] = Field(default_factory=list)


class AnalyticsResult(ContractModel):
    findings: list[Finding] = Field(default_factory=list)
    summary_evidence: Evidence | None = None
    share_evidence: Evidence | None = None
    warnings: list[str] = Field(default_factory=list)


class ChartSpec(ContractModel):
    chart_id: str
    kind: Literal["bar", "line"]
    title: str
    x_field: Identifier
    y_field: Identifier
    dataset_evidence_id: str
    alt_text: str


class VisualizationArtifact(ContractModel):
    charts: list[ChartSpec] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ReviewIssue(ContractModel):
    code: str
    message: str
    severity: Literal["error", "warning"] = "error"
    evidence_id: str | None = None


class ReviewResult(ContractModel):
    passed: bool
    issues: list[ReviewIssue] = Field(default_factory=list)
    checked_claims: int = 0
    retry_from: TaskStatus | None = None
    reviewed_at: datetime = Field(default_factory=utcnow)


class FinalReport(ContractModel):
    report_id: str = Field(default_factory=lambda: f"report-{uuid4().hex[:12]}")
    task_id: str
    title: str
    markdown: str
    evidence_ids: list[str] = Field(default_factory=list)
    chart_ids: list[str] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=utcnow)


class ClarificationPrompt(ContractModel):
    question: str
    missing_fields: list[str] = Field(default_factory=list)


class TaskError(ContractModel):
    code: str
    message: str
    retryable: bool = False


class BudgetUsage(ContractModel):
    steps_used: int = 0
    repair_attempts: int = 0
    sql_queries: int = 0
    rows_returned: int = 0
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0


class AuditEvent(ContractModel):
    event_id: str
    timestamp: datetime = Field(default_factory=utcnow)
    actor: str
    action: str
    outcome: str
    summary: str
    duration_ms: float | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class TaskState(ContractModel):
    schema_version: Literal["1.0"] = "1.0"
    task_id: str = Field(default_factory=lambda: f"task-{uuid4().hex[:12]}")
    session_id: str = Field(default_factory=lambda: f"session-{uuid4().hex[:12]}")
    question: str = Field(min_length=1)
    principal: Principal
    status: TaskStatus = TaskStatus.RECEIVED
    plan: AnalysisPlan | None = None
    discovery: DiscoveryResult | None = None
    query_result: QueryResult | None = None
    query_evidence_id: str | None = None
    analytics: AnalyticsResult | None = None
    charts: list[ChartSpec] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    review: ReviewResult | None = None
    report: FinalReport | None = None
    clarification: ClarificationPrompt | None = None
    warnings: list[str] = Field(default_factory=list)
    error: TaskError | None = None
    budget: BudgetUsage = Field(default_factory=BudgetUsage)
    repair_notes: list[ReviewIssue] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    audit: list[AuditEvent] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

