from __future__ import annotations


class AssistantError(Exception):
    """An error safe to surface to the user without internal details."""

    def __init__(self, code: str, user_message: str, *, retryable: bool = False) -> None:
        super().__init__(user_message)
        self.code = code
        self.user_message = user_message
        self.retryable = retryable


class AccessDeniedError(AssistantError):
    def __init__(self, user_message: str) -> None:
        super().__init__("ACCESS_DENIED", user_message, retryable=False)


class PlanValidationError(AssistantError):
    def __init__(self, user_message: str) -> None:
        super().__init__("INVALID_PLAN", user_message, retryable=False)


class QueryPolicyError(AssistantError):
    def __init__(self, user_message: str) -> None:
        super().__init__("QUERY_POLICY_VIOLATION", user_message, retryable=False)


class QueryExecutionError(AssistantError):
    def __init__(self, user_message: str, *, retryable: bool = False) -> None:
        super().__init__("QUERY_EXECUTION_FAILED", user_message, retryable=retryable)


class QueryTimeoutError(AssistantError):
    def __init__(self, user_message: str = "查询超时，已取消执行。请缩小时间范围或补充筛选条件。") -> None:
        super().__init__("QUERY_TIMEOUT", user_message, retryable=True)


class InvalidTransitionError(Exception):
    """Raised when orchestration attempts an illegal task-state transition."""


class BudgetExhaustedError(AssistantError):
    def __init__(self, user_message: str = "分析步骤超过上限，任务已安全停止。") -> None:
        super().__init__("BUDGET_EXHAUSTED", user_message, retryable=False)

