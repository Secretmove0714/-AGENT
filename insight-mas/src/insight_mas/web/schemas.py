from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class WebModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


DemoRole = Literal["analyst", "finance", "viewer"]


class AnalyzeRequest(WebModel):
    question: str = Field(min_length=1, max_length=400)
    role: DemoRole = "analyst"
    user_id: str = Field(default="web-demo-user", min_length=1, max_length=64)
    session_id: str | None = Field(default=None, max_length=80)

    @field_validator("question")
    @classmethod
    def _clean_question(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("问题不能为空")
        return cleaned

    @field_validator("user_id")
    @classmethod
    def _clean_user_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("用户标识不能为空")
        return cleaned

    @field_validator("session_id")
    @classmethod
    def _clean_session_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class RoleOption(WebModel):
    id: DemoRole
    label: str
    badge: str
    description: str


class PromptSuggestion(WebModel):
    id: str
    label: str
    question: str
    roles: list[DemoRole]
    category: str


class AgentInfo(WebModel):
    id: str
    label: str
    description: str


class DatasetInfo(WebModel):
    name: str
    engine: str
    rows: int
    tables: int
    metrics: int
    dimensions: int
    readonly: bool = True


class MetaResponse(WebModel):
    app_name: str
    tagline: str
    mode_notice: str
    roles: list[RoleOption]
    prompts: list[PromptSuggestion]
    agents: list[AgentInfo]
    dataset: DatasetInfo


class HealthResponse(WebModel):
    status: Literal["ok", "degraded"]
    version: str
    dataset_rows: int
    readonly: bool = True
    database_backend: str = "postgresql"
    graph_engine: str = "langgraph"
    checkpoint_backend: str = "postgres"


class ClarificationView(WebModel):
    question: str
    missing_fields: list[str] = Field(default_factory=list)


class ErrorView(WebModel):
    code: str
    message: str
    retryable: bool = False


class FindingView(WebModel):
    finding_id: str
    statement: str
    evidence_ids: list[str]
    cited_values: list[float] = Field(default_factory=list)


class TableColumnView(WebModel):
    key: str
    label: str
    kind: Literal["text", "number", "percent", "metric"]


class TableView(WebModel):
    evidence_id: str
    columns: list[TableColumnView]
    rows: list[list[str]]
    row_count: int
    preview_count: int
    is_preview: bool = False
    truncated: bool = False


class ChartPointView(WebModel):
    label: str
    value: float
    display_value: str


class ChartView(WebModel):
    chart_id: str
    kind: Literal["bar", "line"]
    title: str
    subtitle: str
    alt_text: str
    x_field: str
    y_field: str
    x_label: str
    y_label: str
    points: list[ChartPointView]
    evidence_id: str


class MetricView(WebModel):
    key: str
    name: str
    expression: str
    description: str
    aggregation_label: str


class FilterView(WebModel):
    field: str
    label: str
    operator: str
    operator_label: str
    values_text: str


class QueryView(WebModel):
    evidence_id: str
    sql: str
    params_text: str
    row_count: int
    duration_ms: float
    truncated: bool


class EvidenceView(WebModel):
    evidence_id: str
    kind: str
    kind_label: str
    title: str
    source: str
    generated_by: str
    generated_by_label: str
    row_count: int
    preview_count: int
    preview_truncated: bool
    digest_short: str
    columns: list[str]
    rows: list[list[str]]
    note: str = ""


class TraceStepView(WebModel):
    actor: str
    actor_label: str
    action: str
    outcome: str
    outcome_label: str
    summary: str
    duration_ms: float | None = None
    timestamp: datetime


class BudgetView(WebModel):
    steps_used: int
    repair_attempts: int
    sql_queries: int
    rows_returned: int


class AnalysisResponse(WebModel):
    task_id: str
    session_id: str
    question: str
    role: DemoRole
    role_label: str
    status: str
    elapsed_ms: float
    clarification: ClarificationView | None = None
    error: ErrorView | None = None
    findings: list[FindingView] = Field(default_factory=list)
    table: TableView | None = None
    charts: list[ChartView] = Field(default_factory=list)
    metrics: list[MetricView] = Field(default_factory=list)
    filters: list[FilterView] = Field(default_factory=list)
    query: QueryView | None = None
    evidence: list[EvidenceView] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    trace: list[TraceStepView] = Field(default_factory=list)
    budget: BudgetView
    report_markdown: str | None = None

