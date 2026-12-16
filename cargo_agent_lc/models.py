"""领域模型与基础类型。这一层不依赖任何外部库，也不依赖 Agent。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Any, Callable


class Intent(str, Enum):
    QUERY_STOCK = "query_stock"
    INBOUND = "inbound"
    OUTBOUND = "outbound"
    TRANSFER = "transfer"
    STOCKTAKE = "stocktake"
    ALERT = "alert"
    KNOWLEDGE = "knowledge"
    UNKNOWN = "unknown"


class ToolKind(str, Enum):
    READ = "read"
    WRITE = "write"


class Decision(str, Enum):
    ALLOW = "allow"
    NEED_APPROVAL = "need_approval"
    REJECT = "reject"
    FORBIDDEN = "forbidden"


@dataclass(frozen=True)
class SkuInfo:
    sku: str
    name: str
    unit: str
    unit_price: float
    category: str
    aliases: tuple[str, ...] = ()

    def match_terms(self) -> tuple[str, ...]:
        return (self.name,) + tuple(self.aliases)


@dataclass
class StockLine:
    sku: str
    warehouse: str
    batch: str
    qty: int
    prod_date: date | None = None
    exp_date: date | None = None

    def days_to_expire(self, today: date | None = None) -> int | None:
        if self.exp_date is None:
            return None
        return (self.exp_date - (today or date.today())).days


@dataclass
class MoveRecord:
    move_id: str
    order_no: str
    kind: str
    sku: str
    batch: str
    from_wh: str
    to_wh: str
    qty: int
    operator: str
    at: str
    idem_key: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "move_id": self.move_id,
            "order_no": self.order_no,
            "kind": self.kind,
            "sku": self.sku,
            "batch": self.batch,
            "from": self.from_wh,
            "to": self.to_wh,
            "qty": self.qty,
            "operator": self.operator,
            "at": self.at,
        }


@dataclass
class ToolResult:
    tool: str
    ok: bool
    kind: str = ToolKind.READ.value
    data: Any = None
    error: str | None = None
    elapsed_ms: float = 0.0
    replayed: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "ok": self.ok,
            "kind": self.kind,
            "data": self.data,
            "error": self.error,
            "elapsed_ms": round(self.elapsed_ms, 2),
            "replayed": self.replayed,
        }


@dataclass
class RiskCheck:
    name: str
    passed: bool
    level: str  # info / warn / block
    detail: str


@dataclass
class RiskDecision:
    decision: Decision
    reasons: list[str] = field(default_factory=list)
    checks: list[RiskCheck] = field(default_factory=list)
    ticket_id: str | None = None

    @property
    def allowed(self) -> bool:
        return self.decision is Decision.ALLOW

    def as_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision.value,
            "reasons": self.reasons,
            "ticket_id": self.ticket_id,
            "checks": [
                {"name": c.name, "passed": c.passed, "level": c.level, "detail": c.detail}
                for c in self.checks
            ],
        }


@dataclass
class ParsedIntent:
    intent: Intent
    slots: dict[str, Any]
    missing: list[str] = field(default_factory=list)
    confidence: float = 0.5
    source: str = "rule"
    raw: str = ""
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "intent": self.intent.value,
            "slots": self.slots,
            "missing": self.missing,
            "confidence": round(self.confidence, 2),
            "source": self.source,
        }


@dataclass
class ToolSpec:
    name: str
    description: str
    kind: ToolKind
    params: dict[str, str]
    func: Callable[..., Any]
    requires_approval: bool = False


@dataclass(frozen=True)
class AuditEvent:
    """跨模块审计事件契约，保留原有 JSONL 扁平字段兼容性。"""

    ts: str
    event: str
    fields: dict[str, Any] = field(default_factory=dict)
    event_id: str = ""
    prev_hash: str = ""
    event_hash: str = ""

    def as_dict(self) -> dict[str, Any]:
        record = {"ts": self.ts, "event": self.event}
        if self.event_id:
            record["event_id"] = self.event_id
        record.update(self.fields)
        if self.prev_hash:
            record["prev_hash"] = self.prev_hash
        if self.event_hash:
            record["event_hash"] = self.event_hash
        return record

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "AuditEvent":
        reserved = {"ts", "event", "event_id", "prev_hash", "event_hash"}
        return cls(
            ts=str(value.get("ts") or ""),
            event=str(value.get("event") or "unknown"),
            fields={key: item for key, item in value.items() if key not in reserved},
            event_id=str(value.get("event_id") or ""),
            prev_hash=str(value.get("prev_hash") or ""),
            event_hash=str(value.get("event_hash") or ""),
        )
