"""能力层：LangChain 工具定义。

与手写版的差别：工具用 LangChain 的 @tool + args_schema(pydantic) 定义，
既给确定性路由直调，也作为 create_agent 的 tool-calling 工具集。

关键不变量：风险闸门、幂等、回读校验全部收敛在 _guarded_write 里——
这是唯一的写入咽喉，模型还是规则路由都绕不过去。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable

from langchain_core.tools import StructuredTool, tool
from pydantic import BaseModel, Field

# 允许直接运行本文件（在 IDE 里 Run 这个 .py）：补上包上下文，否则下面的相对导入会抛
# ImportError: attempted relative import with no known parent package
if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from .request_identity import request_key, inventory_expectation

from . import config
from .audit import AuditLog
from .authorization import (
    ApproverAssignmentError,
    prepare_ticket_assignment,
    required_warehouses,
    warehouse_allowed,
)
from .budget import RequestBudget
from .memory import SessionMemory
from .models import Decision, Intent, ParsedIntent
from .risk import RiskGate
from .store import InsufficientStock, Store, WAREHOUSES

WAREHOUSE_DESC = "WH-A / WH-B / WH-C"

TOOL_BY_INTENT = {
    Intent.QUERY_STOCK: "query_stock",
    Intent.ALERT: "stock_alert",
    Intent.KNOWLEDGE: "search_knowledge",
    Intent.TRANSFER: "create_transfer",
    Intent.OUTBOUND: "create_outbound",
    Intent.INBOUND: "create_inbound",
    Intent.STOCKTAKE: "run_stocktake",
}


@dataclass
class ToolContext:
    store: Store
    gate: RiskGate
    memory: SessionMemory
    audit: AuditLog
    operator: str = "system"
    operator_id: str | None = None
    session_id: str = "default"
    role: str = config.DEFAULT_ROLE
    knowledge: Any = None
    warehouses: tuple[str, ...] | None = None
    budget: RequestBudget | None = None
    requested_approver: dict | None = None
    ticket_key: str = ""
    ticket_version: int | None = None
    expectation: dict | None = None


# --------------------------------------------------------------------- 工具函数
def fingerprint(intent_value: str, params: dict) -> str:
    """同一会话内"同一动作"的唯一指纹。TRANSFER 忽略冗余 warehouse（见 README）。"""
    warehouse = None if intent_value == Intent.TRANSFER.value else params.get("warehouse")
    material = json.dumps({
        "intent": intent_value,
        "sku": params.get("sku"),
        "warehouse": warehouse,
        "from_wh": params.get("from_wh"),
        "to_wh": params.get("to_wh"),
        "qty": params.get("qty"),
        "batch": params.get("batch"),
        "counted_qty": params.get("counted_qty"),
        "exp_days": params.get("exp_days"),
    }, sort_keys=True, ensure_ascii=False)
    return hashlib.md5(material.encode("utf-8")).hexdigest()[:12]


def _norm_wh(value: Any) -> str | None:
    """容错归一：'A仓' / 'a' / 'WH-A' / 'WH-A 仓' 都归到 WH-A。模型填参不可信。"""
    if value is None:
        return None
    text = str(value).strip().upper().replace(" ", "").replace("仓库", "仓")
    if text in WAREHOUSES:
        return text
    match = re.fullmatch(r"(?:WH[-_]?)?([ABC])仓?", text)
    return f"WH-{match.group(1)}" if match else text


def _json(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _forbidden_payload(
    tool_name: str,
    intent: Intent,
    slots: dict,
    denied: tuple[str, ...],
) -> str:
    return _json({
        "tool": tool_name,
        "intent": intent.value,
        "slots": slots,
        "status": "forbidden",
        "reasons": ["无权访问仓库：" + "、".join(denied)],
        "message": "仓库访问越权",
    })


# --------------------------------------------------------------------- 写入咽喉
def deliver_audit(store, audit, order, events):
    for kind, fields in events:
        audit.write(kind, critical=True, **fields)
    store.acknowledge_audit(order)


def _guarded_write(ctx: ToolContext, *, tool_name: str, intent: Intent,
                   params: dict, execute: Callable[[], dict]) -> str:
    fp = fingerprint(intent.value, params)
    key = ctx.ticket_key or request_key.get() or f"{ctx.session_id}:{fp}"
    session = ctx.memory.get(ctx.session_id)
    event_warehouses = list(required_warehouses(intent, params))

    owner = uuid.uuid4().hex
    claim, cached = ctx.store.idem_claim(
        key,
        owner,
        time.time(),
        config.IDEM_PROCESSING_LEASE_SECONDS,
    )
    if claim == "replayed" and cached:
        prior = cached["payload"]
        if not prior or "intent" not in prior or "slots" not in prior:
            return _json({"tool": tool_name, "status": "review", "intent": intent.value,
                          "slots": params, "message": "原回执不可用，请核对原单，勿重复提交"})
        if fingerprint(prior["intent"], prior["slots"]) != fp:
            return _json({"tool": tool_name, "status": "blocked",
                          "reasons": ["该请求号已用于其他参数，请查看原单"]})
        ctx.audit.write("idempotent_replay", session=ctx.session_id,
                        operator=ctx.operator, operator_id=ctx.operator_id,
                        role=ctx.role, tool=tool_name,
                        fingerprint=fp, order=cached.get("order_no"),
                        warehouses=event_warehouses)
        replay = dict(cached["payload"])
        replay["status"] = "replayed"
        return _json(replay)
    if claim == "processing":
        lease_until = float((cached or {}).get("lease_until") or 0.0)
        retry_after = max(1, int(lease_until - time.time()) + 1)
        ctx.audit.write("idempotent_processing", session=ctx.session_id,
                        operator=ctx.operator, operator_id=ctx.operator_id,
                        role=ctx.role, tool=tool_name, fingerprint=fp,
                        warehouses=event_warehouses)
        return _json({
            "tool": tool_name,
            "intent": intent.value,
            "slots": params,
            "status": "processing",
            "replayed": True,
            "retry_after_seconds": retry_after,
            "message": "相同操作正在处理中，请勿重复提交",
        })

    parsed = ParsedIntent(intent=intent, slots=dict(params))
    try:
        decision = ctx.gate.precheck(parsed, ctx.role, ctx.warehouses)
        risk = decision.as_dict()
        ctx.audit.write("risk", session=ctx.session_id, operator=ctx.operator,
                        operator_id=ctx.operator_id, role=ctx.role,
                        tool=tool_name, decision=risk,
                        warehouses=event_warehouses)
    except Exception as exc:
        ctx.store.idem_fail(key, owner, f"precheck_error:{type(exc).__name__}")
        raise

    if decision.decision is Decision.FORBIDDEN:
        ctx.store.idem_fail(key, owner, "forbidden")
        ctx.audit.write("warehouse_forbidden", session=ctx.session_id,
                        operator=ctx.operator, operator_id=ctx.operator_id,
                        role=ctx.role, tool=tool_name,
                        reasons=decision.reasons)
        return _json({"tool": tool_name, "intent": intent.value, "slots": params,
                      "status": "forbidden", "reasons": decision.reasons,
                      "risk": risk})
    if decision.decision is Decision.REJECT:
        ctx.store.idem_fail(key, owner, "blocked")
        return _json({"tool": tool_name, "intent": intent.value, "slots": params,
                      "status": "blocked", "reasons": decision.reasons, "risk": risk})
    if decision.decision is Decision.NEED_APPROVAL:
        try:
            assignment = prepare_ticket_assignment(
                ctx.requested_approver, intent, params
            )
        except ApproverAssignmentError as exc:
            ctx.store.idem_fail(key, owner, "approver_ineligible")
            ctx.audit.write(
                "approval_assignee_rejected",
                critical=True,
                operator=ctx.operator,
                operator_id=ctx.operator_id,
                role=ctx.role,
                reason=str(exc),
            )
            return _json({
                "tool": tool_name,
                "intent": intent.value,
                "slots": params,
                "status": "forbidden",
                "reply": str(exc),
                "reasons": [str(exc)],
            })
        ticket_id = ctx.store.create_ticket(
            {
                "intent": intent.value, "slots": dict(params), "role": ctx.role,
                "operator": ctx.operator, "operator_id": ctx.operator_id,
                "session_id": ctx.session_id,
                "reasons": decision.reasons, "tool": tool_name,
            },
            assignment=assignment,
        )
        session.pending_ticket = ticket_id
        try:
            ctx.audit.write("approval_required", session=ctx.session_id, ticket=ticket_id,
                            critical=True,
                            operator=ctx.operator, operator_id=ctx.operator_id,
                            role=ctx.role,
                            reasons=decision.reasons,
                            warehouses=event_warehouses)
        except Exception:
            ctx.store.idem_fail(key, owner, "audit_unavailable")
            raise
        if assignment["assignment_mode"] == "designated":
            ctx.audit.write(
                "approval_assignee_selected",
                critical=True,
                session=ctx.session_id,
                ticket=ticket_id,
                operator=ctx.operator,
                operator_id=ctx.operator_id,
                assigned_approver_id=assignment["assigned_approver_id"],
                assigned_approver_name=assignment["assigned_approver_name"],
                warehouses=event_warehouses,
            )
        ctx.store.idem_fail(key, owner, "need_approval")
        return _json({"tool": tool_name, "intent": intent.value, "slots": params,
                      "status": "need_approval", "ticket_id": ticket_id,
                      "reasons": decision.reasons, "risk": risk,
                      **assignment})

    # 关键写入意图先落审计，再执行库存变动；若主/回退审计都不可用，
    # AuditWriteError 会阻断写入，避免业务成功但完全无记录。
    try:
        ctx.audit.write(
            "write_started",
            critical=True,
            session=ctx.session_id,
            operator=ctx.operator,
            operator_id=ctx.operator_id,
            role=ctx.role,
            tool=tool_name,
            intent=intent.value,
            slots=params,
            fingerprint=fp,
            warehouses=event_warehouses,
        )
    except Exception:
        ctx.store.idem_fail(key, owner, "audit_unavailable")
        raise
    try:
        with ctx.store.inventory_transaction(key, owner, params["sku"], ctx.ticket_version):
            expected = ctx.expectation or inventory_expectation.get()
            if expected:
                from .services.decisions import validate_snapshot
                validate_snapshot(ctx.store, params, expected)
            data = execute()
            verify = ctx.gate.verify_write(intent, params, data)
            if not verify["passed"]:
                raise ValueError("库存校验未通过，已回滚")
            warnings = [c.detail for c in decision.checks if not c.passed and c.level == "warn"]
            payload = {"tool": tool_name, "intent": intent.value, "slots": params,
                       "status": "done", "data": data, "verify": verify,
                       "warnings": warnings, "order_no": data["order_no"], "risk": risk}
            common = dict(session=ctx.session_id, operator=ctx.operator,
                          operator_id=ctx.operator_id, role=ctx.role, tool=tool_name,
                          order=data["order_no"], request_key=key, warehouses=event_warehouses)
            events = [
                ["verify", dict(common, passed=True, checks=verify["checks"], event_id=uuid.uuid4().hex)],
                ["tool_call", dict(common, status="done", event_id=uuid.uuid4().hex)],
            ]
            ctx.store.enqueue_audit(data["order_no"], events)
            if not ctx.store.idem_complete(
                key, owner, {"order_no": data["order_no"], "payload": payload}, time.time()
            ):
                raise ValueError("请求归属已变化，本次写入已撤销")
    except InsufficientStock as exc:
        ctx.store.idem_fail(key, owner, str(exc))
        return _json({"tool": tool_name, "intent": intent.value, "slots": params,
                      "status": "error", "message": str(exc)})
    except (TypeError, ValueError) as exc:
        ctx.store.idem_fail(key, owner, f"参数不合法：{exc}")
        return _json({"tool": tool_name, "intent": intent.value, "slots": params,
                      "status": "error", "message": f"参数不合法：{exc}"})
    except Exception:
        # A connection failure during commit leaves the outcome unknown.
        return _json({"tool": tool_name, "intent": intent.value, "slots": params,
                      "status": "review", "message": "提交结果待核对，请查询原单，勿重复提交"})

    try:
        deliver_audit(ctx.store, ctx.audit, data["order_no"], events)
    except Exception:
        return _json({**payload, "status": "review",
                      "message": f"单据 {data['order_no']} 已入账，审计待核对，请勿重复提交"})
    ctx.memory.mark_fingerprint(session, fp)
    return _json(payload)


# --------------------------------------------------------------------- 输入 schema
class QueryStockInput(BaseModel):
    sku: str | None = Field(default=None, description="SKU 编码或商品名，如 SKU-1001 / 牛奶；不传查全部")
    warehouse: str | None = Field(default=None, description=f"仓库编码，{WAREHOUSE_DESC}；不传查全部仓库")


class AlertInput(BaseModel):
    days: int = Field(default=config.EXPIRY_WARN_DAYS, gt=0, le=3650,
                      description="临期预警窗口天数，默认 30")


class TransferInput(BaseModel):
    sku: str = Field(description="SKU 编码或商品名")
    from_wh: str = Field(description=f"调出仓，{WAREHOUSE_DESC}")
    to_wh: str = Field(description=f"调入仓，{WAREHOUSE_DESC}")
    qty: int = Field(description="数量，正整数（箱）", gt=0)
    batch: str | None = Field(default=None, description="可选，指定批次号；不传按 FEFO 自动选")


class OutboundInput(BaseModel):
    sku: str = Field(description="SKU 编码或商品名")
    warehouse: str = Field(description=f"出库仓，{WAREHOUSE_DESC}")
    qty: int = Field(description="数量，正整数（箱）", gt=0)
    batch: str | None = Field(default=None, description="可选，指定批次号")


class InboundInput(BaseModel):
    sku: str = Field(description="SKU 编码或商品名")
    warehouse: str = Field(description=f"入库仓，{WAREHOUSE_DESC}")
    qty: int = Field(description="数量，正整数（箱）", gt=0)
    batch: str | None = Field(default=None, description="可选，批次号；不传自动生成")
    exp_days: int = Field(default=180, gt=0, le=3650, description="保质期天数，默认 180")


class StocktakeInput(BaseModel):
    warehouse: str = Field(description=f"盘点仓，{WAREHOUSE_DESC}")
    sku: str | None = Field(default=None, description="可选，SKU 编码或商品名")
    counted_qty: int | None = Field(default=None, ge=0,
                                    description="实盘数量；不传则只输出账面清单，不调账")


# --------------------------------------------------------------------- 工具工厂
def build_tools(ctx: ToolContext) -> list[StructuredTool]:
    store = ctx.store

    def _sku(value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        if text.upper() in store.catalog:
            return text.upper()
        return store.find_sku(text)

    def _line_payload(line, info):
        days = line.days_to_expire()
        return {"sku": line.sku, "name": info.name if info else line.sku,
                "warehouse": line.warehouse, "batch": line.batch, "qty": line.qty,
                "unit": info.unit if info else "件",
                "exp_date": line.exp_date.isoformat() if line.exp_date else None,
                "days_to_expire": days,
                "urgent": days is not None and days <= config.EXPIRY_URGENT_DAYS}

    @tool("query_stock", description="查询库存，按批次展开并含效期。只读操作，无风险。",
          args_schema=QueryStockInput)
    def query_stock(sku: str | None = None, warehouse: str | None = None) -> str:
        sku_code = _sku(sku)
        wh = _norm_wh(warehouse)
        if sku and not sku_code:
            return _json({"tool": "query_stock", "intent": Intent.QUERY_STOCK.value,
                          "status": "error", "message": f"无法识别商品：{sku}"})
        if warehouse and wh not in WAREHOUSES:
            return _json({"tool": "query_stock", "intent": Intent.QUERY_STOCK.value,
                          "status": "error", "message": f"仓库不存在：{warehouse}"})
        if ctx.warehouses is not None and not ctx.warehouses:
            return _forbidden_payload(
                "query_stock", Intent.QUERY_STOCK,
                {"sku": sku_code, "warehouse": wh}, ("全部仓库",),
            )
        if warehouse and not warehouse_allowed(ctx.warehouses, wh):
            return _forbidden_payload(
                "query_stock", Intent.QUERY_STOCK,
                {"sku": sku_code, "warehouse": wh}, (wh or "",),
            )
        rows = [
            _line_payload(line, store.sku_info(line.sku))
            for line in store.lines(sku_code, wh)
            if warehouse_allowed(ctx.warehouses, line.warehouse)
        ]
        totals: dict[str, int] = {}
        for row in rows:
            totals[row["sku"]] = totals.get(row["sku"], 0) + row["qty"]
        return _json({"tool": "query_stock", "intent": Intent.QUERY_STOCK.value,
                      "status": "done",
                      "data": {"rows": rows, "total": sum(totals.values()), "by_sku": totals}})

    @tool("stock_alert", description="扫描临期批次和低于安全库存的商品。只读操作。",
          args_schema=AlertInput)
    def stock_alert(days: int = config.EXPIRY_WARN_DAYS) -> str:
        if ctx.warehouses is not None and not ctx.warehouses:
            return _forbidden_payload(
                "stock_alert", Intent.ALERT, {"days": int(days)}, ("全部仓库",)
            )
        expiring, low = [], []
        totals_by_stock: dict[tuple[str, str], int] = {}
        for line in store.lines():
            if not warehouse_allowed(ctx.warehouses, line.warehouse):
                continue
            key = (line.sku, line.warehouse)
            totals_by_stock[key] = totals_by_stock.get(key, 0) + line.qty
            if line.qty <= 0:
                continue
            row = _line_payload(line, store.sku_info(line.sku))
            if row["days_to_expire"] is not None and row["days_to_expire"] <= days:
                expiring.append(row)
        for (sku, wh), total in totals_by_stock.items():
            info = store.sku_info(sku)
            if not info:
                continue
            safety = config.SAFETY_STOCK.get(sku, config.DEFAULT_SAFETY_STOCK)
            if total < safety:
                low.append({"sku": sku, "name": info.name, "warehouse": wh,
                            "qty": total, "safety": safety, "gap": safety - total})
        return _json({"tool": "stock_alert", "intent": Intent.ALERT.value, "status": "done",
                      "data": {"expiring": expiring, "low_stock": low,
                               "window_days": int(days)}})

    @tool("create_transfer", description="创建跨仓调拨单。写操作：自动过风险闸门、幂等去重、FEFO 选批次、执行后回读校验。",
          args_schema=TransferInput)
    def create_transfer(sku: str, from_wh: str, to_wh: str, qty: int,
                        batch: str | None = None) -> str:
        params = {"sku": _sku(sku), "from_wh": _norm_wh(from_wh),
                  "to_wh": _norm_wh(to_wh), "qty": int(qty), "batch": batch}
        if not params["sku"]:
            return _json({"tool": "create_transfer", "intent": Intent.TRANSFER.value,
                          "slots": params, "status": "error",
                          "message": f"无法识别商品：{sku}"})
        return _guarded_write(
            ctx, tool_name="create_transfer", intent=Intent.TRANSFER, params=params,
            execute=lambda: store.apply_transfer(
                sku=params["sku"], from_wh=params["from_wh"], to_wh=params["to_wh"],
                qty=params["qty"], batch=params["batch"],
                operator=ctx.operator, idem_key=ctx.ticket_key or request_key.get() or ctx.session_id),
        )

    @tool("create_outbound", description="创建出库单。写操作：自动过风险闸门、幂等去重、FEFO 选批次、回读校验。",
          args_schema=OutboundInput)
    def create_outbound(sku: str, warehouse: str, qty: int,
                        batch: str | None = None) -> str:
        params = {"sku": _sku(sku), "warehouse": _norm_wh(warehouse),
                  "qty": int(qty), "batch": batch}
        if not params["sku"]:
            return _json({"tool": "create_outbound", "intent": Intent.OUTBOUND.value,
                          "slots": params, "status": "error",
                          "message": f"无法识别商品：{sku}"})
        return _guarded_write(
            ctx, tool_name="create_outbound", intent=Intent.OUTBOUND, params=params,
            execute=lambda: store.apply_outbound(
                sku=params["sku"], warehouse=params["warehouse"], qty=params["qty"],
                batch=params["batch"], operator=ctx.operator, idem_key=ctx.ticket_key or request_key.get() or ctx.session_id),
        )

    @tool("create_inbound", description="创建入库单。写操作：自动过风险闸门与幂等去重。",
          args_schema=InboundInput)
    def create_inbound(sku: str, warehouse: str, qty: int, batch: str | None = None,
                       exp_days: int = 180) -> str:
        params = {"sku": _sku(sku), "warehouse": _norm_wh(warehouse),
                  "qty": int(qty), "batch": batch, "exp_days": int(exp_days)}
        if not params["sku"]:
            return _json({"tool": "create_inbound", "intent": Intent.INBOUND.value,
                          "slots": params, "status": "error",
                          "message": f"无法识别商品：{sku}"})
        return _guarded_write(
            ctx, tool_name="create_inbound", intent=Intent.INBOUND, params=params,
            execute=lambda: store.apply_inbound(
                sku=params["sku"], warehouse=params["warehouse"], qty=params["qty"],
                batch=params["batch"], exp_days=params["exp_days"],
                operator=ctx.operator, idem_key=ctx.ticket_key or request_key.get() or ctx.session_id),
        )

    @tool("run_stocktake", description="盘点。不传实盘数量则输出账面清单；传了则生成盘盈亏并调账。",
          args_schema=StocktakeInput)
    def run_stocktake(warehouse: str, sku: str | None = None,
                      counted_qty: int | None = None) -> str:
        wh = _norm_wh(warehouse)
        sku_code = _sku(sku)
        counted = int(counted_qty) if counted_qty is not None else None

        if wh not in WAREHOUSES:
            return _json({"tool": "run_stocktake", "intent": Intent.STOCKTAKE.value,
                          "status": "error", "message": f"仓库不存在：{warehouse}"})
        if sku and not sku_code:
            return _json({"tool": "run_stocktake", "intent": Intent.STOCKTAKE.value,
                          "status": "error", "message": f"无法识别商品：{sku}"})
        if counted is None:
            # 只读盘点清单不应进入写入咽喉，也不应占用幂等指纹。
            if ctx.warehouses is not None and not ctx.warehouses:
                return _forbidden_payload(
                    "run_stocktake", Intent.STOCKTAKE,
                    {"warehouse": wh, "sku": sku_code}, ("全部仓库",),
                )
            if not warehouse_allowed(ctx.warehouses, wh):
                return _forbidden_payload(
                    "run_stocktake", Intent.STOCKTAKE,
                    {"warehouse": wh, "sku": sku_code}, (wh,),
                )
            rows = [_line_payload(line, store.sku_info(line.sku))
                    for line in store.lines(sku_code, wh)]
            return _json({"tool": "run_stocktake", "intent": Intent.STOCKTAKE.value,
                          "status": "done",
                          "data": {"mode": "book_list", "warehouse": wh, "rows": rows}})
        return _guarded_write(ctx, tool_name="run_stocktake", intent=Intent.STOCKTAKE,
                              params={"warehouse": wh, "sku": sku_code,
                                      "counted_qty": counted},
                              execute=lambda: store.apply_stocktake(
                                  warehouse=wh, sku=sku_code, counted_qty=counted,
                                  operator=ctx.operator, idem_key=ctx.ticket_key or request_key.get() or ctx.session_id))

    return [query_stock, stock_alert, create_transfer, create_outbound,
            create_inbound, run_stocktake]
