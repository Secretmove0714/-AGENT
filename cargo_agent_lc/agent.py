"""编排层：LangChain agent 图 + 确定性快路径的双路径设计。

路由规则：
1. 规则解析就能拿到完整意图和槽位 → 直接调工具（快路径，不花模型 token，零幻觉）。
2. 规则解析失败（意图未知 / 槽位缺失）且模型可用 → 交给 create_agent 图，
   由模型决定调哪个工具、怎么填参；闸门在工具内部，模型填错也会被拦。
3. 模型不可用 → 反问补槽（与手写版行为一致）。

回复不交给模型自由发挥：从 ToolMessage 里取工具的结构化结果，用确定性模板渲染，
保证同一动作无论走哪条路径，回复格式和审计口径完全一致。
"""
from __future__ import annotations

import json
import os
import re
import uuid
import time
from collections.abc import Callable
from pathlib import Path

from langchain.agents import create_agent
from langchain_core.messages import BaseMessage, ToolMessage

# 允许直接运行本文件（在 IDE 里 Run 这个 .py）：补上包上下文，否则下面的相对导入会抛
# ImportError: attempted relative import with no known parent package
if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from . import config, nlu
from .audit import AuditLog
from .authorization import unauthorized_warehouses
from .budget import BudgetExceeded, RequestBudget
from .llm_factory import build_chat_model
from .knowledge import KnowledgeBase
from .memory import Session, SessionMemory
from .models import Intent, ParsedIntent, ToolKind, ToolResult
from .multi_agent import MultiAgentOrchestrator, build_resolution_tools
from .model_runtime import CircuitBreaker, ModelDegraded, ModelRuntime
from .risk import RiskGate
from .store import Store, WAREHOUSES
from .tools import TOOL_BY_INTENT, ToolContext, build_tools

_MODEL_UNSET = object()


def build_store():
    """数据层工厂：设置 DB_URL 走 PostgreSQL，否则走内存版（可选 JSON 快照）。"""
    dsn = os.getenv("DB_URL", "").strip()
    if dsn:
        from .pg_store import PgStore  # 延迟导入：未装 psycopg 时纯内存模式照常可用
        return PgStore(dsn)
    return Store(snapshot_path=os.getenv("SNAPSHOT_PATH") or None)


def _wh(code: str | None) -> str:
    return WAREHOUSES.get(code, code) if code else "—"

SYSTEM_PROMPT = """你是仓库货物管理系统的意图解析 Agent，负责补全参数并分派给专业 Agent。

硬规则：
1. 库存事实只能来自工具返回，禁止自行计算或编造库存数字。
2. 用户指令缺少必要参数时，直接向用户追问缺什么，禁止编造参数。
3. 写操作工具只生成操作提案，不会修改库存，禁止声称已经完成操作。
4. 一次只调用一个工具，拿到结果即停止，不要连环调用或自行重试。
5. 仓库编码固定为 WH-A / WH-B / WH-C；商品传 SKU 编码或名称均可。
6. 查询使用 query_stock 或 stock_alert；制度、流程、规则和操作说明使用 search_knowledge。
7. 写操作用 create_transfer / create_outbound / create_inbound / run_stocktake。
8. 当意图和参数已经明确时，必须立即调用对应工具，不能只返回说明或帮助文本。
9. 调拨/挪货/移库使用 create_transfer；发货/领用使用 create_outbound；收货/到货使用 create_inbound。"""

TOOL_PARAMS = {
    Intent.QUERY_STOCK: ("sku", "warehouse"),
    Intent.ALERT: ("days",),
    Intent.TRANSFER: ("sku", "from_wh", "to_wh", "qty", "batch"),
    Intent.OUTBOUND: ("sku", "warehouse", "qty", "batch"),
    Intent.INBOUND: ("sku", "warehouse", "qty", "batch", "exp_days"),
    Intent.STOCKTAKE: ("warehouse", "sku", "counted_qty"),
    Intent.KNOWLEDGE: ("query", "top_k"),
}


def _text_of(message: BaseMessage) -> str:
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                parts.append(str(block.get("text") or ""))
            else:
                parts.append(str(block))
        return "".join(parts)
    return str(content)


class CargoAgentLC:
    def __init__(self, store: Store | None = None, model=_MODEL_UNSET,
                 audit_path: str | None = "data/audit.jsonl",
                 snapshot_path: str | None = None,
                 knowledge: KnowledgeBase | None = None,
                 audit_log: AuditLog | None = None,
                 model_quota_check: Callable[[str], None] | None = None,
                 model_backoff_seconds: float | None = None,
                 circuit_breaker: CircuitBreaker | None = None):
        self.store = store or Store(snapshot_path=snapshot_path)
        # 调用方显式传 model=None 表示禁用模型；省略参数才自动读取 .env 配置。
        self.model = build_chat_model() if model is _MODEL_UNSET else model
        self.gate = RiskGate(self.store)
        self.memory = SessionMemory()
        self.store.attach_memory(self.memory)  # 会话历史随快照持久化
        self.audit = audit_log or AuditLog(audit_path)
        self.model_quota_check = model_quota_check
        self.circuit_breaker = circuit_breaker or CircuitBreaker()
        self.model_runtime = (
            ModelRuntime(
                self.llm_name,
                self.audit,
                breaker=self.circuit_breaker,
                backoff_seconds=model_backoff_seconds,
            )
            if self.model is not None
            else None
        )
        knowledge_path = os.getenv("KNOWLEDGE_PATH")
        self.knowledge = knowledge or KnowledgeBase(
            knowledge_path or Path(__file__).resolve().parent.parent / "knowledge"
        )
        self.multi_agent = MultiAgentOrchestrator(
            self.store, self.gate, self.memory, self.audit, self.knowledge
        )

    @property
    def llm_name(self) -> str:
        return getattr(self.model, "model_name", None) or (
            "rule-only" if self.model is None else type(self.model).__name__)

    # ================================================================== 主入口
    def handle(self, text: str, session_id: str = "default", operator: str = "u1001",
               role: str = config.DEFAULT_ROLE,
               operator_id: str | None = None,
               warehouses: tuple[str, ...] | None = None,
               quota_subject: str | None = None,
               requested_approver: dict | None = None) -> dict:
        budget = RequestBudget.from_config(subject=quota_subject)
        session = self.memory.get(session_id, refresh=True)
        if text.strip() in {"取消", "取消草稿", "取消操作", "放弃"}:
            session.pending = session.draft = None
            return self._finish(session, text, nlu.parse("", self.store), "cancelled",
                                "已清除待补充的草稿。已提交的工单和库存单据不受影响。")
        draft = session.draft
        parsed = nlu.parse(text, self.store)
        preview = any(word in text for word in ("方案", "草稿", "预览", "确认后", "先别执行", "先不执行"))
        confirm = text.strip().startswith("确认执行")
        edit = re.fullmatch(r"改成\s*(\d+)\s*(箱|件|托|个|瓶|包|袋)?", text.strip())
        if preview and "临期" in text:
            session.draft = session.pending = None
            days_match = re.search(r"(\d+)\s*天", text)
            horizon = int(days_match[1]) if days_match else 30
            sku = parsed.slots.get("sku")
            if not sku or not self.store.sku_info(sku):
                return self._finish(session, text, parsed, "clarify", "请提供单个商品名或 SKU 以核对临期批次。")
            scope = set(WAREHOUSES if warehouses is None else warehouses)
            candidates = [
                line for line in self.store.lines(sku)
                if line.warehouse in scope and line.qty > 0 and line.exp_date
                and 0 <= line.days_to_expire() <= horizon
            ]
            candidates.sort(key=lambda line: (line.exp_date, line.batch))
            details = [f"{line.warehouse} 批次 {line.batch}，余 {line.qty}，剩 {line.days_to_expire()} 天"
                       for line in candidates[:10]]
            reply = f"未来 {horizon} 天有 {len(candidates)} 个临期批次，未修改库存。"
            if candidates:
                reply += "\n" + "\n".join(details)
                reply += "\n优先核对最早到期批次。请确认接收仓的缺口和到期前可消耗量，再生成调拨草稿。"
            return self._finish(session, text, parsed, "ok", reply,
                                plan=["筛选授权仓库", "核对批次效期", "等待接收仓需求"])
        if confirm or edit:
            if not draft or (confirm and text.strip() != "确认执行 " + draft["code"]):
                return self._finish(session, text, parsed, "clarify",
                                    "草稿不存在或版本已过期，请查看最新方案。")
            parsed = nlu.parse(draft["raw"], self.store)
            parsed.slots.update(draft["slots"])
            if edit:
                info = self.store.sku_info(parsed.slots["sku"])
                if not info or (edit[2] and edit[2] != info.unit) or int(edit[1]) <= 0:
                    return self._finish(session, text, parsed, "clarify", "请核对商品单位和正整数数量。")
                parsed.slots["qty"] = int(edit[1])
                preview = True
        if preview or confirm:
            session.pending = None
            if preview:
                session.draft = None
            if parsed.intent is not Intent.TRANSFER or parsed.missing:
                return self._finish(session, text, parsed, "clarify",
                                    "未执行。调拨预览请提供商品、数量和两仓，例如“预览从A仓调60箱牛奶到B仓”。")
            slots = parsed.slots
            decision = self.gate.precheck(parsed, role, warehouses)
            if decision.decision.value.lower() not in {"allow", "need_approval"}:
                session.draft = None
                return self._finish(session, text, parsed, "rejected", "未执行。" + "、".join(decision.reasons))
            info = self.store.sku_info(slots["sku"])
            if not info or any(unit != info.unit for _, unit in nlu.QTY_RE.findall(text)):
                return self._finish(session, text, parsed, "clarify", "请使用商品台账单位重新提供方案。")
            balances = [self.store.total(info.sku, slots[k]) for k in ("from_wh", "to_wh")]
            if preview or balances != draft["balances"] or role != draft["role"]:
                code = uuid.uuid4().hex[:8]
                session.draft = {"raw": parsed.raw, "slots": dict(slots), "code": code,
                                 "balances": balances, "role": role}
                route = "需主管审批" if decision.decision.value.lower() == "need_approval" else "确认后提交"
                reply = ("库存或权限变化，请重新确认。\n" if confirm else "") + (
                    f"调拨草稿，尚未入账。{info.name} {slots['qty']}{info.unit}，"
                    f"{slots['from_wh']}（现有 {balances[0]}）→ {slots['to_wh']}（现有 {balances[1]}）。"
                    f"{route}。回复“确认执行 {code}”、 “改成 40{info.unit}”或“取消”。")
                return self._finish(session, text, parsed, "draft", reply,
                                    plan=["查询库存", "预览调拨", "确认", "风控复核", "执行或送审"])
            if not self.store.consume_draft(session, draft["code"]):
                return self._finish(session, text, parsed, "conflict", "草稿已更新或已确认，请刷新会话并核对原单。")
        else:
            parsed = self._continue_pending(session, parsed)
        self.audit.write(
            "nlu",
            session=session_id,
            operator=operator,
            operator_id=operator_id,
            role=role,
            text=text,
            parsed=parsed.as_dict(),
        )

        if self.model is None and (parsed.intent is Intent.UNKNOWN or parsed.missing):
            if parsed.missing:
                session.pending = parsed.as_dict()
                return self._finish(session, text, parsed, "clarify",
                                    self._clarify_text(parsed), path="multi_rule",
                                    budget=budget)
            return self._finish(
                session, text, parsed, "clarify", self._help_text(),
                path="multi_rule", budget=budget,
            )

        if parsed.intent is Intent.UNKNOWN or parsed.missing:
            return self._run_agent(
                parsed, session, text, operator, role, operator_id,
                warehouses=warehouses, budget=budget,
                requested_approver=requested_approver,
            )
        return self._run_rule(
            parsed, session, text, operator, role, operator_id,
            warehouses=warehouses, budget=budget,
            requested_approver=requested_approver,
        )

    # ================================================================== 快路径：规则路由直调工具
    def _run_rule(self, parsed: ParsedIntent, session: Session, text: str,
                  operator: str, role: str,
                  operator_id: str | None = None,
                  warehouses: tuple[str, ...] | None = None,
                  budget: RequestBudget | None = None,
                  requested_approver: dict | None = None) -> dict:
        budget = budget or RequestBudget.from_config()
        ctx = self._ctx(
            session, operator, role, operator_id, warehouses, budget=budget,
            requested_approver=requested_approver,
        )
        try:
            outcome = self.multi_agent.run_parsed(
                parsed, session, text, operator, role, ctx, self._invoke
            )
        except BudgetExceeded as exc:
            return self._finish(
                session, text, parsed, "error",
                f"请求已终止：{exc}\n（未产生任何库存变动）",
                path="multi_rule", budget=budget,
            )
        return self._report(
            parsed, session, text, outcome.payload, ctx,
            path=outcome.path, trace=outcome.trace, agents=outcome.agents,
        )

    # ================================================================== 慢路径：LangChain agent 图
    def _run_agent(self, parsed: ParsedIntent, session: Session, text: str,
                   operator: str, role: str,
                   operator_id: str | None = None,
                   warehouses: tuple[str, ...] | None = None,
                   budget: RequestBudget | None = None,
                   requested_approver: dict | None = None) -> dict:
        budget = budget or RequestBudget.from_config()
        ctx = self._ctx(
            session, operator, role, operator_id, warehouses, budget=budget,
            requested_approver=requested_approver,
        )

        def invoke_graph():
            graph = create_agent(
                self.model,
                build_resolution_tools(ctx),
                system_prompt=SYSTEM_PROMPT,
            )
            return graph.invoke(
                {"messages": [("user", text)]},
                config={"recursion_limit": 8},
            )

        try:
            if self.model_runtime is None:
                raise ModelDegraded("not_configured", "模型未配置")
            result = self.model_runtime.invoke(
                invoke_graph,
                budget,
                quota_check=self.model_quota_check,
            )
        except ModelDegraded as exc:  # 模型网关挂了不能拖垮业务，降级回规则行为
            self.audit.write(
                "agent_error",
                session=session.session_id,
                error_type=exc.error_type,
                error=str(exc),
                attempts=exc.attempts,
                degradation_reason=exc.error_type,
            )
            if parsed.missing:
                session.pending = parsed.as_dict()
                return self._finish(session, text, parsed, "clarify",
                                    self._clarify_text(parsed) + "\n（模型暂不可用，已切换规则模式）",
                                    path="multi_model", budget=budget)
            return self._finish(
                session, text, parsed, "clarify", self._help_text(),
                path="multi_model", budget=budget,
            )

        payload = None
        for message in reversed(result["messages"]):
            if isinstance(message, ToolMessage):
                try:
                    payload = json.loads(_text_of(message))
                    break
                except json.JSONDecodeError:
                    continue
        if payload is None:  # 模型没有调工具，把它的话当作追问/说明
            if parsed.intent is not Intent.UNKNOWN and parsed.missing:
                session.pending = parsed.as_dict()
            return self._finish(session, text, parsed, "clarify",
                                _text_of(result["messages"][-1]) or self._clarify_text(parsed),
                                path="multi_model", budget=budget)
        outcome = self.multi_agent.run_model_resolution(
            parsed, payload, session, operator, role, ctx, self._invoke, raw=text
        )
        return self._report(
            parsed, session, text, outcome.payload, ctx,
            path=outcome.path, trace=outcome.trace, agents=outcome.agents,
        )

    # ================================================================== 审批
    def approve(self, ticket_id: str, approver: str = "manager",
                role: str = "supervisor",
                approver_id: str | None = None,
                warehouses: tuple[str, ...] | None = None,
                comment: str | None = None,
                expected_version: int | None = None) -> dict:
        ticket = self.store.get_ticket(ticket_id)
        if not ticket:
            return {"status": "error", "reply": f"工单 {ticket_id} 不存在", "ticket_id": ticket_id}
        if ticket["status"] != "pending":
            return {"status": "error",
                    "reply": f"工单 {ticket_id} 当前状态为 {ticket['status']}，不可重复处理",
                    "ticket_id": ticket_id}
        current_version = int(ticket.get("version", 1))
        if expected_version is not None and current_version != int(expected_version):
            return {
                "status": "conflict",
                "reply": "工单已被其他用户更新，请刷新后重试",
                "ticket_id": ticket_id,
                "current_version": current_version,
            }
        if not RiskGate.can_approve(role):
            return {"status": "error", "reply": f"角色 {role} 无审批权限", "ticket_id": ticket_id}
        info = ticket["payload"]
        denied = unauthorized_warehouses(
            warehouses, info.get("intent", ""), info.get("slots") or {}
        )
        if denied:
            return {
                "status": "forbidden",
                "reply": "无权审批该仓库的工单：" + "、".join(denied),
                "ticket_id": ticket_id,
            }
        if ticket.get("assignment_mode") == "designated":
            assigned_id = ticket.get("assigned_approver_id")
            if not approver_id or approver_id != assigned_id:
                assigned_name = ticket.get("assigned_approver_name") or "指定主管"
                self.audit.write(
                    "approval_denied_wrong_assignee",
                    ticket=ticket_id,
                    operator=approver,
                    operator_id=approver_id,
                    assigned_approver_id=assigned_id,
                    action="approve",
                )
                return {
                    "status": "forbidden",
                    "reply": f"该工单已指定审批人：{assigned_name}",
                    "ticket_id": ticket_id,
                }
        requester_id = info.get("operator_id")
        requester_name = info.get("operator")
        if (
            (approver_id and requester_id and approver_id == requester_id)
            or (requester_name and requester_name == approver)
        ):
            return {
                "status": "forbidden",
                "reply": "申请人不能审批自己的工单",
                "ticket_id": ticket_id,
            }
        if not self.store.transition_ticket(ticket_id, from_status="pending",
                                            to_status="processing", approver=approver,
                                            approver_id=approver_id,
                                            expected_version=current_version):
            latest = self.store.get_ticket(ticket_id)
            if latest and latest.get("status") == "pending":
                return {
                    "status": "conflict",
                    "reply": "工单已被其他用户更新，请刷新后重试",
                    "ticket_id": ticket_id,
                    "current_version": int(latest.get("version", 1)),
                }
            return {"status": "error",
                    "reply": f"工单 {ticket_id} 已被其他审批人处理",
                    "ticket_id": ticket_id}

        try:
            intent = Intent(info["intent"])
            slots = dict(info["slots"])
            session = self.memory.get(info["session_id"], refresh=True)

            budget = RequestBudget.from_config()
            ctx = self._ctx(
                session, approver, "admin", approver_id,
                warehouses=warehouses, budget=budget,
            )
            ctx.ticket_key = f"ticket/{ticket_id}"
            ctx.ticket_version = current_version + 1
            ctx.expectation = info.get("expectation")
            outcome = self.multi_agent.execute_approved_ticket(
                ticket_id, intent, slots, session,
                operator=info.get("operator", approver),
                approver=approver,
                role="admin",
                ctx=ctx,
                invoke=self._invoke,
                requested_by_agent=info.get("requested_by_agent", ""),
            )
            if session.pending_ticket == ticket_id:
                session.pending_ticket = None
            result = self._report(ParsedIntent(intent=intent, slots=slots), session,
                                  info.get("raw", ""), outcome.payload, ctx,
                                  path=outcome.path, trace=outcome.trace,
                                  agents=outcome.agents)
        except Exception:
            result = {"status": "review", "reply": f"工单 {ticket_id} 执行中断，请核对原单"}
        changed = self.store.transition_ticket(
            ticket_id, from_status="processing",
            to_status=("approved" if result["status"] in {"ok", "replayed"}
                       else "rejected" if result["status"] == "rejected"
                       else "review" if result["status"] in {"review", "processing"}
                       else "failed"),
            approver=approver,
            approver_id=approver_id,
            comment=comment,
            expected_version=current_version + 1,
        )
        if not changed:
            return {"status": "conflict", "ticket_id": ticket_id,
                    "reply": "工单状态已变化，请核对最新单据"}
        self.audit.write(
            "approval_done",
            critical=True,
            ticket=ticket_id,
            approver=approver,
            operator_id=approver_id,
            role=role,
            status=result["status"],
            comment=(comment or "").strip()[:500] or None,
        )
        result["ticket_id"] = ticket_id
        result["decision_comment"] = (comment or "").strip()[:500] or None
        if result["status"] in {"ok", "replayed"}:
            result["reply"] = f"[审批通过 · {approver}] " + result["reply"]
        return result

    def reject_ticket(self, ticket_id: str, approver: str = "manager",
                     role: str = "supervisor",
                     approver_id: str | None = None,
                     warehouses: tuple[str, ...] | None = None,
                     comment: str | None = None,
                     expected_version: int | None = None) -> dict:
        ticket = self.store.get_ticket(ticket_id)
        if not ticket:
            return {"status": "error", "ticket_id": ticket_id,
                    "reply": f"工单 {ticket_id} 不存在"}
        if ticket.get("status") != "pending":
            return {"status": "error", "ticket_id": ticket_id,
                    "reply": f"工单 {ticket_id} 当前状态为 {ticket['status']}，不可重复处理"}
        current_version = int(ticket.get("version", 1))
        if expected_version is not None and current_version != int(expected_version):
            return {
                "status": "conflict",
                "ticket_id": ticket_id,
                "reply": "工单已被其他用户更新，请刷新后重试",
                "current_version": current_version,
            }
        if not RiskGate.can_approve(role):
            return {"status": "error", "ticket_id": ticket_id,
                    "reply": f"角色 {role} 无审批权限"}
        info = ticket["payload"]
        denied = unauthorized_warehouses(
            warehouses, info.get("intent", ""), info.get("slots") or {}
        )
        if denied:
            return {
                "status": "forbidden",
                "ticket_id": ticket_id,
                "reply": "无权审批该仓库的工单：" + "、".join(denied),
            }
        if ticket.get("assignment_mode") == "designated":
            assigned_id = ticket.get("assigned_approver_id")
            if not approver_id or approver_id != assigned_id:
                assigned_name = ticket.get("assigned_approver_name") or "指定主管"
                self.audit.write(
                    "approval_denied_wrong_assignee",
                    ticket=ticket_id,
                    operator=approver,
                    operator_id=approver_id,
                    assigned_approver_id=assigned_id,
                    action="reject",
                )
                return {
                    "status": "forbidden",
                    "ticket_id": ticket_id,
                    "reply": f"该工单已指定审批人：{assigned_name}",
                }
        requester_id = info.get("operator_id")
        requester_name = info.get("operator")
        if (
            (approver_id and requester_id and approver_id == requester_id)
            or (requester_name and requester_name == approver)
        ):
            return {
                "status": "forbidden",
                "ticket_id": ticket_id,
                "reply": "申请人不能审批自己的工单",
            }
        if not self.store.close_ticket(
            ticket_id,
            "rejected",
            approver,
            approver_id=approver_id,
            comment=comment,
            expected_version=expected_version,
        ):
            latest = self.store.get_ticket(ticket_id)
            if latest and latest.get("status") == "pending":
                return {
                    "status": "conflict",
                    "ticket_id": ticket_id,
                    "reply": "工单已被其他用户更新，请刷新后重试",
                    "current_version": int(latest.get("version", 1)),
                }
            return {"status": "error", "ticket_id": ticket_id,
                    "reply": f"工单 {ticket_id} 已被其他审批人处理"}
        self.audit.write(
            "approval_rejected",
            critical=True,
            ticket=ticket_id,
            approver=approver,
            operator_id=approver_id,
            role=role,
            comment=(comment or "").strip()[:500] or None,
        )
        normalized_comment = (comment or "").strip()[:500] or None
        return {"status": "rejected", "ticket_id": ticket_id,
                "decision_comment": normalized_comment,
                "reply": f"工单 {ticket_id} 已驳回"}

    # ================================================================== 工具调用
    def _ctx(self, session: Session, operator: str, role: str,
             operator_id: str | None = None,
             warehouses: tuple[str, ...] | None = None,
             budget: RequestBudget | None = None,
             requested_approver: dict | None = None) -> ToolContext:
        return ToolContext(store=self.store, gate=self.gate, memory=self.memory,
                           audit=self.audit, operator=operator,
                           operator_id=operator_id,
                           session_id=session.session_id, role=role,
                           knowledge=self.knowledge,
                           warehouses=warehouses, budget=budget,
                           requested_approver=requested_approver)

    def _invoke(self, ctx: ToolContext, intent: Intent, slots: dict) -> dict:
        started = time.perf_counter()
        tool_name = (
            "search_knowledge"
            if intent is Intent.KNOWLEDGE
            else TOOL_BY_INTENT[intent]
        )
        if ctx.budget is not None:
            try:
                ctx.budget.record_tool_call(tool_name)
            except BudgetExceeded as exc:
                return {
                    "tool": tool_name,
                    "intent": intent.value,
                    "status": "error",
                    "message": str(exc),
                }
        from .observability import record_tool_metric

        if intent is Intent.KNOWLEDGE:
            payload = self.knowledge.retrieval_payload(
                str(slots.get("query", "")), int(slots.get("top_k", 3))
            )
        else:
            lc_tool = next(t for t in build_tools(ctx) if t.name == tool_name)
            params = {
                k: slots[k] for k in TOOL_PARAMS.get(intent, ())
                if slots.get(k) is not None
            }
            payload = json.loads(lc_tool.invoke(params))
        status = str(payload.get("status") or "error")
        kind = (
            ToolKind.WRITE.value
            if intent in {Intent.TRANSFER, Intent.OUTBOUND, Intent.INBOUND, Intent.STOCKTAKE}
            else ToolKind.READ.value
        )
        typed = ToolResult(
            tool=tool_name,
            ok=status in {"done", "replayed"},
            kind=kind,
            data=payload,
            error=payload.get("message"),
            elapsed_ms=(time.perf_counter() - started) * 1000,
            replayed=status == "replayed",
        )
        record_tool_metric(typed.tool, status)
        return typed.data

    # ================================================================== 结果渲染
    def _report(self, parsed: ParsedIntent, session: Session, text: str,
                payload: dict, ctx: ToolContext, *, path: str,
                trace: list[dict] | None = None,
                agents: list[str] | None = None) -> dict:
        status = payload.get("status")
        if status == "done":
            reply, status = self._format_ok(payload), "ok"
        elif status == "replayed":
            reply, status = ("该指令刚刚执行过，本次未重复扣减库存。\n\n"
                             + self._format_ok(payload)), "replayed"
        elif status in {"duplicate", "review"}:
            reply = payload["message"]
        elif status == "processing":
            retry_after = payload.get("retry_after_seconds")
            suffix = f"，约 {retry_after} 秒后可重试" if retry_after else ""
            reply, status = (
                "相同操作正在处理中，本次未重复执行库存写入"
                + suffix + "。请稍后查看单据或刷新库存，不要重复提交。",
                "processing",
            )
        elif status == "blocked":
            reply, status = self._format_blocked(payload), "rejected"
        elif status == "forbidden":
            reply, status = (
                "无权执行该仓库操作，未产生任何库存变动。\n原因：\n"
                + "\n".join(
                    f"  · {reason}"
                    for reason in payload.get("reasons", ["仓库访问越权"])
                ),
                "forbidden",
            )
        elif status == "need_approval":
            reply, status = self._format_approval(payload), "need_approval"
        else:
            reply, status = (f"操作未完成：{payload.get('message', '未知错误')}\n"
                             "（未产生任何库存变动）"), "error"
        result = self._finish(
            session, text, parsed, status, reply,
            risk=payload.get("risk"),
            results=[payload], verify=payload.get("verify"),
            path=path, ticket_id=payload.get("ticket_id"),
            trace=trace, agents=agents, budget=ctx.budget,
        )
        if payload.get("assignment_mode") is not None:
            result["assignment_mode"] = payload.get("assignment_mode")
            result["assigned_approver_id"] = payload.get("assigned_approver_id")
            result["assigned_approver_name"] = payload.get("assigned_approver_name")
        return result

    def _format_ok(self, payload: dict) -> str:
        intent = payload["intent"]
        data = payload.get("data") or {}
        if intent == Intent.QUERY_STOCK.value:
            body = self._fmt_stock(data)
        elif intent == Intent.ALERT.value:
            body = self._fmt_alert(data)
        elif intent == Intent.KNOWLEDGE.value:
            body = self._fmt_knowledge(data)
        elif intent == Intent.TRANSFER.value:
            body = self._fmt_transfer(payload, data)
        elif intent == Intent.OUTBOUND.value:
            body = self._fmt_outbound(payload, data)
        elif intent == Intent.INBOUND.value:
            body = self._fmt_inbound(payload, data)
        elif intent == Intent.STOCKTAKE.value:
            body = self._fmt_stocktake(data)
        else:
            body = json.dumps(data, ensure_ascii=False, indent=2)
        warnings = payload.get("warnings") or []
        if warnings:
            body += "\n\n提示：\n" + "\n".join(f"  · {w}" for w in warnings)
        return body

    @staticmethod
    def _fmt_knowledge(data: dict) -> str:
        results = data.get("results") or []
        if not results:
            return data.get("answer") or "知识库中没有检索到足够相关的内容。"
        lines = ["知识库检索结果", ""]
        for index, hit in enumerate(results[:3], 1):
            lines.append(f"{index}. {hit['title']} · {hit['section']}")
            lines.append(f"版本 {hit.get('version', '未标注')}，生效日 {hit.get('effective_from') or '未标注'}，"
                         f"有效期至 {hit.get('expires_at') or '未标注'}")
            lines.append(hit["text"].strip())
            if index < min(3, len(results)):
                lines.append("")
        sources = data.get("sources") or []
        if sources:
            lines.extend(("", "来源：" + "、".join(sources)))
        return "\n".join(lines)

    def _fmt_stock(self, data: dict) -> str:
        rows = data.get("rows") or []
        if not rows:
            return "没有查到符合条件的库存记录。"
        lines, current = [], None
        for row in rows:
            key = (row["sku"], row["warehouse"])
            if key != current:
                current = key
                lines.append(f"\n{row['name']}（{row['sku']}） · "
                             f"{_wh(row['warehouse'])}")
            tail = ""
            if row["exp_date"]:
                tail = f" · 效期 {row['exp_date']}"
                if row["urgent"]:
                    tail += f"（剩 {row['days_to_expire']} 天，临期）"
            lines.append(f"  批次 {row['batch']}  {row['qty']} {row['unit']}{tail}")
        return "库存查询结果" + "\n".join(lines) + f"\n\n合计 {data['total']} {rows[0]['unit']}"

    def _fmt_alert(self, data: dict) -> str:
        expiring, low = data.get("expiring") or [], data.get("low_stock") or []
        if not expiring and not low:
            return f"未来 {data.get('window_days', 30)} 天无临期批次，库存水位均高于安全线。"
        lines = [f"风险扫描（临期窗口 {data.get('window_days', 30)} 天）"]
        if expiring:
            lines.append("\n临期批次（建议优先出库或调拨）：")
            for row in expiring:
                lines.append(f"  · {row['name']} {row['batch']} @ {_wh(row['warehouse'])}"
                             f"  {row['qty']} {row['unit']}  剩 {row['days_to_expire']} 天")
        if low:
            lines.append("\n低于安全库存（建议补货）：")
            for row in low:
                lines.append(f"  · {row['name']} @ {_wh(row['warehouse'])}"
                             f"  现有 {row['qty']} / 安全线 {row['safety']}  缺口 {row['gap']}")
        return "\n".join(lines)

    def _fmt_transfer(self, payload: dict, data: dict) -> str:
        slots = payload.get("slots") or {}
        info = self.store.sku_info(slots.get("sku", ""))
        name = info.name if info else slots.get("sku")
        unit = info.unit if info else "件"
        alloc = "、".join(f"{a['batch']} × {a['qty']}" for a in data.get("allocation", []))
        lines = [
            f"调拨完成：{name} × {slots.get('qty')} {unit}",
            f"  {_wh(slots.get('from_wh'))}  {data.get('from_before')} → {data.get('from_after')}",
            f"  {_wh(slots.get('to_wh'))}  {data.get('to_before')} → {data.get('to_after')}",
            f"  批次分配：{alloc or '—'}（FEFO，先到期先出）",
            f"  单据号：{data.get('order_no')}",
        ]
        return "\n".join(lines) + self._fmt_verify(payload.get("verify"))

    def _fmt_outbound(self, payload: dict, data: dict) -> str:
        slots = payload.get("slots") or {}
        info = self.store.sku_info(slots.get("sku", ""))
        alloc = "、".join(f"{a['batch']} × {a['qty']}" for a in data.get("allocation", []))
        lines = [
            f"出库完成：{info.name if info else slots.get('sku')} × {slots.get('qty')} "
            f"{info.unit if info else '件'}",
            f"  {_wh(slots.get('warehouse'))}  {data.get('before')} → {data.get('after')}",
            f"  批次分配：{alloc or '—'}（FEFO）",
            f"  单据号：{data.get('order_no')}",
        ]
        return "\n".join(lines) + self._fmt_verify(payload.get("verify"))

    def _fmt_inbound(self, payload: dict, data: dict) -> str:
        slots = payload.get("slots") or {}
        info = self.store.sku_info(slots.get("sku", ""))
        lines = [
            f"入库完成：{info.name if info else slots.get('sku')} × {slots.get('qty')} "
            f"{info.unit if info else '件'}",
            f"  {_wh(slots.get('warehouse'))}  {data.get('before')} → {data.get('after')}",
            f"  批次 {data.get('batch')}，单据号 {data.get('order_no')}",
        ]
        return "\n".join(lines) + self._fmt_verify(payload.get("verify"))

    def _fmt_stocktake(self, data: dict) -> str:
        if data.get("mode") == "book_list":
            rows = data.get("rows") or []
            if not rows:
                return f"{_wh(data.get('warehouse'))} 无在库记录。"
            lines = [f"{_wh(data.get('warehouse'))} 账面盘点清单："]
            for row in rows:
                lines.append(f"  · {row['name']} 批次 {row['batch']}  账面 {row['qty']} {row['unit']}")
            lines.append("\n告诉我实盘数量即可生成盘盈亏并调账。")
            return "\n".join(lines)
        diff = data.get("diff", 0)
        sign = "盘盈" if diff > 0 else ("盘亏" if diff < 0 else "账实相符")
        return (f"盘点完成（{sign}）：\n"
                f"  账面 {data.get('book')} → 实盘 {data.get('counted')}，差异 {diff:+d}\n"
                f"  单据号：{data.get('order_no')}\n"
                f"  调账后账面：{data.get('after')}")

    @staticmethod
    def _fmt_verify(verify: dict | None) -> str:
        if not verify:
            return ""
        lines = [f"\n  回读校验：{'通过' if verify['passed'] else '未通过'}"]
        for check in verify["checks"]:
            lines.append(f"    {'√' if check['passed'] else '×'} {check['name']}  "
                         f"{check.get('detail', '')}")
        return "\n".join(lines)

    def _format_blocked(self, payload: dict) -> str:
        slots = payload.get("slots") or {}
        lines = ["已阻断，未执行任何库存变动。", "原因："]
        lines += [f"  · {r}" for r in payload.get("reasons", [])]
        suggestion = self._suggest(slots)
        if suggestion:
            lines.append(f"\n建议：{suggestion}")
        return "\n".join(lines)

    def _suggest(self, slots: dict) -> str:
        sku, qty = slots.get("sku"), slots.get("qty")
        wh = slots.get("from_wh") or slots.get("warehouse")
        if sku and wh and isinstance(qty, int):
            available = self.store.total(sku, wh)
            info = self.store.sku_info(sku)
            if 0 < available < qty:
                return (f"{_wh(wh)} 当前可用 {available} {info.unit if info else '件'}，"
                        f"可把数量降到 {available} 以内，或改从其他仓调出。")
        limits = config.ROLE_LIMITS.get(config.DEFAULT_ROLE, {})
        if isinstance(qty, int) and qty > limits.get("qty", 0):
            return f"可拆成多笔不超过 {limits['qty']} 的单据，或提交主管审批。"
        return ""

    def _format_approval(self, payload: dict) -> str:
        slots = payload.get("slots") or {}
        info = self.store.sku_info(slots.get("sku", "")) if slots.get("sku") else None
        summary = f"{info.name if info else slots.get('sku')} × {slots.get('qty')}"
        lines = [
            "该操作超出你的权限，已转人工审批，库存尚未变动。",
            f"  操作：{payload.get('intent')}  {summary}",
            "  原因：",
        ]
        lines += [f"    · {r}" for r in payload.get("reasons", [])]
        lines.append(f"\n工单号：{payload.get('ticket_id')}")
        if payload.get("assigned_approver_name"):
            lines.append(f"指定审批人：{payload['assigned_approver_name']}")
        lines.append("审批通过后我会自动继续执行，无需重新发起。")
        return "\n".join(lines)

    def _clarify_text(self, parsed: ParsedIntent) -> str:
        labels = "、".join(nlu.SLOT_LABELS.get(name, name) for name in parsed.missing)
        return (f"还差一些信息才能执行（{parsed.intent.value}）：缺少 {labels}。\n"
                "补充后我继续处理。")

    @staticmethod
    def _help_text() -> str:
        return (
            "我可以处理这些事：\n"
            "  · 查库存 —— 「A仓的牛奶还有多少」\n"
            "  · 调拨   —— 「从A仓调200箱牛奶到B仓」\n"
            "  · 出库   —— 「A仓出库50箱抽纸」\n"
            "  · 入库   —— 「入库300箱洗衣液到C仓」\n"
            "  · 盘点   —— 「盘点A仓」\n"
            "  · 预警   —— 「哪些货快过期了」"
        )

    # ================================================================== 会话工具
    def _continue_pending(self, session: Session, parsed: ParsedIntent) -> ParsedIntent:
        pending = session.pending
        if not pending:
            return parsed
        if parsed.intent is not Intent.UNKNOWN and not parsed.missing:
            session.pending = None
            return parsed
        if parsed.intent is not Intent.UNKNOWN and parsed.intent.value != pending["intent"]:
            session.pending = None
            return parsed
        merged = dict(pending["slots"])
        merged.update({k: v for k, v in parsed.slots.items() if v is not None})
        session.pending = None
        return nlu._finalize(Intent(pending["intent"]), merged, 0.9,
                             source="merge", raw=parsed.raw,
                             notes=["已合并上一轮的待补槽位"])

    def _finish(self, session: Session, text: str, parsed: ParsedIntent, status: str,
                reply: str, *, path: str = "multi_rule", risk=None, results=None,
                verify=None, plan=None, ticket_id=None, trace=None,
                agents=None, budget: RequestBudget | None = None) -> dict:
        session.touch(text, reply, parsed.intent.value)
        session.last_slots = dict(parsed.slots)
        if self.store.autosave(session) is False:
            reply += "\n会话已在其他设备更新，请刷新历史。请按单号核对已提交的业务。"
            if status in {"draft", "clarify"}:
                status = "conflict"
                reply = "会话已在其他设备更新，请刷新历史后重新编辑。"
        return {
            "status": status,
            "reply": reply,
            "session_id": session.session_id,
            "intent": parsed.intent.value,
            "slots": parsed.slots,
            "plan": plan or ([TOOL_BY_INTENT[parsed.intent]] if parsed.intent in TOOL_BY_INTENT else []),
            "path": path,
            "architecture": "multi_agent",
            "agents": agents or ["orchestrator_agent"],
            "trace": trace or [],
            "risk": risk,
            "results": results or [],
            "verify": verify,
            "ticket_id": ticket_id,
            "budget": budget.snapshot() if budget is not None else None,
            "replayed": status == "replayed" or (
                bool(results) and results[0].get("status") == "replayed"),
        }


if __name__ == "__main__":
    # 直接运行本文件（IDE 里 Run 这个 .py）时的自检入口：证明导入链和规则快路径是活的。
    # 完整的 6 场景演示在项目根目录 main.py。
    from .console import harden_console

    harden_console()
    _agent = CargoAgentLC(audit_path=None)  # 自检不落盘，避免污染 data/audit.jsonl
    print(f"{_agent.llm_name}：规则快路径自检")
    _result = _agent.handle("查一下A仓的牛奶还有多少", "selfcheck")
    print(f"[{_result['status']}|{_result['path']}] {_result['reply']}")
    print("完整 6 场景演示：python main.py")
