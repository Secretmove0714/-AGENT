"""模型调用容错：错误分类、有限重试、指数退避、熔断和用量审计。"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from . import config
from .audit import AuditLog
from .budget import BudgetExceeded, RequestBudget


class ModelDegraded(RuntimeError):
    def __init__(self, error_type: str, message: str, *, attempts: int = 0):
        self.error_type = error_type
        self.attempts = attempts
        super().__init__(message)


class CircuitBreaker:
    def __init__(
        self,
        threshold: int = config.MODEL_CIRCUIT_FAILURE_THRESHOLD,
        recovery_seconds: float = config.MODEL_CIRCUIT_RECOVERY_SECONDS,
    ):
        self.threshold = max(1, int(threshold))
        self.recovery_seconds = max(0.0, float(recovery_seconds))
        self.failures = 0
        self.opened_at: float | None = None
        self._probe_in_flight = False
        self._lock = threading.Lock()

    def allow(self, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else float(now)
        with self._lock:
            if self.opened_at is None:
                return True
            if current - self.opened_at < self.recovery_seconds:
                return False
            if self._probe_in_flight:
                return False
            self._probe_in_flight = True
            return True

    def success(self) -> None:
        with self._lock:
            self.failures = 0
            self.opened_at = None
            self._probe_in_flight = False

    def cancel_probe(self) -> None:
        """释放半开探测占位但不重置熔断状态。"""
        with self._lock:
            self._probe_in_flight = False

    def failure(self, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else float(now)
        with self._lock:
            self.failures += 1
            self._probe_in_flight = False
            if self.failures >= self.threshold:
                self.opened_at = current
                return True
            return False

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "failures": self.failures,
                "open": self.opened_at is not None,
                "opened_at": self.opened_at,
            }


def classify_model_error(exc: BaseException) -> str:
    status = None
    for attribute in ("status_code", "status", "code"):
        value = getattr(exc, attribute, None)
        if isinstance(value, int):
            status = value
            break
    response = getattr(exc, "response", None)
    if status is None and response is not None:
        value = getattr(response, "status_code", None)
        if isinstance(value, int):
            status = value
    name = type(exc).__name__.lower()
    message = str(exc).lower()
    if status in {401, 403} or any(
        marker in name
        for marker in ("authentication", "permissiondenied", "unauthorized")
    ):
        return "auth"
    if status == 429 or any(
        marker in name for marker in ("ratelimit", "toomanyrequests")
    ) or "rate limit" in message or "too many requests" in message:
        return "rate_limit"
    if (
        status is not None and status >= 500
    ) or any(
        marker in name
        for marker in ("internalserver", "serviceunavailable", "badgateway")
    ):
        return "server"
    if isinstance(exc, TimeoutError) or any(
        marker in name for marker in ("timeout", "deadlineexceeded")
    ) or "timeout" in message or "timed out" in message or "超时" in message:
        return "timeout"
    if isinstance(exc, (ConnectionError, OSError)) or any(
        marker in name
        for marker in ("connection", "network", "dns", "proxyerror")
    ) or "connection" in message or "network" in message:
        return "network"
    return "service"


def extract_token_usage(result: Any) -> tuple[int, int]:
    """从 LangGraph 返回的消息中汇总 prompt/completion token。"""
    prompt_total = 0
    completion_total = 0
    messages = result.get("messages", []) if isinstance(result, dict) else []
    for message in messages or []:
        usage = getattr(message, "usage_metadata", None)
        if not isinstance(usage, dict):
            response = getattr(message, "response_metadata", None)
            usage = (
                response.get("token_usage")
                if isinstance(response, dict)
                else None
            )
        if not isinstance(usage, dict) or not usage:
            continue
        prompt = int(
            usage.get("input_tokens")
            or usage.get("prompt_tokens")
            or 0
        )
        completion = int(
            usage.get("output_tokens")
            or usage.get("completion_tokens")
            or 0
        )
        prompt_total += prompt
        completion_total += completion
    return prompt_total, completion_total


def estimate_cost(prompt_tokens: int, completion_tokens: int) -> float:
    return (
        prompt_tokens * config.MODEL_INPUT_COST_PER_MILLION
        + completion_tokens * config.MODEL_OUTPUT_COST_PER_MILLION
    ) / 1_000_000


class ModelRuntime:
    def __init__(
        self,
        model_name: str,
        audit: AuditLog,
        *,
        breaker: CircuitBreaker | None = None,
        max_attempts: int | None = None,
        backoff_seconds: float | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.model_name = model_name
        self.audit = audit
        self.breaker = breaker or CircuitBreaker()
        self.max_attempts = max(
            1,
            int(max_attempts if max_attempts is not None
                else config.MODEL_MAX_ATTEMPTS),
        )
        self.backoff_seconds = max(
            0.0,
            float(
                backoff_seconds
                if backoff_seconds is not None
                else config.MODEL_RETRY_BACKOFF_SECONDS
            ),
        )
        self.sleep = sleep

    def invoke(
        self,
        call: Callable[[], Any],
        budget: RequestBudget,
        *,
        quota_check: Callable[[str], None] | None = None,
    ) -> Any:
        last_error: BaseException | None = None
        last_kind = "service"
        for attempt in range(1, self.max_attempts + 1):
            if not self.breaker.allow():
                self._record(
                    status="circuit_open",
                    attempts=attempt,
                    error_type="circuit_open",
                    duration_ms=0.0,
                    prompt_tokens=0,
                    completion_tokens=0,
                )
                raise ModelDegraded(
                    "circuit_open",
                    "模型熔断器处于开启状态",
                    attempts=attempt,
                )
            try:
                call_number = budget.begin_model_call()
                if quota_check is not None and budget.subject:
                    quota_check(budget.subject)
            except BudgetExceeded as exc:
                self.breaker.cancel_probe()
                self._record(
                    status="degraded",
                    attempts=attempt,
                    error_type=exc.kind,
                    duration_ms=0.0,
                    prompt_tokens=0,
                    completion_tokens=0,
                    degradation_reason=str(exc),
                )
                raise ModelDegraded(
                    exc.kind, str(exc), attempts=attempt
                ) from exc

            started = time.monotonic()
            try:
                result = call()
                duration_ms = (time.monotonic() - started) * 1000
                budget.check_deadline()
                prompt_tokens, completion_tokens = extract_token_usage(result)
                cost = estimate_cost(prompt_tokens, completion_tokens)
                budget.record_tokens(
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    cost_usd=cost,
                )
                self.breaker.success()
                self._record(
                    status="ok",
                    attempts=attempt,
                    call_number=call_number,
                    duration_ms=duration_ms,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    cost_usd=cost,
                )
                return result
            except BudgetExceeded as exc:
                duration_ms = (time.monotonic() - started) * 1000
                # 模型调用本身已返回；Token/总耗时预算属于请求策略，不应熔断供应商。
                self.breaker.success()
                self._record(
                    status="degraded",
                    attempts=attempt,
                    call_number=call_number,
                    error_type=exc.kind,
                    duration_ms=duration_ms,
                    prompt_tokens=0,
                    completion_tokens=0,
                    degradation_reason=str(exc),
                )
                raise ModelDegraded(
                    exc.kind, str(exc), attempts=attempt
                ) from exc
            except Exception as exc:
                duration_ms = (time.monotonic() - started) * 1000
                last_error = exc
                last_kind = classify_model_error(exc)
                circuit_opened = self.breaker.failure()
                retryable = last_kind != "auth"
                if (
                    retryable
                    and attempt < self.max_attempts
                    and budget.remaining_seconds() > 0
                    and not circuit_opened
                ):
                    self._record(
                        status="retry_scheduled",
                        attempts=attempt,
                        call_number=call_number,
                        error_type=last_kind,
                        error=f"{type(exc).__name__}: {exc}"[:500],
                        duration_ms=duration_ms,
                        prompt_tokens=0,
                        completion_tokens=0,
                        degradation_reason="retry_scheduled",
                    )
                    delay = min(
                        self.backoff_seconds * (2 ** (attempt - 1)),
                        budget.remaining_seconds(),
                    )
                    if delay > 0:
                        self.sleep(delay)
                    continue
                self._record(
                    status="degraded",
                    attempts=attempt,
                    call_number=call_number,
                    error_type=last_kind,
                    error=f"{type(exc).__name__}: {exc}"[:500],
                    duration_ms=duration_ms,
                    prompt_tokens=0,
                    completion_tokens=0,
                    degradation_reason=(
                        "circuit_open" if circuit_opened else last_kind
                    ),
                )
                raise ModelDegraded(
                    last_kind,
                    f"{type(last_error).__name__}: {last_error}",
                    attempts=attempt,
                ) from exc
        raise ModelDegraded(last_kind, "模型调用失败", attempts=self.max_attempts)

    def _record(
        self,
        *,
        status: str,
        attempts: int,
        error_type: str | None = None,
        error: str | None = None,
        duration_ms: float = 0.0,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        call_number: int | None = None,
        cost_usd: float = 0.0,
        degradation_reason: str | None = None,
    ) -> None:
        total_tokens = prompt_tokens + completion_tokens
        event = {
            "event": "model_call",
            "model": self.model_name,
            "status": status,
            "attempt": attempts,
            "call_number": call_number,
            "duration_ms": round(duration_ms, 2),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "estimated_cost_usd": round(cost_usd, 6),
            "error_type": error_type,
            "error": error,
            "degradation_reason": degradation_reason,
        }
        self.audit.write(
            "model_call",
            **{key: value for key, value in event.items() if key != "event"},
        )
        try:
            from .observability import record_model_metric

            record_model_metric(event)
        except Exception:
            pass
