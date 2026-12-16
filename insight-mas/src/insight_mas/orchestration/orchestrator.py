from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable, TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph

from insight_mas.agents.analytics import AnalyticsAgent
from insight_mas.agents.base import BaseAgent
from insight_mas.agents.query import QueryAgent
from insight_mas.agents.reporter import ReporterAgent
from insight_mas.agents.reviewer import ReviewerAgent
from insight_mas.agents.steward import DataStewardAgent
from insight_mas.agents.visualization import VisualizationAgent
from insight_mas.domain.errors import (
    AssistantError,
    BudgetExhaustedError,
    InvalidTransitionError,
)
from insight_mas.domain.models import (
    AuditEvent,
    ClarificationPrompt,
    Evidence,
    EvidenceKind,
    Principal,
    TaskError,
    TaskState,
    TaskStatus,
    utcnow,
)
from insight_mas.orchestration.state_machine import (
    TERMINAL_STATUSES,
    transition_status,
)
from insight_mas.persistence.postgres import NoopTaskStore, TaskStore


@dataclass(frozen=True)
class OrchestratorLimits:
    max_steps: int = 24
    max_repairs: int = 1
    max_agent_attempts: int = 2


class TaskGraphState(TypedDict):
    task: TaskState


class Orchestrator:
    """LangGraph-based bounded workflow; owns all task-state mutations."""

    def __init__(
        self,
        *,
        planner: BaseAgent,
        steward: DataStewardAgent,
        query: QueryAgent,
        analytics: AnalyticsAgent,
        visualization: VisualizationAgent,
        reviewer: ReviewerAgent,
        reporter: ReporterAgent,
        limits: OrchestratorLimits | None = None,
        task_store: TaskStore | None = None,
        checkpointer: Any | None = None,
        resource_closers: Iterable[Callable[[], None]] = (),
    ) -> None:
        self.planner = planner
        self.steward = steward
        self.query = query
        self.analytics = analytics
        self.visualization = visualization
        self.reviewer = reviewer
        self.reporter = reporter
        self.limits = limits or OrchestratorLimits()
        self.task_store = task_store or NoopTaskStore()
        self.checkpointer = checkpointer
        self._resource_closers = list(resource_closers)
        self.graph = self._compile_graph()

    @staticmethod
    def _audit(
        state: TaskState,
        actor: str,
        action: str,
        outcome: str,
        summary: str,
        *,
        duration_ms: float | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        state.audit.append(
            AuditEvent(
                event_id=f"evt-{len(state.audit) + 1:04d}",
                actor=actor,
                action=action,
                outcome=outcome,
                summary=summary,
                duration_ms=round(duration_ms, 3) if duration_ms is not None else None,
                details=details or {},
            )
        )
        state.updated_at = utcnow()

    def _transition(
        self,
        state: TaskState,
        target: TaskStatus,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        previous = state.status
        state.status = transition_status(previous, target)
        merged = {"from": previous.value, "to": target.value}
        if details:
            merged.update(details)
        self._audit(
            state,
            "orchestrator",
            "transition",
            "succeeded",
            f"{previous.value} -> {target.value}",
            details=merged,
        )

    def _invoke(self, state: TaskState, agent: BaseAgent) -> Any:
        last_error: AssistantError | None = None
        for attempt in range(1, self.limits.max_agent_attempts + 1):
            if state.budget.steps_used >= self.limits.max_steps:
                raise BudgetExhaustedError()
            state.budget.steps_used += 1
            started = time.perf_counter()
            try:
                result = agent.run(state)
            except AssistantError as exc:
                duration_ms = (time.perf_counter() - started) * 1000.0
                self._audit(
                    state,
                    agent.role.value,
                    "agent_run",
                    "failed",
                    f"{exc.code}: {exc.user_message}",
                    duration_ms=duration_ms,
                    details={"code": exc.code, "attempt": attempt, "retryable": exc.retryable},
                )
                last_error = exc
                if exc.retryable and attempt < self.limits.max_agent_attempts:
                    self._audit(
                        state,
                        "orchestrator",
                        "agent_retry",
                        "scheduled",
                        f"{agent.role.value} failed with retryable code {exc.code}",
                        details={"role": agent.role.value, "attempt": attempt + 1},
                    )
                    continue
                raise
            except Exception as exc:
                duration_ms = (time.perf_counter() - started) * 1000.0
                self._audit(
                    state,
                    agent.role.value,
                    "agent_run",
                    "unexpected_error",
                    f"unexpected exception: {type(exc).__name__}",
                    duration_ms=duration_ms,
                    details={"exception_type": type(exc).__name__, "attempt": attempt},
                )
                raise AssistantError(
                    "INTERNAL_ERROR",
                    "分析执行出现内部错误，请稍后重试或联系管理员。",
                ) from exc

            duration_ms = (time.perf_counter() - started) * 1000.0
            self._audit(
                state,
                agent.role.value,
                "agent_run",
                "succeeded",
                f"{agent.role.value} completed",
                duration_ms=duration_ms,
                details={"attempt": attempt},
            )
            return result
        if last_error is not None:  # pragma: no cover - loop either returns or raises
            raise last_error
        raise BudgetExhaustedError()

    @staticmethod
    def _upsert_evidence(state: TaskState, evidence: Evidence) -> None:
        for index, existing in enumerate(state.evidence):
            if existing.evidence_id == evidence.evidence_id:
                state.evidence[index] = evidence
                return
        state.evidence.append(evidence)

    @staticmethod
    def _extend_warnings(state: TaskState, warnings: list[str]) -> None:
        for warning in warnings:
            if warning not in state.warnings:
                state.warnings.append(warning)

    @staticmethod
    def _prepare_repair(state: TaskState, target: TaskStatus) -> None:
        state.warnings = []
        if target == TaskStatus.VISUALIZING:
            state.charts = []
            state.review = None
            return
        if target == TaskStatus.ANALYZING:
            state.evidence = [
                item for item in state.evidence if item.kind != EvidenceKind.COMPUTATION
            ]
            state.analytics = None
            state.findings = []
            state.charts = []
            state.review = None
            return
        if target in {TaskStatus.QUERYING, TaskStatus.DISCOVERING}:
            if target == TaskStatus.QUERYING:
                state.evidence = [
                    item
                    for item in state.evidence
                    if item.kind == EvidenceKind.METRIC_DEFINITION
                ]
            else:
                state.evidence = []
                state.discovery = None
            state.query_result = None
            state.query_evidence_id = None
            state.analytics = None
            state.findings = []
            state.charts = []
            state.review = None

    def _handle_stage(self, state: TaskState) -> None:
        if state.status == TaskStatus.PLANNING:
            plan = self._invoke(state, self.planner)
            state.plan = plan
            if plan.requires_clarification:
                state.clarification = ClarificationPrompt(
                    question=plan.clarification_question or "请补充分析需求。",
                    missing_fields=["metric_and_scope"],
                )
                self._transition(state, TaskStatus.NEEDS_CLARIFICATION)
            else:
                self._transition(state, TaskStatus.DISCOVERING)
            return

        if state.status == TaskStatus.DISCOVERING:
            artifact = self._invoke(state, self.steward)
            state.discovery = artifact.discovery
            for evidence in artifact.evidence:
                self._upsert_evidence(state, evidence)
            self._transition(state, TaskStatus.QUERYING)
            return

        if state.status == TaskStatus.QUERYING:
            artifact = self._invoke(state, self.query)
            state.query_result = artifact.result
            state.query_evidence_id = artifact.evidence.evidence_id
            self._upsert_evidence(state, artifact.evidence)
            state.budget.sql_queries += 1
            state.budget.rows_returned += artifact.result.row_count
            self._transition(state, TaskStatus.ANALYZING)
            return

        if state.status == TaskStatus.ANALYZING:
            result = self._invoke(state, self.analytics)
            state.analytics = result
            state.findings = result.findings
            if result.summary_evidence is not None:
                self._upsert_evidence(state, result.summary_evidence)
            if result.share_evidence is not None:
                self._upsert_evidence(state, result.share_evidence)
            self._extend_warnings(state, result.warnings)
            self._transition(state, TaskStatus.VISUALIZING)
            return

        if state.status == TaskStatus.VISUALIZING:
            artifact = self._invoke(state, self.visualization)
            state.charts = artifact.charts
            self._extend_warnings(state, artifact.warnings)
            self._transition(state, TaskStatus.REVIEWING)
            return

        if state.status == TaskStatus.REVIEWING:
            review = self._invoke(state, self.reviewer)
            state.review = review
            self._extend_warnings(
                state,
                [issue.message for issue in review.issues if issue.severity == "warning"],
            )
            if review.passed:
                self._transition(state, TaskStatus.REPORTING)
            elif (
                review.retry_from is not None
                and state.budget.repair_attempts < self.limits.max_repairs
            ):
                state.repair_notes = list(review.issues)
                state.budget.repair_attempts += 1
                self._transition(
                    state,
                    TaskStatus.REPAIRING,
                    details={"retry_from": review.retry_from.value},
                )
            else:
                raise AssistantError(
                    "REVIEW_FAILED",
                    "结果未通过证据核验，已停止生成报告。",
                )
            return

        if state.status == TaskStatus.REPAIRING:
            target = state.review.retry_from if state.review else None
            allowed_targets = {
                TaskStatus.DISCOVERING,
                TaskStatus.QUERYING,
                TaskStatus.ANALYZING,
                TaskStatus.VISUALIZING,
            }
            if target not in allowed_targets:
                raise AssistantError("REPAIR_FAILED", "无法确定有效的修复起点。")
            self._prepare_repair(state, target)
            self._transition(state, target)
            return

        if state.status == TaskStatus.REPORTING:
            report = self._invoke(state, self.reporter)
            state.report = report
            self._transition(state, TaskStatus.COMPLETED)
            return

        raise InvalidTransitionError(f"unexpected orchestration status: {state.status.value}")

    def _mark_failed(
        self,
        state: TaskState,
        error: AssistantError,
        *,
        unexpected_type: str | None = None,
    ) -> None:
        if unexpected_type is not None:
            self._audit(
                state,
                "orchestrator",
                "unexpected_error",
                "failed",
                unexpected_type,
                details={"exception_type": unexpected_type},
            )
            safe_error = AssistantError(
                "INTERNAL_ERROR",
                "分析执行出现内部错误，请稍后重试或联系管理员。",
            )
        else:
            safe_error = error
        state.error = TaskError(
            code=safe_error.code,
            message=safe_error.user_message,
            retryable=safe_error.retryable,
        )
        if state.status not in TERMINAL_STATUSES:
            self._transition(
                state,
                TaskStatus.FAILED,
                details={"error_code": safe_error.code},
            )
        self._audit(
            state,
            "orchestrator",
            "task_finished",
            "failed",
            f"{safe_error.code}: {safe_error.user_message}",
        )

    def _run_graph_node(
        self, stage: TaskStatus, graph_state: TaskGraphState
    ) -> TaskGraphState:
        state = graph_state["task"]
        try:
            self._handle_stage(state)
        except AssistantError as exc:
            self._mark_failed(state, exc)
        except Exception as exc:
            self._mark_failed(
                state,
                AssistantError("INTERNAL_ERROR", "分析执行出现内部错误。"),
                unexpected_type=type(exc).__name__,
            )
        return {"task": state}

    def _route_after(self, stage: TaskStatus) -> Callable[[TaskGraphState], str]:
        def route(graph_state: TaskGraphState) -> str:
            status = graph_state["task"].status
            if status in {TaskStatus.FAILED, TaskStatus.CANCELLED}:
                return "done"
            if stage == TaskStatus.PLANNING:
                if status == TaskStatus.NEEDS_CLARIFICATION:
                    return "done"
                return {
                    TaskStatus.DISCOVERING: "discovering",
                }.get(status, "done")
            if stage == TaskStatus.DISCOVERING:
                return {TaskStatus.QUERYING: "querying"}.get(status, "done")
            if stage == TaskStatus.QUERYING:
                return {TaskStatus.ANALYZING: "analyzing"}.get(status, "done")
            if stage == TaskStatus.ANALYZING:
                return {TaskStatus.VISUALIZING: "visualizing"}.get(
                    status, "done"
                )
            if stage == TaskStatus.VISUALIZING:
                return {TaskStatus.REVIEWING: "reviewing"}.get(status, "done")
            if stage == TaskStatus.REVIEWING:
                return {
                    TaskStatus.REPORTING: "reporting",
                    TaskStatus.REPAIRING: "repairing",
                }.get(status, "done")
            if stage == TaskStatus.REPAIRING:
                return {
                    TaskStatus.DISCOVERING: "discovering",
                    TaskStatus.QUERYING: "querying",
                    TaskStatus.ANALYZING: "analyzing",
                    TaskStatus.VISUALIZING: "visualizing",
                }.get(status, "done")
            return "done"

        return route

    def _compile_graph(self) -> Any:
        node_stages = {
            "planning": TaskStatus.PLANNING,
            "discovering": TaskStatus.DISCOVERING,
            "querying": TaskStatus.QUERYING,
            "analyzing": TaskStatus.ANALYZING,
            "visualizing": TaskStatus.VISUALIZING,
            "reviewing": TaskStatus.REVIEWING,
            "repairing": TaskStatus.REPAIRING,
            "reporting": TaskStatus.REPORTING,
        }
        workflow = StateGraph(TaskGraphState)
        for node_name, stage in node_stages.items():
            workflow.add_node(
                node_name,
                lambda graph_state, current=stage: self._run_graph_node(
                    current, graph_state
                ),
                metadata={"stage": stage.value},
            )

        workflow.add_edge(START, "planning")
        workflow.add_conditional_edges(
            "planning",
            self._route_after(TaskStatus.PLANNING),
            {"discovering": "discovering", "done": END},
        )
        workflow.add_conditional_edges(
            "discovering",
            self._route_after(TaskStatus.DISCOVERING),
            {"querying": "querying", "done": END},
        )
        workflow.add_conditional_edges(
            "querying",
            self._route_after(TaskStatus.QUERYING),
            {"analyzing": "analyzing", "done": END},
        )
        workflow.add_conditional_edges(
            "analyzing",
            self._route_after(TaskStatus.ANALYZING),
            {"visualizing": "visualizing", "done": END},
        )
        workflow.add_conditional_edges(
            "visualizing",
            self._route_after(TaskStatus.VISUALIZING),
            {"reviewing": "reviewing", "done": END},
        )
        workflow.add_conditional_edges(
            "reviewing",
            self._route_after(TaskStatus.REVIEWING),
            {
                "reporting": "reporting",
                "repairing": "repairing",
                "done": END,
            },
        )
        workflow.add_conditional_edges(
            "repairing",
            self._route_after(TaskStatus.REPAIRING),
            {
                "discovering": "discovering",
                "querying": "querying",
                "analyzing": "analyzing",
                "visualizing": "visualizing",
                "done": END,
            },
        )
        workflow.add_edge("reporting", END)
        return workflow.compile(checkpointer=self.checkpointer)

    @staticmethod
    def _graph_config(state: TaskState) -> dict[str, Any]:
        return {
            "configurable": {"thread_id": state.task_id},
            "recursion_limit": 60,
        }

    def _finish_audit(self, state: TaskState) -> None:
        if state.status == TaskStatus.COMPLETED:
            self._audit(
                state,
                "orchestrator",
                "task_finished",
                "succeeded",
                "report delivered after evidence review",
            )
        elif state.status == TaskStatus.NEEDS_CLARIFICATION:
            self._audit(
                state,
                "orchestrator",
                "task_finished",
                "paused",
                "waiting for user clarification",
            )

    def _persist_task(self, state: TaskState) -> None:
        try:
            self.task_store.save_task(state)
        except Exception as exc:
            state.warnings.append("任务状态持久化失败，请联系管理员。")
            self._audit(
                state,
                "orchestrator",
                "task_persist",
                "failed",
                type(exc).__name__,
                details={"exception_type": type(exc).__name__},
            )

    def run(
        self,
        question: str,
        principal: Principal,
        *,
        session_id: str | None = None,
        task_id: str | None = None,
    ) -> TaskState:
        cleaned = question.strip()
        if not cleaned:
            raise ValueError("question must not be blank")
        state = TaskState(
            task_id=task_id or f"task-{uuid4().hex[:12]}",
            session_id=session_id or f"session-{uuid4().hex[:12]}",
            question=cleaned,
            principal=principal,
        )
        self._audit(
            state,
            "orchestrator",
            "task_received",
            "accepted",
            "analysis task accepted",
        )

        try:
            self._transition(state, TaskStatus.PLANNING)
            result = self.graph.invoke(
                {"task": state},
                config=self._graph_config(state),
            )
            final_task = result.get("task") if isinstance(result, dict) else result
            state = (
                final_task
                if isinstance(final_task, TaskState)
                else TaskState.model_validate(final_task)
            )
            self._finish_audit(state)
        except AssistantError as exc:
            self._mark_failed(state, exc)
        except Exception as exc:
            self._mark_failed(
                state,
                AssistantError("INTERNAL_ERROR", "分析执行出现内部错误。"),
                unexpected_type=type(exc).__name__,
            )

        self._persist_task(state)
        return state

    def close(self) -> None:
        self.task_store.close()
        for closer in self._resource_closers:
            try:
                closer()
            except Exception:
                pass


LangGraphOrchestrator = Orchestrator

