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
from .llm_factory import build_chat_model
from .knowledge import KnowledgeBase
from .memory import Session, SessionMemory
from .models import Intent, ParsedIntent
from .multi_agent import MultiAgentOrchestrator, build_resolution_tools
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
                 knowledge: KnowledgeBase | None = None):
        self.store = store or Store(snapshot_path=snapshot_path)
        # 调用方显式传 model=None 表示禁用模型；省略参数才自动读取 .env 配置。
        self.model = build_chat_model() if model is _MODEL_UNSET else model
        self.gate = RiskGate(self.store)
        self.memory = SessionMemory()
        self.store.attach_memory(self.memory)  # 会话历史随快照持久化
        self.audit = AuditLog(audit_path)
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
               operator_id: str | None = None) -> dict:
        session = self.memory.get(session_id)
        parsed = self._continue_pending(session, nlu.parse(text, self.store))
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
                                    self._clarify_text(parsed), path="multi_rule")
            return self._finish(
                session, text, parsed, "clarify", self._help_text(), path="multi_rule"
            )

        if parsed.intent is Intent.UNKNOWN or parsed.missing:
            return self._run_agent(
                parsed, session, text, operator, role, operator_id
            )
        return self._run_rule(
            parsed, session, text, operator, role, operator_id
        )

    # ================================================================== 快路径：规则路由直调工具
    def _run_rule(self, parsed: ParsedIntent, session: Session, text: str,
                  operator: str, role: str,
                  operator_id: str | None = None) -> dict:
        ctx = self._ctx(session, operator, role, operator_id)
        outcome = self.multi_agent.run_parsed(
            parsed, session, text, operator, role, ctx, self._invoke
        )
        return self._report(
            parsed, session, text, outcome.payload, ctx,
            path=outcome.path, trace=outcome.trace, agents=outcome.agents,
        )

    # ================================================================== 慢路径：LangChain agent 图
    def _run_agent(self, parsed: ParsedIntent, session: Session, text: str,
                   operator: str, role: str,
                   operator_id: str | None = None) -> dict:
        ctx = self._ctx(session, operator, role, operator_id)
        try:
            graph = create_agent(
                self.model, build_resolution_tools(ctx), system_prompt=SYSTEM_PROMPT
            )
            result = graph.invoke(
                {"messages": [("user", text)]},
                config={"recursion_limit": 8},
            )
        except Exception as exc:  # 模型网关挂了不能拖垮业务，降级回规则行为
            self.audit.write("agent_error", session=session.session_id,
                             error=f"{type(exc).__name__}: {exc}")
            if parsed.missing:
                session.pending = parsed.as_dict()
                return self._finish(session, text, parsed, "clarify",
                                    self._clarify_text(parsed) + "\n（模型暂不可用，已切换规则模式）",
                                    path="multi_model")
            return self._finish(
                session, text, parsed, "clarify", self._help_text(), path="multi_model"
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
                                path="multi_model")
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
                approver_id: str | None = None) -> dict:
        ticket = self.store.get_ticket(ticket_id)
        if not ticket:
            return {"status": "error", "reply": f"工单 {ticket_id} 不存在", "ticket_id": ticket_id}
        if ticket["status"] != "pending":
            return {"status": "error",
                    "reply": f"工单 {ticket_id} 当前状态为 {ticket['status']}，不可重复处理",
                    "ticket_id": ticket_id}
        if not RiskGate.can_approve(role):
            return {"status": "error", "reply": f"角色 {role} 无审批权限", "ticket_id": ticket_id}
        info = ticket["payload"]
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
                                            to_status="processing", approver=approver):
            return {"status": "error",
                    "reply": f"工单 {ticket_id} 已被其他审批人处理",
                    "ticket_id": ticket_id}

        intent = Intent(info["intent"])
        slots = dict(info["slots"])
        session = self.memory.get(info["session_id"])

        ctx = self._ctx(session, approver, "admin", approver_id)
        outcome = self.multi_agent.execute_approved_ticket(
            ticket_id, intent, slots, session,
            operator=info.get("operator", approver),
            approver=approver,
            role="admin",
            ctx=ctx,
            invoke=self._invoke,
            requested_by_agent=info.get("requested_by_agent", ""),
        )
        result = self._report(ParsedIntent(intent=intent, slots=slots), session,
                              info.get("raw", ""), outcome.payload, ctx,
                              path=outcome.path, trace=outcome.trace,
                              agents=outcome.agents)
        self.store.transition_ticket(
            ticket_id, from_status="processing",
            to_status=("approved" if result["status"] in {"ok", "replayed"}
                       else "rejected" if result["status"] == "rejected"
                       else "failed"),
            approver=approver,
        )
        self.audit.write(
            "approval_done",
            ticket=ticket_id,
            approver=approver,
            operator_id=approver_id,
            role=role,
            status=result["status"],
        )
        result["ticket_id"] = ticket_id
        result["reply"] = f"[审批通过 · {approver}] " + result["reply"]
        session.pending_ticket = None
        return result

    def reject_ticket(self, ticket_id: str, approver: str = "manager",
                     role: str = "supervisor",
                     approver_id: str | None = None) -> dict:
        ticket = self.store.get_ticket(ticket_id)
        if not ticket:
            return {"status": "error", "ticket_id": ticket_id,
                    "reply": f"工单 {ticket_id} 不存在"}
        if ticket.get("status") != "pending":
            return {"status": "error", "ticket_id": ticket_id,
                    "reply": f"工单 {ticket_id} 当前状态为 {ticket['status']}，不可重复处理"}
        if not RiskGate.can_approve(role):
            return {"status": "error", "ticket_id": ticket_id,
                    "reply": f"角色 {role} 无审批权限"}
        info = ticket["payload"]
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
        if not self.store.close_ticket(ticket_id, "rejected", approver):
            return {"status": "error", "ticket_id": ticket_id,
                    "reply": f"工单 {ticket_id} 已被其他审批人处理"}
        self.audit.write(
            "approval_rejected",
            ticket=ticket_id,
            approver=approver,
            operator_id=approver_id,
            role=role,
        )
        return {"status": "rejected", "ticket_id": ticket_id,
                "reply": f"工单 {ticket_id} 已驳回"}

    # ================================================================== 工具调用
    def _ctx(self, session: Session, operator: str, role: str,
             operator_id: str | None = None) -> ToolContext:
        return ToolContext(store=self.store, gate=self.gate, memory=self.memory,
                           audit=self.audit, operator=operator,
                           operator_id=operator_id,
                           session_id=session.session_id, role=role,
                           knowledge=self.knowledge)

    def _invoke(self, ctx: ToolContext, intent: Intent, slots: dict) -> dict:
        if intent is Intent.KNOWLEDGE:
            return self.knowledge.retrieval_payload(
                str(slots.get("query", "")), int(slots.get("top_k", 3))
            )
        tool_name = TOOL_BY_INTENT[intent]
        lc_tool = next(t for t in build_tools(ctx) if t.name == tool_name)
        params = {k: slots[k] for k in TOOL_PARAMS.get(intent, ()) if slots.get(k) is not None}
        return json.loads(lc_tool.invoke(params))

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
        elif status == "blocked":
            reply, status = self._format_blocked(payload), "rejected"
        elif status == "need_approval":
            reply, status = self._format_approval(payload), "need_approval"
        else:
            reply, status = (f"操作未完成：{payload.get('message', '未知错误')}\n"
                             "（未产生任何库存变动）"), "error"
        return self._finish(session, text, parsed, status, reply, risk=payload.get("risk"),
                            results=[payload], verify=payload.get("verify"),
                            path=path, ticket_id=payload.get("ticket_id"),
                            trace=trace, agents=agents)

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
                agents=None) -> dict:
        session.touch(text, reply, parsed.intent.value)
        session.last_slots = dict(parsed.slots)
        self.store.autosave()  # 历史在 touch 之后才产生，这里补一次落盘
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
