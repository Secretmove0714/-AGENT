"""会话记忆：短期上下文 + 槽位补齐 + 幂等指纹。

分三层（本项目只实现前两层，第三层留给向量库）：
1. 会话态：当前意图、待补槽位、待审批工单。
2. 操作指纹：用于识别 5 分钟内的重复提交。
3. 长期偏好：常用仓库、惯用商品，落在向量库，此处预留接口。

线程安全：FastAPI 会把同步端点丢进线程池并发执行，get()/reset() 必须持锁。
内存上限：会话按 LRU 淘汰（默认 256 个），防止长期运行无限增长。
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field

# 允许直接运行本文件（在 IDE 里 Run 这个 .py）：补上包上下文，否则下面的相对导入会抛
# ImportError: attempted relative import with no known parent package
if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from . import config


@dataclass
class Session:
    session_id: str
    turns: int = 0
    last_intent: str | None = None
    last_slots: dict = field(default_factory=dict)
    pending: dict | None = None
    draft: dict | None = None
    pending_ticket: str | None = None
    fingerprints: dict[str, float] = field(default_factory=dict)
    history: list[dict] = field(default_factory=list)

    def touch(self, user_text: str, reply: str, intent: str) -> None:
        self.turns += 1
        self.last_intent = intent
        self.history.append({"turn": self.turns, "user": user_text, "agent": reply})
        self.history = self.history[-20:]


class SessionMemory:
    def __init__(self, max_sessions: int = config.SESSION_MAX_ENTRIES) -> None:
        self._sessions: OrderedDict[str, Session] = OrderedDict()
        self._lock = threading.Lock()
        self._max = max_sessions
        self.loader = None

    def get(self, session_id: str, *, refresh=False) -> Session:
        if self.loader:
            with self._lock:
                missing = session_id not in self._sessions
            if refresh or missing:
                data = self.loader(session_id)
                if data:
                    self.restore([data])
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                session = Session(session_id=session_id)
                self._sessions[session_id] = session
            else:
                self._sessions.move_to_end(session_id)  # LRU：最近使用沉底
            while len(self._sessions) > self._max:       # 淘汰最久未活跃会话
                self._sessions.popitem(last=False)
            return session

    def reset(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)

    # ------------------------------------------------------------------ 快照恢复
    def dump(self, session=None) -> list[dict]:
        """导出全部会话（供快照持久化）。"""
        with self._lock:
            return [
                {"session_id": s.session_id, "turns": s.turns,
                 "last_intent": s.last_intent, "last_slots": s.last_slots,
                 "draft": s.draft, "pending": s.pending, "pending_ticket": s.pending_ticket,
                 "fingerprints": dict(s.fingerprints), "history": list(s.history)}
                for s in ([session] if session is not None else self._sessions.values())
            ]

    def restore(self, items: list[dict]) -> int:
        """从快照恢复会话。返回恢复的会话数。"""
        n = 0
        with self._lock:
            for item in items or []:
                try:
                    session = Session(
                        session_id=str(item["session_id"]),
                        turns=int(item.get("turns", 0)),
                        last_intent=item.get("last_intent"),
                        last_slots=item.get("last_slots") or {},
                        pending=item.get("pending"),
                        draft=item.get("draft"),
                        pending_ticket=item.get("pending_ticket"),
                        fingerprints={k: float(v) for k, v in (item.get("fingerprints") or {}).items()},
                        history=list(item.get("history") or []),
                    )
                except (KeyError, TypeError, ValueError):
                    continue  # 单条损坏不拖垮整体
                self._sessions[session.session_id] = session
                n += 1
            while len(self._sessions) > self._max:  # 恢复同样受 LRU 上限约束
                self._sessions.popitem(last=False)
        return n

    @staticmethod
    def mark_fingerprint(session: Session, fingerprint: str) -> None:
        session.fingerprints[fingerprint] = time.time()
        if len(session.fingerprints) > 50:
            cutoff = time.time() - 3600
            session.fingerprints = {k: v for k, v in session.fingerprints.items() if v >= cutoff}

    def recent_fingerprint(self, session: Session, fingerprint: str, window_seconds: int) -> float | None:
        ts = session.fingerprints.get(fingerprint)
        if ts and time.time() - ts <= window_seconds:
            return ts
        return None
