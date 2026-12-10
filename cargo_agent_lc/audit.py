"""审计日志：每一次意图解析、闸门判定、工具调用、审批动作都要留痕。

生产上这里应写入只追加的存储（Kafka / OSS / 日志服务），并提供按 order_no、
session_id、ticket_id 三个维度的检索。
"""
from __future__ import annotations

import json
import threading
from collections import deque
from datetime import datetime
from pathlib import Path


class AuditLog:
    """审计日志。FastAPI 线程池会并发调用 write，tail 与文件追加都必须持锁。"""

    def __init__(self, path: str | Path | None = None, keep: int = 500):
        self.path = Path(path) if path else None
        self.tail: deque[dict] = deque(maxlen=keep)
        self._lock = threading.Lock()
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, event_type: str, **fields) -> dict:
        event = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "event": event_type,
            **fields,
        }
        with self._lock:
            self.tail.append(event)
            if self.path:
                try:
                    with self.path.open("a", encoding="utf-8") as fh:
                        fh.write(json.dumps(event, ensure_ascii=False) + "\n")
                except OSError:
                    pass
        return event

    def recent(self, limit: int = 20) -> list[dict]:
        if limit <= 0:
            return []
        with self._lock:
            if not self.path or not self.path.exists():
                return list(self.tail)[-limit:]
            try:
                events = deque(maxlen=limit)
                with self.path.open("rb") as fh:
                    fh.seek(0, 2)
                    size = fh.tell()
                    fh.seek(max(0, size - 1_000_000))
                    payload = fh.read()
                for raw_line in payload.splitlines():
                    try:
                        value = json.loads(raw_line.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        continue
                    if isinstance(value, dict):
                        events.append(value)
                return list(events)
            except OSError:
                return list(self.tail)[-limit:]
