from __future__ import annotations

from insight_mas.domain.errors import InvalidTransitionError
from insight_mas.domain.models import TaskStatus


ALLOWED_TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.RECEIVED: frozenset(
        {TaskStatus.PLANNING, TaskStatus.FAILED, TaskStatus.CANCELLED}
    ),
    TaskStatus.PLANNING: frozenset(
        {
            TaskStatus.DISCOVERING,
            TaskStatus.NEEDS_CLARIFICATION,
            TaskStatus.FAILED,
        }
    ),
    TaskStatus.NEEDS_CLARIFICATION: frozenset(
        {TaskStatus.PLANNING, TaskStatus.FAILED, TaskStatus.CANCELLED}
    ),
    TaskStatus.DISCOVERING: frozenset({TaskStatus.QUERYING, TaskStatus.FAILED}),
    TaskStatus.QUERYING: frozenset({TaskStatus.ANALYZING, TaskStatus.FAILED}),
    TaskStatus.ANALYZING: frozenset({TaskStatus.VISUALIZING, TaskStatus.FAILED}),
    TaskStatus.VISUALIZING: frozenset({TaskStatus.REVIEWING, TaskStatus.FAILED}),
    TaskStatus.REVIEWING: frozenset(
        {
            TaskStatus.REPORTING,
            TaskStatus.REPAIRING,
            TaskStatus.FAILED,
            TaskStatus.CANCELLED,
        }
    ),
    TaskStatus.REPAIRING: frozenset(
        {
            TaskStatus.DISCOVERING,
            TaskStatus.QUERYING,
            TaskStatus.ANALYZING,
            TaskStatus.VISUALIZING,
            TaskStatus.FAILED,
        }
    ),
    TaskStatus.REPORTING: frozenset({TaskStatus.COMPLETED, TaskStatus.FAILED}),
    TaskStatus.COMPLETED: frozenset(),
    TaskStatus.FAILED: frozenset(),
    TaskStatus.CANCELLED: frozenset(),
}

TERMINAL_STATUSES: frozenset[TaskStatus] = frozenset(
    {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}
)


def transition_status(current: TaskStatus, target: TaskStatus) -> TaskStatus:
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidTransitionError(f"illegal task transition: {current.value} -> {target.value}")
    return target

