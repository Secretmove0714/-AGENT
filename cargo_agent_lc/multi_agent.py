"""多 Agent 编排与边界控制。

架构：
    OrchestratorAgent
      ├─ InventoryQueryAgent    只读
      ├─ WarehouseOperationsAgent  仅生成写入提案
      ├─ InventoryControlAgent     仅生成盘点提案
      ├─ RiskControlAgent          确定性风险判断与审批建单
      └─ ExecutionService          唯一库存写入执行者

模型只用于理解长尾指令和补全参数。库存事实来自工具，风险结论来自 RiskGate，
库存变更只能通过 ExecutionService 调用原有受控工具完成。
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from langchain_core.tools import tool
from pydantic import BaseModel, Field

# 允许直接运行本文件（在 IDE 里 Run 这个 .py）：补上包上下文，否则相对导入会失败。
if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from . import config
from .audit import AuditLog
from .authorization import (
    ApproverAssignmentError,
    prepare_ticket_assignment,
    required_warehouses,
    warehouse_allowed,
)
from .budget import BudgetExceeded, RequestBudget
from .knowledge import KnowledgeBase
from .memory import Session, SessionMemory
from .models import Decision, Intent, ParsedIntent, RiskDecision
from .risk import RiskGate
from .store import Store
from .tools import (
    TOOL_BY_INTENT,
    AlertInput,
    InboundInput,
    OutboundInput,
    QueryStockInput,
    ToolContext,
    TransferInput,
    _json,
    _norm_wh,
)

ToolInvoker = Callable[[ToolContext, Intent, dict], dict]
_SCOPE_UNSET = object()


class ProposedStocktakeInput(BaseModel):
    warehouse: str = Field(description="盘点仓，WH-A / WH-B / WH-C")
    sku: str = Field(description="SKU 编码或商品名")
    counted_qty: int = Field(ge=0, description="实盘数量")


AGENT_REGISTRY: dict[str, dict[str, Any]] = {
    "orchestrator_agent": {
        "role": "识别意图、补槽、选择专业 Agent、限制转交次数并汇总结果",
        "allowed_tools": [],
        "can_write": False,
        "can_approve": False,
    },
    "inventory_query_agent": {
        "role": "查询库存批次、效期、临期和低库存风险",
        "allowed_tools": ["query_stock", "stock_alert"],
        "can_write": False,
        "can_approve": False,
    },
    "knowledge_agent": {
        "role": "检索本地仓储制度、流程、审批规则和操作说明，并返回文档来源",
        "allowed_tools": ["search_knowledge"],
        "can_write": False,
        "can_approve": False,
    },
    "warehouse_operations_agent": {
        "role": "生成入库、出库和调拨的结构化操作提案",
        "allowed_tools": ["create_transfer", "create_outbound", "create_inbound"],
        "can_write": False,
        "can_approve": False,
    },
    "inventory_control_agent": {
        "role": "生成盘点清单和盘点调整提案",
        "allowed_tools": ["run_stocktake"],
        "can_write": False,
        "can_approve": False,
    },
    "risk_control_agent": {
        "role": "确定性校验库存、配额、金额、仓库和品类，并创建审批工单",
        "allowed_tools": [],
        "can_write": False,
        "can_approve": False,
    },
    "execution_service": {
        "role": "唯一允许执行库存写入并进行回读校验的服务",
        "allowed_tools": [
            "create_transfer", "create_outbound", "create_inbound", "run_stocktake"
        ],
        "can_write": True,
        "can_approve": False,
    },
}

READ_ROUTES = {
    Intent.QUERY_STOCK: "inventory_query_agent",
    Intent.ALERT: "inventory_query_agent",
}
WRITE_ROUTES = {
    Intent.TRANSFER: "warehouse_operations_agent",
    Intent.OUTBOUND: "warehouse_operations_agent",
    Intent.INBOUND: "warehouse_operations_agent",
    Intent.STOCKTAKE: "inventory_control_agent",
}
KNOWLEDGE_ROUTE = {Intent.KNOWLEDGE: "knowledge_agent"}


@dataclass(frozen=True)
class ActionProposal:
    proposal_id: str
    trace_id: str
    intent: Intent
    slots: dict
    requested_by: str
    session_id: str
    role: str
    operator: str
    agent: str
    warehouses: tuple[str, ...] | None = None

    def as_dict(self) -> dict:
        return {
            "proposal_id": self.proposal_id,
            "trace_id": self.trace_id,
            "intent": self.intent.value,
            "slots": self.slots,
            "requested_by": self.requested_by,
            "session_id": self.session_id,
            "role": self.role,
            "operator": self.operator,
            "agent": self.agent,
            "warehouses": list(self.warehouses) if self.warehouses is not None else None,
        }


@dataclass(frozen=True)
class ApprovedProposal:
    proposal: ActionProposal
    decision: RiskDecision


@dataclass
class MultiAgentOutcome:
    payload: dict
    path: str
    trace: list[dict] = field(default_factory=list)
    agents: list[str] = field(default_factory=list)


class TraceRecorder:
    MAX_EVENTS = 8

    def __init__(self, audit: AuditLog, budget: RequestBudget | None = None):
        self.audit = audit
        self.budget = budget
        self.trace_id = f"T{uuid.uuid4().hex[:12].upper()}"
        self.events: list[dict] = []

    def add(self, agent: str, action: str, status: str,
            *, from_agent: str | None = None, detail: str = "") -> None:
        if self.budget is not None:
            try:
                self.budget.record_agent_event()
                if action == "handoff" or action.endswith("_handoff"):
                    self.budget.record_handoff(from_agent or "system", agent)
            except BudgetExceeded as exc:
                self.audit.write(
                    "agent_budget_exceeded",
                    trace_id=self.trace_id,
                    kind=exc.kind,
                    detail=str(exc),
                )
                raise
        if len(self.events) >= self.MAX_EVENTS:
            self.audit.write(
                "agent_budget_exceeded",
                trace_id=self.trace_id,
                limit=self.MAX_EVENTS,
            )
            raise RuntimeError("Agent 调用预算已耗尽，请求已终止")
        event = {
            "seq": len(self.events) + 1,
            "trace_id": self.trace_id,
            "at": datetime.now().isoformat(timespec="seconds"),
            "from": from_agent,
            "agent": agent,
            "action": action,
            "status": status,
            "detail": detail,
        }
        self.events.append(event)
        self.audit.write("agent_trace", **event)


class InventoryQueryAgent:
    name = "inventory_query_agent"
    allowed_intents = frozenset(READ_ROUTES)

    def execute(self, intent: Intent, slots: dict, ctx: ToolContext,
                invoke: ToolInvoker) -> dict:
        if intent not in self.allowed_intents:
            raise PermissionError(f"{self.name} 不允许处理 {intent.value}")
        return invoke(ctx, intent, slots)


class InventoryKnowledgeAgent:
    name = "knowledge_agent"

    def execute(self, query: str, top_k: int, ctx: ToolContext,
                invoke: ToolInvoker) -> dict:
        return invoke(ctx, Intent.KNOWLEDGE, {
            "query": query,
            "top_k": max(1, min(int(top_k), 8)),
        })


class _ProposalAgent:
    name = ""
    allowed_intents: frozenset[Intent] = frozenset()

    def propose(self, parsed: ParsedIntent, session: Session, operator: str,
                role: str, trace_id: str,
                allowed_warehouses: tuple[str, ...] | None = None) -> ActionProposal:
        if parsed.intent not in self.allowed_intents:
            raise PermissionError(f"{self.name} 不允许处理 {parsed.intent.value}")
        if parsed.missing:
            raise ValueError("缺少必要参数：" + "、".join(parsed.missing))
        return ActionProposal(
            proposal_id=f"P{uuid.uuid4().hex[:10].upper()}",
            trace_id=trace_id,
            intent=parsed.intent,
            slots=dict(parsed.slots),
            requested_by=session.session_id,
            session_id=session.session_id,
            role=role,
            operator=operator,
            agent=self.name,
            warehouses=allowed_warehouses,
        )


class WarehouseOperationsAgent(_ProposalAgent):
    name = "warehouse_operations_agent"
    allowed_intents = frozenset({
        Intent.TRANSFER, Intent.OUTBOUND, Intent.INBOUND,
    })


class InventoryControlAgent(_ProposalAgent):
    name = "inventory_control_agent"
    allowed_intents = frozenset({Intent.STOCKTAKE})


class RiskControlAgent:
    name = "risk_control_agent"

    def __init__(self, store: Store, gate: RiskGate, audit: AuditLog):
        self.store = store
        self.gate = gate
        self.audit = audit

    def approve(self, proposal: ActionProposal, session: Session,
                *, raw: str = "",
                allowed_warehouses: tuple[str, ...] | None | object = _SCOPE_UNSET,
                requested_approver: dict | None = None,
                ) -> tuple[RiskDecision, ApprovedProposal | None]:
        parsed = ParsedIntent(intent=proposal.intent, slots=dict(proposal.slots))
        scope = (
            proposal.warehouses
            if allowed_warehouses is _SCOPE_UNSET
            else allowed_warehouses
        )
        decision = self.gate.precheck(parsed, proposal.role, scope)
        warehouses = list(required_warehouses(proposal.intent, proposal.slots))
        self.audit.write(
            "risk",
            session=proposal.session_id,
            trace_id=proposal.trace_id,
            proposal_id=proposal.proposal_id,
            agent=self.name,
            decision=decision.as_dict(),
            warehouses=warehouses,
        )

        if decision.decision is Decision.NEED_APPROVAL:
            try:
                assignment = prepare_ticket_assignment(
                    requested_approver,
                    proposal.intent,
                    proposal.slots,
                )
            except ApproverAssignmentError as exc:
                self.audit.write(
                    "approval_assignee_rejected",
                    critical=True,
                    session=proposal.session_id,
                    trace_id=proposal.trace_id,
                    proposal_id=proposal.proposal_id,
                    operator=proposal.operator,
                    reason=str(exc),
                )
                decision = RiskDecision(
                    decision=Decision.FORBIDDEN,
                    reasons=[str(exc)],
                    checks=decision.checks,
                )
                return decision, None
            ticket_id = self.store.create_ticket(
                {
                    "intent": proposal.intent.value,
                    "slots": dict(proposal.slots),
                    "role": proposal.role,
                    "operator": proposal.operator,
                    "session_id": proposal.session_id,
                    "reasons": decision.reasons,
                    "tool": TOOL_BY_INTENT[proposal.intent],
                    "raw": raw,
                    "trace_id": proposal.trace_id,
                    "proposal_id": proposal.proposal_id,
                    "requested_by_agent": proposal.agent,
                },
                assignment=assignment,
            )
            decision.ticket_id = ticket_id
            session.pending_ticket = ticket_id
            self.audit.write(
                "approval_required",
                critical=True,
                session=proposal.session_id,
                trace_id=proposal.trace_id,
                proposal_id=proposal.proposal_id,
                ticket=ticket_id,
                reasons=decision.reasons,
                warehouses=warehouses,
            )
            if assignment["assignment_mode"] == "designated":
                self.audit.write(
                    "approval_assignee_selected",
                    critical=True,
                    session=proposal.session_id,
                    ticket=ticket_id,
                    operator=proposal.operator,
                    assigned_approver_id=assignment["assigned_approver_id"],
                    assigned_approver_name=assignment["assigned_approver_name"],
                    warehouses=warehouses,
                )

        if decision.decision is Decision.ALLOW:
            return decision, ApprovedProposal(proposal=proposal, decision=decision)
        return decision, None

    def recheck_approved_ticket(
            self, proposal: ActionProposal,
            allowed_warehouses: tuple[str, ...] | None | object = _SCOPE_UNSET,
    ) -> tuple[RiskDecision, ApprovedProposal | None]:
        """人工审批后按最高配额再次核验，但不重复创建工单。"""
        scope = (
            proposal.warehouses
            if allowed_warehouses is _SCOPE_UNSET
            else allowed_warehouses
        )
        decision = self.gate.precheck(
            ParsedIntent(intent=proposal.intent, slots=dict(proposal.slots)),
            "admin",
            scope,
        )
        self.audit.write(
            "approval_recheck",
            critical=True,
            session=proposal.session_id,
            trace_id=proposal.trace_id,
            proposal_id=proposal.proposal_id,
            agent=self.name,
            decision=decision.as_dict(),
            warehouses=list(required_warehouses(proposal.intent, proposal.slots)),
        )
        if decision.decision is Decision.ALLOW:
            return decision, ApprovedProposal(proposal=proposal, decision=decision)
        return decision, None


class ExecutionService:
    name = "execution_service"
    allowed_intents = frozenset(WRITE_ROUTES)

    def execute(self, approved: ApprovedProposal, ctx: ToolContext,
                invoke: ToolInvoker) -> dict:
        proposal = approved.proposal
        if proposal.intent not in self.allowed_intents:
            raise PermissionError(f"{self.name} 不允许执行 {proposal.intent.value}")
        if approved.decision.decision is not Decision.ALLOW:
            raise PermissionError("未获风险控制 Agent 放行")
        return invoke(ctx, proposal.intent, proposal.slots)


class MultiAgentOrchestrator:
    def __init__(self, store: Store, gate: RiskGate, memory: SessionMemory,
                 audit: AuditLog, knowledge: KnowledgeBase):
        self.store = store
        self.memory = memory
        self.audit = audit
        self.query_agent = InventoryQueryAgent()
        self.knowledge_agent = InventoryKnowledgeAgent()
        self.warehouse_agent = WarehouseOperationsAgent()
        self.inventory_agent = InventoryControlAgent()
        self.risk_agent = RiskControlAgent(store, gate, audit)
        self.executor = ExecutionService()

    @staticmethod
    def agent_catalog() -> dict[str, dict[str, Any]]:
        return AGENT_REGISTRY

    def _proposal_agent(self, intent: Intent) -> _ProposalAgent:
        if intent in self.warehouse_agent.allowed_intents:
            return self.warehouse_agent
        if intent in self.inventory_agent.allowed_intents:
            return self.inventory_agent
        raise PermissionError(f"没有可处理 {intent.value} 的写入 Agent")

    def run_parsed(self, parsed: ParsedIntent, session: Session, text: str,
                   operator: str, role: str, ctx: ToolContext,
                   invoke: ToolInvoker) -> MultiAgentOutcome:
        trace = TraceRecorder(self.audit, ctx.budget)
        trace.add("orchestrator_agent", "request_received", "ok",
                  from_agent="user", detail=f"intent={parsed.intent.value}")

        if parsed.intent in READ_ROUTES:
            agent = READ_ROUTES[parsed.intent]
            trace.add(agent, "handoff", "ok", from_agent="orchestrator_agent",
                      detail=parsed.intent.value)
            payload = self.query_agent.execute(parsed.intent, parsed.slots, ctx, invoke)
            trace.add(agent, "read_completed", payload.get("status", "error"),
                      from_agent="orchestrator_agent")
            return MultiAgentOutcome(payload, "multi_rule", trace.events,
                                     ["orchestrator_agent", agent])

        if parsed.intent is Intent.KNOWLEDGE:
            trace.add("knowledge_agent", "handoff", "ok",
                      from_agent="orchestrator_agent", detail="search_knowledge")
            payload = self.knowledge_agent.execute(
                str(parsed.slots.get("query") or text),
                int(parsed.slots.get("top_k", 3)),
                ctx,
                invoke,
            )
            trace.add("knowledge_agent", "retrieval_completed",
                      payload.get("status", "error"),
                      from_agent="orchestrator_agent",
                      detail=f"sources={','.join(payload.get('data', {}).get('sources', []))}")
            return MultiAgentOutcome(
                payload, "multi_rule", trace.events,
                ["orchestrator_agent", "knowledge_agent"],
            )

        if parsed.intent is Intent.STOCKTAKE and parsed.slots.get("counted_qty") is None:
            trace.add("inventory_control_agent", "handoff", "ok",
                      from_agent="orchestrator_agent", detail="book_list")
            payload = invoke(ctx, Intent.STOCKTAKE, parsed.slots)
            trace.add("inventory_control_agent", "book_list_completed",
                      payload.get("status", "error"), from_agent="orchestrator_agent")
            return MultiAgentOutcome(
                payload, "multi_rule", trace.events,
                ["orchestrator_agent", "inventory_control_agent"],
            )

        if parsed.intent not in WRITE_ROUTES:
            raise ValueError(f"不支持的意图：{parsed.intent.value}")

        proposal_agent = self._proposal_agent(parsed.intent)
        trace.add(proposal_agent.name, "handoff", "ok",
                  from_agent="orchestrator_agent", detail=parsed.intent.value)
        proposal = proposal_agent.propose(
            parsed, session, operator, role, trace.trace_id,
            allowed_warehouses=ctx.warehouses,
        )
        trace.add(proposal_agent.name, "proposal_created", "ok",
                  from_agent="orchestrator_agent", detail=proposal.proposal_id)
        return self.run_proposal(
            proposal, session, ctx, invoke, trace,
            path_source="multi_rule",
            agents=["orchestrator_agent", proposal_agent.name],
            raw=text,
        )

    def run_proposal(self, proposal, session, ctx, invoke, *args, **kwargs):
        from .services.duplicates import run_checked

        def execute():
            return self._dispatch_proposal(proposal, session, ctx, invoke, *args, **kwargs)

        blocked = run_checked(ctx, proposal, execute, kwargs.get("raw", ""))
        if isinstance(blocked, dict):
            return MultiAgentOutcome(blocked, "multi_rule", [], [proposal.agent])
        return blocked

    def _dispatch_proposal(self, proposal: ActionProposal, session: Session,
                     ctx: ToolContext, invoke: ToolInvoker,
                     trace: TraceRecorder | None = None, *,
                     path_source: str = "multi_rule",
                     agents: list[str] | None = None,
                     raw: str = "") -> MultiAgentOutcome:
        trace = trace or TraceRecorder(self.audit, ctx.budget)
        agents = list(agents or ["orchestrator_agent", proposal.agent])
        trace.add("risk_control_agent", "handoff", "ok",
                  from_agent=proposal.agent, detail=proposal.proposal_id)
        decision, approved = self.risk_agent.approve(
            proposal, session, raw=raw,
            allowed_warehouses=ctx.warehouses,
            requested_approver=ctx.requested_approver,
        )
        agents.append("risk_control_agent")
        trace.add("risk_control_agent", "decision", decision.decision.value,
                  detail="; ".join(decision.reasons))

        if decision.decision in {Decision.REJECT, Decision.FORBIDDEN}:
            payload = {
                "tool": TOOL_BY_INTENT[proposal.intent],
                "intent": proposal.intent.value,
                "slots": proposal.slots,
                "status": (
                    "forbidden"
                    if decision.decision is Decision.FORBIDDEN
                    else "blocked"
                ),
                "reasons": decision.reasons,
                "risk": decision.as_dict(),
                "trace_id": trace.trace_id,
            }
            return MultiAgentOutcome(payload, path_source, trace.events, agents)

        if decision.decision is Decision.NEED_APPROVAL:
            payload = {
                "tool": TOOL_BY_INTENT[proposal.intent],
                "intent": proposal.intent.value,
                "slots": proposal.slots,
                "status": "need_approval",
                "ticket_id": decision.ticket_id,
                "reasons": decision.reasons,
                "risk": decision.as_dict(),
                "assignment_mode": (
                    "designated" if ctx.requested_approver else "any"
                ),
                "assigned_approver_id": (
                    ctx.requested_approver or {}
                ).get("user_id"),
                "assigned_approver_name": (
                    ctx.requested_approver or {}
                ).get("nickname"),
                "trace_id": trace.trace_id,
            }
            return MultiAgentOutcome(payload, path_source, trace.events, agents)

        assert approved is not None
        trace.add("execution_service", "handoff", "ok",
                  from_agent="risk_control_agent", detail=proposal.proposal_id)
        agents.append("execution_service")
        payload = self.executor.execute(approved, ctx, invoke)
        payload["trace_id"] = trace.trace_id
        trace.add("execution_service", "execution_completed",
                  payload.get("status", "error"), from_agent="risk_control_agent")
        return MultiAgentOutcome(payload, path_source, trace.events, agents)

    def run_model_resolution(self, parsed: ParsedIntent, payload: dict,
                             session: Session, operator: str, role: str,
                             ctx: ToolContext, invoke: ToolInvoker,
                             *, raw: str = "") -> MultiAgentOutcome:
        trace = TraceRecorder(self.audit, ctx.budget)
        trace.add("orchestrator_agent", "model_resolution", "ok",
                  from_agent="user", detail=f"model_payload={payload.get('status')}")

        intent = Intent(payload.get("intent", parsed.intent.value))
        slots = dict(payload.get("slots") or {})
        if payload.get("status") == "proposed":
            proposal = ActionProposal(
                proposal_id=f"P{uuid.uuid4().hex[:10].upper()}",
                trace_id=trace.trace_id,
                intent=intent,
                slots=slots,
                requested_by=session.session_id,
                session_id=session.session_id,
                role=role,
                operator=operator,
                agent=self._proposal_agent(intent).name,
                warehouses=ctx.warehouses,
            )
            trace.add(proposal.agent, "proposal_created", "ok",
                      from_agent="orchestrator_agent", detail=proposal.proposal_id)
            return self.run_proposal(
                proposal, session, ctx, invoke, trace,
                path_source="multi_model",
                agents=["orchestrator_agent", proposal.agent],
                raw=raw,
            )

        if intent in READ_ROUTES:
            agent = READ_ROUTES[intent]
            trace.add(agent, "handoff", "ok", from_agent="orchestrator_agent")
            return MultiAgentOutcome(payload, "multi_model", trace.events,
                                     ["orchestrator_agent", agent])
        if intent is Intent.KNOWLEDGE:
            trace.add("knowledge_agent", "handoff", "ok",
                      from_agent="orchestrator_agent", detail="search_knowledge")
            return MultiAgentOutcome(
                payload, "multi_model", trace.events,
                ["orchestrator_agent", "knowledge_agent"],
            )
        return MultiAgentOutcome(payload, "multi_model", trace.events,
                                 ["orchestrator_agent"])

    def execute_approved_ticket(
            self, ticket_id: str, intent: Intent, slots: dict,
            session: Session, operator: str, approver: str, role: str,
            ctx: ToolContext, invoke: ToolInvoker, *,
            requested_by_agent: str = "") -> MultiAgentOutcome:
        trace = TraceRecorder(self.audit, ctx.budget)
        proposal_agent = requested_by_agent or self._proposal_agent(intent).name
        proposal = ActionProposal(
            proposal_id=f"P{uuid.uuid4().hex[:10].upper()}",
            trace_id=trace.trace_id,
            intent=intent,
            slots=dict(slots),
            requested_by=session.session_id,
            session_id=session.session_id,
            role=role,
            operator=operator,
            agent=proposal_agent,
            warehouses=ctx.warehouses,
        )
        agents = ["orchestrator_agent", proposal_agent]
        trace.add("orchestrator_agent", "approval_received", "ok",
                  from_agent="human_approver",
                  detail=f"ticket={ticket_id}; approver={approver}")
        trace.add("risk_control_agent", "approval_recheck", "started",
                  from_agent="orchestrator_agent", detail=proposal.proposal_id)
        agents.append("risk_control_agent")
        decision, approved = self.risk_agent.recheck_approved_ticket(
            proposal, allowed_warehouses=ctx.warehouses
        )
        trace.add("risk_control_agent", "approval_recheck",
                  decision.decision.value, detail="; ".join(decision.reasons))
        if approved is None:
            payload = {
                "tool": TOOL_BY_INTENT[intent],
                "intent": intent.value,
                "slots": slots,
                "status": (
                    "forbidden"
                    if decision.decision is Decision.FORBIDDEN
                    else "blocked"
                ),
                "reasons": decision.reasons,
                "risk": decision.as_dict(),
                "ticket_id": ticket_id,
                "trace_id": trace.trace_id,
            }
            return MultiAgentOutcome(payload, "multi_approval", trace.events, agents)

        trace.add("execution_service", "approval_handoff", "ok",
                  from_agent="risk_control_agent", detail=ticket_id)
        agents.append("execution_service")
        payload = self.executor.execute(approved, ctx, invoke)
        payload["trace_id"] = trace.trace_id
        trace.add("execution_service", "approval_execution_completed",
                  payload.get("status", "error"), from_agent="risk_control_agent")
        return MultiAgentOutcome(payload, "multi_approval", trace.events, agents)


def _resolve_sku(store: Store, value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text.upper() in store.catalog:
        return text.upper()
    return store.find_sku(text)


def build_resolution_tools(ctx: ToolContext):
    """模型只能读取库存或生成写提案，不能直接执行写操作。"""
    store = ctx.store

    def charge_tool(tool_name: str) -> str | None:
        if ctx.budget is None:
            return None
        try:
            ctx.budget.record_tool_call(tool_name)
        except BudgetExceeded as exc:
            return _json({
                "tool": tool_name,
                "status": "error",
                "message": str(exc),
            })
        return None

    class KnowledgeSearchInput(BaseModel):
        query: str = Field(min_length=1, max_length=500,
                           description="要查询的制度、流程、规则或操作问题")
        top_k: int = Field(default=3, ge=1, le=8,
                           description="返回的知识片段数量")

    @tool("search_knowledge",
          description="检索本地仓储制度、操作流程、审批规则和使用说明，返回带来源的知识片段。只读操作。",
          args_schema=KnowledgeSearchInput)
    def search_knowledge(query: str, top_k: int = 3) -> str:
        exceeded = charge_tool("search_knowledge")
        if exceeded:
            return exceeded
        if ctx.knowledge is None:
            return _json({"tool": "search_knowledge", "intent": Intent.KNOWLEDGE.value,
                          "status": "error", "message": "知识库未配置"})
        return _json(ctx.knowledge.retrieval_payload(query, top_k))

    @tool("create_transfer",
          description="生成跨仓调拨提案，不执行库存变更。传入商品、调出仓、调入仓和数量。",
          args_schema=TransferInput)
    def propose_transfer(sku: str, from_wh: str, to_wh: str, qty: int,
                         batch: str | None = None) -> str:
        exceeded = charge_tool("create_transfer")
        if exceeded:
            return exceeded
        slots = {"sku": _resolve_sku(store, sku), "from_wh": _norm_wh(from_wh),
                 "to_wh": _norm_wh(to_wh), "qty": int(qty), "batch": batch}
        if not slots["sku"]:
            return _json({"tool": "create_transfer", "intent": Intent.TRANSFER.value,
                          "slots": slots, "status": "error",
                          "message": f"无法识别商品：{sku}"})
        return _json({"tool": "create_transfer", "intent": Intent.TRANSFER.value,
                      "slots": slots, "status": "proposed"})

    @tool("create_outbound",
          description="生成出库提案，不执行库存变更。传入商品、仓库和数量。",
          args_schema=OutboundInput)
    def propose_outbound(sku: str, warehouse: str, qty: int,
                         batch: str | None = None) -> str:
        exceeded = charge_tool("create_outbound")
        if exceeded:
            return exceeded
        slots = {"sku": _resolve_sku(store, sku), "warehouse": _norm_wh(warehouse),
                 "qty": int(qty), "batch": batch}
        if not slots["sku"]:
            return _json({"tool": "create_outbound", "intent": Intent.OUTBOUND.value,
                          "slots": slots, "status": "error",
                          "message": f"无法识别商品：{sku}"})
        return _json({"tool": "create_outbound", "intent": Intent.OUTBOUND.value,
                      "slots": slots, "status": "proposed"})

    @tool("create_inbound",
          description="生成入库提案，不执行库存变更。传入商品、仓库和数量。",
          args_schema=InboundInput)
    def propose_inbound(sku: str, warehouse: str, qty: int, batch: str | None = None,
                        exp_days: int = 180) -> str:
        exceeded = charge_tool("create_inbound")
        if exceeded:
            return exceeded
        slots = {"sku": _resolve_sku(store, sku), "warehouse": _norm_wh(warehouse),
                 "qty": int(qty), "batch": batch, "exp_days": int(exp_days)}
        if not slots["sku"]:
            return _json({"tool": "create_inbound", "intent": Intent.INBOUND.value,
                          "slots": slots, "status": "error",
                          "message": f"无法识别商品：{sku}"})
        return _json({"tool": "create_inbound", "intent": Intent.INBOUND.value,
                      "slots": slots, "status": "proposed"})

    @tool("run_stocktake",
          description="生成盘点调账提案，不执行库存变更。",
          args_schema=ProposedStocktakeInput)
    def propose_stocktake(warehouse: str, sku: str, counted_qty: int) -> str:
        exceeded = charge_tool("run_stocktake")
        if exceeded:
            return exceeded
        slots = {"warehouse": _norm_wh(warehouse),
                 "sku": _resolve_sku(store, sku),
                 "counted_qty": int(counted_qty)}
        if not slots["sku"]:
            return _json({"tool": "run_stocktake", "intent": Intent.STOCKTAKE.value,
                          "slots": slots, "status": "error",
                          "message": f"无法识别商品：{sku}"})
        return _json({"tool": "run_stocktake", "intent": Intent.STOCKTAKE.value,
                      "slots": slots, "status": "proposed"})

    @tool("query_stock",
          description="查询库存，按批次展开并含效期。只读操作。",
          args_schema=QueryStockInput)
    def query_stock(sku: str | None = None, warehouse: str | None = None) -> str:
        exceeded = charge_tool("query_stock")
        if exceeded:
            return exceeded
        sku_code = _resolve_sku(store, sku)
        wh = _norm_wh(warehouse)
        if sku and not sku_code:
            return _json({"tool": "query_stock", "intent": Intent.QUERY_STOCK.value,
                          "status": "error", "message": f"无法识别商品：{sku}"})
        slots = {"sku": sku_code, "warehouse": wh}
        if ctx.warehouses is not None and not ctx.warehouses:
            return _json({
                "tool": "query_stock", "intent": Intent.QUERY_STOCK.value,
                "slots": slots, "status": "forbidden",
                "reasons": ["当前账号未分配任何仓库权限"],
            })
        if warehouse and not warehouse_allowed(ctx.warehouses, wh):
            return _json({
                "tool": "query_stock", "intent": Intent.QUERY_STOCK.value,
                "slots": slots, "status": "forbidden",
                "reasons": [f"无权访问仓库：{wh}"],
            })
        rows = []
        for line in store.lines(slots["sku"], slots["warehouse"]):
            if not warehouse_allowed(ctx.warehouses, line.warehouse):
                continue
            info = store.sku_info(line.sku)
            days = line.days_to_expire()
            rows.append({
                "sku": line.sku, "name": info.name if info else line.sku,
                "warehouse": line.warehouse, "batch": line.batch, "qty": line.qty,
                "unit": info.unit if info else "件",
                "exp_date": line.exp_date.isoformat() if line.exp_date else None,
                "days_to_expire": days,
                "urgent": days is not None and days <= config.EXPIRY_URGENT_DAYS,
            })
        return _json({"tool": "query_stock", "intent": Intent.QUERY_STOCK.value,
                      "status": "done",
                      "data": {"rows": rows, "total": sum(row["qty"] for row in rows),
                               "by_sku": {}}})

    @tool("stock_alert",
          description="扫描临期批次和低库存商品。只读操作。",
          args_schema=AlertInput)
    def stock_alert(days: int = config.EXPIRY_WARN_DAYS) -> str:
        exceeded = charge_tool("stock_alert")
        if exceeded:
            return exceeded
        if ctx.warehouses is not None and not ctx.warehouses:
            return _json({
                "tool": "stock_alert", "intent": Intent.ALERT.value,
                "status": "forbidden",
                "reasons": ["当前账号未分配任何仓库权限"],
            })
        expiring = []
        totals: dict[tuple[str, str], int] = {}
        for line in store.lines():
            if not warehouse_allowed(ctx.warehouses, line.warehouse):
                continue
            totals[(line.sku, line.warehouse)] = (
                totals.get((line.sku, line.warehouse), 0) + line.qty
            )
            if line.qty > 0:
                info = store.sku_info(line.sku)
                left = line.days_to_expire()
                if left is not None and left <= int(days):
                    expiring.append({
                        "sku": line.sku, "name": info.name if info else line.sku,
                        "warehouse": line.warehouse, "batch": line.batch,
                        "qty": line.qty, "unit": info.unit if info else "件",
                        "exp_date": line.exp_date.isoformat() if line.exp_date else None,
                        "days_to_expire": left,
                        "urgent": left <= config.EXPIRY_URGENT_DAYS,
                    })
        low = []
        for (sku, warehouse), qty in totals.items():
            info = store.sku_info(sku)
            safety = config.SAFETY_STOCK.get(sku, config.DEFAULT_SAFETY_STOCK)
            if info and qty < safety:
                low.append({"sku": sku, "name": info.name, "warehouse": warehouse,
                            "qty": qty, "safety": safety, "gap": safety - qty})
        return _json({"tool": "stock_alert", "intent": Intent.ALERT.value,
                      "status": "done",
                      "data": {"expiring": expiring, "low_stock": low,
                               "window_days": int(days)}})

    return [
        query_stock, stock_alert, search_knowledge, propose_transfer, propose_outbound,
        propose_inbound, propose_stocktake,
    ]
