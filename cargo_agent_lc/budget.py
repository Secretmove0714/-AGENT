"""统一请求预算：Agent 交接、工具、模型调用、Token 与总耗时。"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

from . import config


class BudgetExceeded(RuntimeError):
    def __init__(self, kind: str, detail: str = "", retry_after: int = 0):
        self.kind = kind
        self.detail = detail
        self.retry_after = max(0, int(retry_after))
        message = detail or f"请求预算已耗尽：{kind}"
        super().__init__(message)


@dataclass
class RequestBudget:
    max_handoffs: int = 4
    max_tool_calls: int = 8
    max_model_calls: int = 3
    max_tokens: int = 24_000
    max_seconds: float = 30.0
    max_agent_events: int = 12
    handoffs: int = 0
    tool_calls: int = 0
    model_calls: int = 0
    tokens: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    agent_events: int = 0
    estimated_cost_usd: float = 0.0
    subject: str | None = None
    started_at: float = field(default_factory=time.monotonic)
    tool_names: list[str] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @classmethod
    def from_config(cls, *, subject: str | None = None) -> "RequestBudget":
        return cls(
            max_handoffs=config.REQUEST_MAX_HANDOFFS,
            max_tool_calls=config.REQUEST_MAX_TOOL_CALLS,
            max_model_calls=config.REQUEST_MAX_MODEL_CALLS,
            max_tokens=config.REQUEST_MAX_TOKENS,
            max_seconds=config.REQUEST_MAX_SECONDS,
            subject=subject,
        )

    def elapsed_seconds(self) -> float:
        return max(0.0, time.monotonic() - self.started_at)

    def remaining_seconds(self) -> float:
        return max(0.0, self.max_seconds - self.elapsed_seconds())

    def remaining_tokens(self) -> int:
        if self.max_tokens <= 0:
            return 0
        return max(0, self.max_tokens - self.tokens)

    def check_deadline(self) -> None:
        if self.remaining_seconds() <= 0:
            raise BudgetExceeded(
                "total_timeout",
                f"请求总耗时超过 {self.max_seconds:g} 秒",
            )

    def record_agent_event(self) -> None:
        with self._lock:
            if self.agent_events >= self.max_agent_events:
                raise BudgetExceeded("agent_events", "Agent 事件预算已耗尽")
            self.agent_events += 1
            self.check_deadline()

    def record_handoff(self, from_agent: str, to_agent: str) -> None:
        with self._lock:
            if self.handoffs >= self.max_handoffs:
                raise BudgetExceeded(
                    "handoffs",
                    f"Agent 交接次数超过上限 {self.max_handoffs}"
                    f"（{from_agent} -> {to_agent}）",
                )
            self.handoffs += 1
            self.check_deadline()

    def record_tool_call(self, tool_name: str) -> None:
        with self._lock:
            if self.tool_calls >= self.max_tool_calls:
                raise BudgetExceeded(
                    "tool_calls",
                    f"工具调用次数超过上限 {self.max_tool_calls}",
                )
            self.tool_calls += 1
            self.tool_names.append(tool_name)
            self.check_deadline()

    def begin_model_call(self) -> int:
        with self._lock:
            if self.model_calls >= self.max_model_calls:
                raise BudgetExceeded(
                    "model_calls",
                    f"模型调用次数超过上限 {self.max_model_calls}",
                )
            if self.max_tokens > 0 and self.tokens >= self.max_tokens:
                raise BudgetExceeded("tokens", "模型 Token 预算已耗尽")
            self.check_deadline()
            self.model_calls += 1
            return self.model_calls

    def record_tokens(
        self,
        *,
        prompt_tokens: int,
        completion_tokens: int,
        cost_usd: float = 0.0,
    ) -> None:
        with self._lock:
            prompt = max(0, int(prompt_tokens))
            completion = max(0, int(completion_tokens))
            self.prompt_tokens += prompt
            self.completion_tokens += completion
            self.tokens += prompt + completion
            self.estimated_cost_usd += max(0.0, float(cost_usd))
            if self.max_tokens > 0 and self.tokens > self.max_tokens:
                raise BudgetExceeded(
                    "tokens",
                    f"模型 Token 使用 {self.tokens} 超过预算 {self.max_tokens}",
                )

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "handoffs": self.handoffs,
                "max_handoffs": self.max_handoffs,
                "tool_calls": self.tool_calls,
                "max_tool_calls": self.max_tool_calls,
                "model_calls": self.model_calls,
                "max_model_calls": self.max_model_calls,
                "tokens": self.tokens,
                "max_tokens": self.max_tokens,
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "estimated_cost_usd": round(self.estimated_cost_usd, 6),
                "elapsed_seconds": round(self.elapsed_seconds(), 4),
                "max_seconds": self.max_seconds,
                "agent_events": self.agent_events,
                "tool_names": list(self.tool_names),
            }
