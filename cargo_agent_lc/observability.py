"""结构化日志、request_id/trace_id、指标与 P50/P95 延迟统计。"""
from __future__ import annotations

import contextvars
import json
import logging
import re
import threading
import time
import uuid
from collections import Counter, defaultdict, deque
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from fastapi import Request

_REQUEST_ID: contextvars.ContextVar[str] = contextvars.ContextVar(
    "cargo_request_id", default=""
)
_TRACE_ID: contextvars.ContextVar[str] = contextvars.ContextVar(
    "cargo_trace_id", default=""
)
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
_HISTOGRAM_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


def current_request_id() -> str:
    return _REQUEST_ID.get()


def current_trace_id() -> str:
    return _TRACE_ID.get()


@contextmanager
def log_context(
    request_id: str,
    trace_id: str = "",
) -> Iterator[None]:
    request_token = _REQUEST_ID.set(request_id)
    trace_token = _TRACE_ID.set(trace_id)
    try:
        yield
    finally:
        _REQUEST_ID.reset(request_token)
        _TRACE_ID.reset(trace_token)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": current_request_id(),
            "trace_id": current_trace_id(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        for key in ("event", "method", "path", "status", "duration_ms", "error_type"):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging() -> None:
    logger = logging.getLogger("cargo_agent_lc")
    if any(getattr(handler, "_cargo_json", False) for handler in logger.handlers):
        return
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    handler._cargo_json = True  # type: ignore[attr-defined]
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * ratio))))
    return ordered[index]


class MetricsRegistry:
    def __init__(self):
        self._lock = threading.Lock()
        self._counters: Counter[tuple[str, tuple[tuple[str, str], ...]]] = Counter()
        self._hist_buckets: dict[tuple[str, tuple[tuple[str, str], ...]], list[int]] = {}
        self._hist_sums: Counter[tuple[str, tuple[tuple[str, str], ...]]] = Counter()
        self._hist_counts: Counter[tuple[str, tuple[tuple[str, str], ...]]] = Counter()
        self._samples: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=2048))

    @staticmethod
    def _labels(labels: dict[str, Any] | None) -> tuple[tuple[str, str], ...]:
        return tuple(sorted((str(k), str(v)) for k, v in (labels or {}).items()))

    def increment(
        self,
        name: str,
        value: float = 1,
        **labels: Any,
    ) -> None:
        key = (name, self._labels(labels))
        with self._lock:
            self._counters[key] += value

    def observe(
        self,
        name: str,
        value: float,
        *,
        route: str = "global",
        **labels: Any,
    ) -> None:
        key = (name, self._labels(labels))
        with self._lock:
            if key not in self._hist_buckets:
                self._hist_buckets[key] = [0] * (len(_HISTOGRAM_BUCKETS) + 1)
            buckets = self._hist_buckets[key]
            for index, upper in enumerate(_HISTOGRAM_BUCKETS):
                if value <= upper:
                    buckets[index] += 1
            buckets[-1] += 1
            self._hist_sums[key] += value
            self._hist_counts[key] += 1
            self._samples[route].append(value)

    def record_model_event(self, event: dict[str, Any]) -> None:
        model = str(event.get("model") or "unknown")
        status = str(event.get("status") or "unknown")
        self.increment("model_calls_total", model=model, status=status)
        prompt = int(event.get("prompt_tokens") or 0)
        completion = int(event.get("completion_tokens") or 0)
        if prompt:
            self.increment("model_tokens_total", prompt, model=model, token_type="prompt")
        if completion:
            self.increment("model_tokens_total", completion, model=model, token_type="completion")
        cost = float(event.get("estimated_cost_usd") or 0.0)
        if cost:
            self.increment("model_cost_usd_total", cost, model=model)
        if event.get("duration_ms") is not None:
            self.observe(
                "model_call_duration_seconds",
                float(event["duration_ms"]) / 1000.0,
                route="model",
                model=model,
            )

    def record_http(
        self,
        method: str,
        path: str,
        status: int,
        duration_seconds: float,
    ) -> None:
        self.increment(
            "http_requests_total",
            method=method,
            path=path,
            status=status,
        )
        if status >= 500:
            self.increment("http_server_errors_total", path=path, status=status)
        elif status >= 400:
            self.increment("http_client_errors_total", path=path, status=status)
        self.observe(
            "http_request_duration_seconds",
            duration_seconds,
            route=path,
            method=method,
        )

    def record_tool(self, tool_name: str, status: str) -> None:
        self.increment(
            "tool_calls_total",
            tool=tool_name,
            status=status,
        )

    def record_audit_failure(self, target: str, error_type: str) -> None:
        self.increment(
            "audit_write_failures_total",
            target=target,
            error_type=error_type,
        )

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            counters = [
                {"name": name, "labels": dict(labels), "value": value}
                for (name, labels), value in self._counters.items()
            ]
            http_total = sum(
                value for (name, _), value in self._counters.items()
                if name == "http_requests_total"
            )
            http_errors = sum(
                value for (name, _), value in self._counters.items()
                if name in {"http_client_errors_total", "http_server_errors_total"}
            )
            http_5xx = sum(
                value for (name, _), value in self._counters.items()
                if name == "http_server_errors_total"
            )
            tool_total = sum(
                value for (name, _), value in self._counters.items()
                if name == "tool_calls_total"
            )
            tool_failed = sum(
                value for (name, labels), value in self._counters.items()
                if name == "tool_calls_total"
                and dict(labels).get("status") not in {"done", "replayed"}
            )
            samples = {
                route: list(values)
                for route, values in self._samples.items()
            }
            all_samples = [value for values in samples.values() for value in values]
            model_tokens = sum(
                value for (name, _), value in self._counters.items()
                if name == "model_tokens_total"
            )
            model_cost = sum(
                value for (name, _), value in self._counters.items()
                if name == "model_cost_usd_total"
            )
            audit_failures = sum(
                value for (name, _), value in self._counters.items()
                if name == "audit_write_failures_total"
            )
        return {
            "http": {
                "requests": int(http_total),
                "errors": int(http_errors),
                "server_errors": int(http_5xx),
                "error_rate": round(http_errors / http_total, 6) if http_total else 0.0,
                "p50_ms": round(percentile(all_samples, 0.50) * 1000, 3),
                "p95_ms": round(percentile(all_samples, 0.95) * 1000, 3),
                "routes": {
                    route: {
                        "count": len(values),
                        "p50_ms": round(percentile(values, 0.50) * 1000, 3),
                        "p95_ms": round(percentile(values, 0.95) * 1000, 3),
                    }
                    for route, values in samples.items()
                },
            },
            "tools": {
                "calls": int(tool_total),
                "failures": int(tool_failed),
                "failure_rate": round(tool_failed / tool_total, 6) if tool_total else 0.0,
            },
            "models": {
                "tokens": int(model_tokens),
                "estimated_cost_usd": round(model_cost, 6),
            },
            "audit_write_failures": int(audit_failures),
            "counters": counters,
        }

    @staticmethod
    def _escape_label(value: str) -> str:
        return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')

    def render_prometheus(self) -> str:
        lines: list[str] = []
        with self._lock:
            counters = dict(self._counters)
            hist_buckets = {key: list(value) for key, value in self._hist_buckets.items()}
            hist_sums = dict(self._hist_sums)
            hist_counts = dict(self._hist_counts)

        def label_text(labels: tuple[tuple[str, str], ...]) -> str:
            if not labels:
                return ""
            return "{" + ",".join(
                f'{key}="{self._escape_label(value)}"' for key, value in labels
            ) + "}"

        by_counter_name: dict[str, list[tuple[tuple[tuple[str, str], ...], float]]] = defaultdict(list)
        for (name, labels), value in sorted(counters.items()):
            by_counter_name[name].append((labels, value))
        for name, entries in sorted(by_counter_name.items()):
            lines.append(f"# TYPE {name} counter")
            for labels, value in entries:
                lines.append(f"{name}{label_text(labels)} {value:.6g}")
        by_hist_name: dict[str, list[tuple[tuple[tuple[str, str], ...], list[int]]]] = defaultdict(list)
        for (name, labels), buckets in sorted(hist_buckets.items()):
            by_hist_name[name].append((labels, buckets))
        for name, entries in sorted(by_hist_name.items()):
            lines.append(f"# TYPE {name} histogram")
            for labels, buckets in entries:
                rendered_labels = label_text(labels)
                for index, upper in enumerate(_HISTOGRAM_BUCKETS):
                    prefix = (
                        rendered_labels[:-1] + f',le="{upper}"' + "}"
                        if rendered_labels else f'{{le="{upper}"}}'
                    )
                    lines.append(f"{name}_bucket{prefix} {buckets[index]}")
                prefix = (
                    rendered_labels[:-1] + ',le="+Inf"}' if rendered_labels else '{le="+Inf"}'
                )
                lines.append(f"{name}_bucket{prefix} {buckets[-1]}")
                lines.append(f"{name}_sum{rendered_labels} {hist_sums[(name, labels)]:.6f}")
                lines.append(f"{name}_count{rendered_labels} {hist_counts[(name, labels)]}")
        snapshot = self.snapshot()
        lines.append("# TYPE cargo_http_error_rate gauge")
        lines.append(f"cargo_http_error_rate {snapshot['http']['error_rate']:.6f}")
        lines.append("# TYPE cargo_http_p50_ms gauge")
        lines.append(f"cargo_http_p50_ms {snapshot['http']['p50_ms']:.3f}")
        lines.append("# TYPE cargo_http_p95_ms gauge")
        lines.append(f"cargo_http_p95_ms {snapshot['http']['p95_ms']:.3f}")
        lines.append("# TYPE cargo_tool_failure_rate gauge")
        lines.append(f"cargo_tool_failure_rate {snapshot['tools']['failure_rate']:.6f}")
        return "\n".join(lines) + "\n"


METRICS = MetricsRegistry()


def record_model_metric(event: dict[str, Any]) -> None:
    METRICS.record_model_event(event)


def record_tool_metric(tool_name: str, status: str) -> None:
    METRICS.record_tool(tool_name, status)


async def observability_middleware(request: Request, call_next):
    supplied = request.headers.get("x-request-id", "").strip()
    request_id = supplied if _REQUEST_ID_PATTERN.fullmatch(supplied) else uuid.uuid4().hex
    started = time.perf_counter()
    request.state.request_id = request_id
    request_token = _REQUEST_ID.set(request_id)
    trace_token = _TRACE_ID.set("")
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        trace_id = getattr(request.state, "trace_id", "") or ""
        if trace_id:
            _TRACE_ID.set(trace_id)
            response.headers["X-Trace-Id"] = trace_id
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        duration = time.perf_counter() - started
        route = request.scope.get("route")
        path = getattr(route, "path", None) or "<unmatched>"
        METRICS.record_http(request.method, path, status, duration)
        logging.getLogger("cargo_agent_lc.request").info(
            "request_completed",
            extra={
                "event": "request_completed",
                "method": request.method,
                "path": path,
                "status": status,
                "duration_ms": round(duration * 1000, 3),
                "trace_id": _TRACE_ID.get(),
            },
        )
        _REQUEST_ID.reset(request_token)
        _TRACE_ID.reset(trace_token)
