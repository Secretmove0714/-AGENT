"""可靠审计日志：哈希链、分页检索、JSONL 回退和 PostgreSQL 后端接口。

设计边界
--------
- JSONL 保持原有扁平字段格式，追加 event_id / prev_hash / event_hash。
- 主存储写入失败不会被静默忽略：立即记录结构化错误、置为降级，并切换
  JSONL 回退文件；关键事件在回退也失败时抛出 AuditWriteError。
- 内存环形缓冲保留最近事件供 /audit 兼容接口和故障诊断使用。
- 查询与完整性校验由本模块统一完成，HTTP 层只负责权限过滤与分页参数。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
import uuid
from collections import deque
from contextlib import contextmanager
from datetime import date, datetime, time as datetime_time
from pathlib import Path
from typing import Any, Iterator

if __package__ in (None, ""):
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from .models import AuditEvent


GENESIS_HASH = "0" * 64
_LOGGER = logging.getLogger("cargo_agent_lc.audit")


class AuditWriteError(RuntimeError):
    """所有可用审计存储均写入失败，且事件被标记为关键。"""

    def __init__(self, event: dict[str, Any], errors: list[dict[str, Any]]):
        super().__init__("审计写入失败：" + "; ".join(
            f"{item.get('target')}={item.get('error_type')}" for item in errors
        ))
        self.event = event
        self.errors = errors


def compute_event_hash(record: dict[str, Any]) -> str:
    """对除 event_hash 之外的完整事件做规范化 SHA-256。"""
    material = {
        key: value
        for key, value in record.items()
        if key != "event_hash"
    }
    encoded = json.dumps(
        material,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def chain_event(
    event: dict[str, Any],
    prev_hash: str,
) -> dict[str, Any]:
    chained = {
        **event,
        "event_id": str(event.get("event_id") or uuid.uuid4().hex),
        "prev_hash": prev_hash or GENESIS_HASH,
    }
    chained["event_hash"] = compute_event_hash(chained)
    return chained


def _parse_datetime(value: Any, *, end_of_day: bool = False) -> float | None:
    if value is None or value == "":
        return None
    text = str(value).strip()
    try:
        if len(text) == 10:
            day = date.fromisoformat(text)
            point = datetime.combine(
                day,
                datetime_time.max if end_of_day else datetime_time.min,
            )
            return point.timestamp()
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.timestamp()
    except ValueError:
        return None


def _event_timestamp(event: dict[str, Any]) -> float:
    parsed = _parse_datetime(event.get("ts"))
    return parsed if parsed is not None else 0.0


def _canonical_key(event: dict[str, Any]) -> str:
    event_id = event.get("event_id")
    if event_id:
        return f"id:{event_id}"
    return "raw:" + hashlib.sha256(
        json.dumps(
            event, sort_keys=True, ensure_ascii=False, default=str
        ).encode("utf-8")
    ).hexdigest()


class _FileMutex:
    """跨进程文件互斥锁，防止多 Worker 同时追加破坏哈希链。"""

    def __init__(self, path: Path):
        self.path = path.with_name(path.name + ".lock")

    @contextmanager
    def hold(self) -> Iterator[None]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+b")
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0, os.SEEK_END)
                if handle.tell() == 0:
                    handle.write(b"0")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:  # pragma: no cover - CI Linux
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def _read_jsonl(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    events: list[dict[str, Any]] = []
    errors: list[str] = []
    if not path.is_file():
        return events, errors
    try:
        with path.open("rb") as handle:
            for line_no, raw_line in enumerate(handle, 1):
                if not raw_line.strip():
                    continue
                try:
                    value = json.loads(raw_line.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    errors.append(f"第 {line_no} 行无法解析：{type(exc).__name__}")
                    continue
                if isinstance(value, dict):
                    events.append(value)
                else:
                    errors.append(f"第 {line_no} 行不是 JSON 对象")
    except OSError as exc:
        errors.append(f"读取失败：{type(exc).__name__}: {exc}")
    return events, errors


def _last_hash(events: list[dict[str, Any]]) -> str:
    if not events:
        return GENESIS_HASH
    last = events[-1]
    return str(last.get("event_hash") or compute_event_hash(last))


def _append_jsonl(
    path: Path,
    event: dict[str, Any],
    critical: bool = False,
) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    mutex = _FileMutex(path)
    with mutex.hold():
        existing, _ = _read_jsonl(path)
        if event.get("event_id"):
            for record in reversed(existing):
                if record.get("event_id") == event["event_id"]:
                    return record
        chained = chain_event(event, _last_hash(existing))
        line = json.dumps(chained, ensure_ascii=False) + "\n"
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line)
            handle.flush()
            if critical:
                os.fsync(handle.fileno())
        return chained


def verify_jsonl_integrity(path: str | Path) -> dict[str, Any]:
    target = Path(path)
    events, parse_errors = _read_jsonl(target)
    errors = list(parse_errors)
    expected_prev = GENESIS_HASH
    legacy_events = 0
    for index, record in enumerate(events, 1):
        recorded_hash = record.get("event_hash")
        if not recorded_hash:
            legacy_events += 1
            expected_prev = compute_event_hash(record)
            continue
        prev_hash = str(record.get("prev_hash") or "")
        if prev_hash != expected_prev:
            errors.append(
                f"第 {index} 条事件前序哈希不匹配：期望 {expected_prev}，实际 {prev_hash}"
            )
        calculated = compute_event_hash(record)
        if calculated != recorded_hash:
            errors.append(f"第 {index} 条事件内容哈希不匹配")
        expected_prev = str(recorded_hash)
    return {
        "valid": not errors,
        "path": str(target),
        "events": len(events),
        "legacy_events": legacy_events,
        "head_hash": GENESIS_HASH,
        "tail_hash": expected_prev,
        "errors": errors[:100],
    }


class AuditLog:
    """审计门面。backend 可替换为 PostgreSQL；JSONL 作为兼容主/回退存储。"""

    def __init__(
        self,
        path: str | Path | None = None,
        keep: int = 500,
        *,
        fallback_path: str | Path | None = None,
        backend: Any = None,
    ):
        self.path = Path(path) if path else None
        self._explicit_fallback = Path(fallback_path) if fallback_path else None
        self.backend = backend
        self.tail: deque[dict[str, Any]] = deque(maxlen=keep)
        self._memory_outbox: deque[dict[str, Any]] = deque(maxlen=1000)
        self._lock = threading.Lock()
        self.degraded = False
        self.primary_degraded = False
        self.last_error: dict[str, Any] | None = None
        self.write_failures = 0
        self.fallback_writes = 0
        if self.path and not self.backend:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                self._mark_degraded("jsonl_init", exc, critical=False)
        if self.backend is not None:
            try:
                existing = self.backend.recent(500)
                self.tail.extend(existing[-self.tail.maxlen:])
            except Exception as exc:
                self._mark_degraded("backend_init", exc, critical=False)

    @property
    def fallback_path(self) -> Path | None:
        if self._explicit_fallback:
            return self._explicit_fallback
        configured = os.getenv("AUDIT_FALLBACK_PATH", "").strip()
        if configured:
            return Path(configured)
        if self.path:
            return self.path.with_name(self.path.stem + "-fallback.jsonl")
        return None

    @property
    def primary_description(self) -> str:
        if self.backend is not None:
            return f"postgres+{self.path or 'no-jsonl-fallback'}"
        return str(self.path) if self.path else "memory"

    def _mark_degraded(
        self,
        target: str,
        exc: BaseException,
        *,
        critical: bool,
    ) -> dict[str, Any]:
        error = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "event": "audit_write_failed",
            "target": target,
            "error_type": type(exc).__name__,
            "error": str(exc)[:500],
            "critical": bool(critical),
        }
        self.degraded = True
        if target != "fallback":
            self.primary_degraded = True
        self.last_error = error
        self.write_failures += 1
        _LOGGER.error(json.dumps(error, ensure_ascii=False))
        try:
            from .observability import METRICS

            METRICS.record_audit_failure(target, type(exc).__name__)
        except Exception:
            pass
        return error

    def write(
        self,
        event_type: str,
        *,
        critical: bool = False,
        **fields: Any,
    ) -> dict[str, Any]:
        event = AuditEvent(
            ts=datetime.now().isoformat(timespec="seconds"),
            event=event_type,
            fields=dict(fields),
        ).as_dict()
        # 保留请求上下文中的 request_id；日志库不反向依赖 HTTP 路由。
        try:
            from .observability import current_request_id

            request_id = current_request_id()
            if request_id and "request_id" not in event:
                event["request_id"] = request_id
        except Exception:
            pass

        errors: list[dict[str, Any]] = []
        stored: dict[str, Any] | None = None

        if self.path is None and self.backend is None:
            chained = chain_event(event, GENESIS_HASH)
            with self._lock:
                self.tail.append(chained)
            return chained

        with self._lock:
            self.tail.append(event)

        if self.backend is not None and not self.primary_degraded:
            try:
                stored = self.backend.append(event)
            except Exception as exc:
                errors.append(self._mark_degraded("postgres", exc, critical=critical))
                if self.path is not None:
                    try:
                        stored = _append_jsonl(self.path, event, critical=critical)
                    except Exception as file_exc:
                        errors.append(self._mark_degraded(
                            "jsonl", file_exc, critical=critical
                        ))
        elif self.backend is None and self.path is not None and not self.primary_degraded:
            try:
                stored = _append_jsonl(self.path, event, critical=critical)
            except Exception as exc:
                errors.append(self._mark_degraded("jsonl", exc, critical=critical))

        fallback = self.fallback_path
        if (
            stored is None
            and self.primary_degraded
            and fallback is not None
            and fallback != self.path
        ):
            try:
                stored = _append_jsonl(fallback, event, critical=critical)
                with self._lock:
                    self.fallback_writes += 1
                _LOGGER.warning(json.dumps({
                    "event": "audit_fallback_used",
                    "path": str(fallback),
                    "original_event": event_type,
                }, ensure_ascii=False))
            except Exception as exc:
                errors.append(self._mark_degraded(
                    "fallback", exc, critical=critical
                ))

        if stored is None:
            with self._lock:
                self._memory_outbox.append(event)
            if critical:
                raise AuditWriteError(event, errors)
            if not errors:
                error = {
                    "event": "audit_write_failed",
                    "target": "fallback",
                    "error_type": "Unavailable",
                    "error": "主存储处于降级状态且没有 JSONL 回退目标",
                    "critical": False,
                }
                self.last_error = error
                _LOGGER.error(json.dumps(error, ensure_ascii=False))
        return stored if stored is not None else event

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        """按时间正序返回最近 limit 条事件，兼容原有 /audit 的 reversed 用法。"""
        if limit <= 0:
            return []
        if self.backend is not None and not self.primary_degraded:
            try:
                return self.backend.recent(limit)
            except Exception as exc:
                self._mark_degraded("postgres_read", exc, critical=False)
        events = self._all_events()
        return events[-limit:]

    def _all_events(self) -> list[dict[str, Any]]:
        if self.path is None and self.backend is None:
            with self._lock:
                return list(self.tail)
        sources: list[list[dict[str, Any]]] = []
        if self.backend is not None and not self.primary_degraded:
            try:
                sources.append(self.backend.all_events())
            except Exception as exc:
                self._mark_degraded("postgres_read", exc, critical=False)
        if self.path is not None:
            events, _ = _read_jsonl(self.path)
            sources.append(events)
        fallback = self.fallback_path
        if fallback is not None and fallback != self.path:
            events, _ = _read_jsonl(fallback)
            sources.append(events)
        with self._lock:
            sources.append(list(self._memory_outbox))
        merged: dict[str, dict[str, Any]] = {}
        for source in sources:
            for event in source:
                merged[_canonical_key(event)] = event
        return sorted(merged.values(), key=_event_timestamp)

    def query(
        self,
        *,
        start: str | None = None,
        end: str | None = None,
        user: str | None = None,
        event: str | None = None,
        session: str | None = None,
        ticket: str | None = None,
        order: str | None = None,
        warehouse: str | None = None,
        status: str | None = None,
        q: str | None = None,
        page: int = 1,
        page_size: int = 50,
        newest_first: bool = True,
    ) -> dict[str, Any]:
        page = max(1, int(page))
        page_size = max(1, min(int(page_size), 500))
        start_ts = _parse_datetime(start)
        end_ts = _parse_datetime(end, end_of_day=True) if len(str(end or "")) == 10 else _parse_datetime(end)
        query_text = (q or "").strip().lower()
        events = self._all_events()
        filtered: list[dict[str, Any]] = []
        for item in events:
            if start_ts is not None and _event_timestamp(item) < start_ts:
                continue
            if end_ts is not None and _event_timestamp(item) > end_ts:
                continue
            if event and item.get("event") != event:
                continue
            if session and str(item.get("session") or "") != session:
                continue
            if ticket and str(item.get("ticket") or "") != ticket:
                continue
            if order and str(item.get("order") or "") != order:
                continue
            if status and str(item.get("status") or "") != status:
                continue
            if warehouse:
                values = item.get("warehouses")
                value_match = (
                    isinstance(values, list) and warehouse in values
                ) or item.get("warehouse") == warehouse
                if not value_match:
                    continue
            if user:
                user_values = {
                    str(item.get(field) or "")
                    for field in ("user_id", "operator_id", "operator", "approver")
                }
                if user not in user_values:
                    continue
            if query_text:
                haystack = json.dumps(
                    item, ensure_ascii=False, sort_keys=True, default=str
                ).lower()
                if query_text not in haystack:
                    continue
            filtered.append(item)
        if newest_first:
            filtered.reverse()
        total = len(filtered)
        offset = (page - 1) * page_size
        items = filtered[offset:offset + page_size]
        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "pages": (total + page_size - 1) // page_size if total else 0,
        }

    def verify_integrity(self) -> dict[str, Any]:
        if self.backend is not None and not self.primary_degraded:
            try:
                return self.backend.verify_integrity()
            except Exception as exc:
                self._mark_degraded("postgres_verify", exc, critical=False)
        if self.primary_degraded:
            reports: list[dict[str, Any]] = []
            fallback = self.fallback_path
            if self.path is not None and self.path.is_file():
                reports.append(verify_jsonl_integrity(self.path))
            if fallback is not None and fallback != self.path and fallback.is_file():
                reports.append(verify_jsonl_integrity(fallback))
            if reports:
                return {
                    "valid": all(report["valid"] for report in reports),
                    "path": self.path or "degraded",
                    "events": sum(report["events"] for report in reports),
                    "legacy_events": sum(
                        report["legacy_events"] for report in reports
                    ),
                    "errors": [
                        error
                        for report in reports
                        for error in report.get("errors", [])
                    ][:100],
                    "stores": reports,
                }
        if self.path is None:
            with self._lock:
                event_count = len(self.tail)
            return {
                "valid": not self.degraded,
                "path": "memory",
                "events": event_count,
                "legacy_events": 0,
                "errors": [self.last_error] if self.last_error else [],
            }
        return verify_jsonl_integrity(self.path)

    def health(self) -> dict[str, Any]:
        return {
            "ok": not self.degraded,
            "degraded": self.degraded,
            "primary": self.primary_description,
            "fallback": str(self.fallback_path) if self.fallback_path else None,
            "last_error": self.last_error,
            "write_failures": self.write_failures,
            "fallback_writes": self.fallback_writes,
            "memory_outbox": len(self._memory_outbox),
        }

    def check_writable(self) -> dict[str, Any]:
        """就绪探针：验证当前目标可写，但不污染审计事件内容。"""
        if self.backend is not None and not self.primary_degraded:
            try:
                self.backend.ping()
                return {"ok": True, "target": "postgres"}
            except Exception as exc:
                self._mark_degraded("postgres_probe", exc, critical=False)
        target = self.fallback_path if self.primary_degraded else self.path
        if target is None:
            return {"ok": not self.degraded, "target": "memory"}
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                prefix=".audit-ready-",
                dir=str(target.parent),
                delete=True,
            ) as probe:
                probe.write(b"probe\n")
                probe.flush()
                os.fsync(probe.fileno())
            return {"ok": True, "target": str(target)}
        except OSError as exc:
            error = self._mark_degraded("readiness_probe", exc, critical=False)
            return {"ok": False, "target": str(target), "error": error}
