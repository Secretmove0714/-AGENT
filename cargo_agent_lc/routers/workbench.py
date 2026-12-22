"""工作台业务 API：对话、库存、审批、知识库与兼容审计接口。"""
from __future__ import annotations

from datetime import date
from hashlib import sha256
from pathlib import Path
from re import fullmatch
from uuid import uuid4

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from .. import config
from ..authorization import unauthorized_warehouses
from ..request_identity import request_key, approval_id, repeat_authorization
from ..services.planning import Scenario, calculate
from ..auth import ApproverSelectionError, Identity
from ..dependencies import (
    auth_from,
    optional_identity,
    require_identity,
    require_supervisor,
    validate_origin,
)
from ..network import client_ip
from ..schemas.api import (
    ApproveRequest,
    AssignApproverRequest,
    ChatRequest,
    ChatResponse,
    RejectRequest,
)
from ..services.approval_service import approve_ticket, reject_ticket
from ..services.approver_service import (
    eligible_approvers_payload,
    reassign_ticket,
    resolve_requested_approver,
)
from ..services.audit_service import (
    event_visible_to_identity,
    tickets_visible_to_identity,
)
from ..services.catalog_service import tool_catalog
from ..services.collaboration_service import collaboration_payload
from ..services.session_service import (
    actor_scope,
    consume_quota,
    no_store,
    server_session_id,
    user_quota_subject,
)
from ..store import WAREHOUSES

router = APIRouter()
STATIC_DIR = Path(__file__).resolve().parents[2] / "static"


@router.get("/", include_in_schema=False)
def index(request: Request):
    if optional_identity(request) is None:
        return RedirectResponse("/login", status_code=303)
    return no_store(FileResponse(STATIC_DIR / "index.html"))


@router.get("/agents")
def agents(_: Identity = Depends(require_identity), request: Request = None) -> dict:
    catalog = request.app.state.agent.multi_agent.agent_catalog()
    return {"count": len(catalog), "agents": catalog}


@router.get("/tools")
def tools(_: Identity = Depends(require_identity), request: Request = None) -> list[dict]:
    return tool_catalog(request.app.state.agent)


@router.get("/knowledge/status")
def knowledge_status(
        _: Identity = Depends(require_identity),
        request: Request = None,
) -> dict:
    return request.app.state.agent.knowledge.status()


@router.get("/knowledge/search")
def knowledge_search(
        q: str = Query(min_length=1, max_length=500),
        top_k: int = Query(3, ge=1, le=8),
        identity: Identity = Depends(require_identity),
        request: Request = None,
) -> dict:
    consume_quota(
        auth_from(request),
        bucket="knowledge",
        subject=user_quota_subject(identity),
        limit=config.KNOWLEDGE_QUOTA_PER_MINUTE,
    )
    return request.app.state.agent.knowledge.retrieval_payload(q, top_k)


@router.post("/knowledge/reload")
def knowledge_reload(
        request: Request,
        identity: Identity = Depends(require_supervisor),
) -> dict:
    validate_origin(request)
    consume_quota(
        auth_from(request),
        bucket="knowledge_reload",
        subject=user_quota_subject(identity),
        limit=config.KNOWLEDGE_QUOTA_PER_MINUTE,
    )
    return request.app.state.agent.knowledge.reload()


@router.get("/knowledge/evaluation")
def knowledge_evaluation(
        request: Request,
        _: Identity = Depends(require_supervisor),
) -> dict:
    return request.app.state.agent.knowledge.evaluate()


@router.get("/approvers/eligible")
def eligible_approvers(
        request: Request,
        warehouses: str | None = Query(None, max_length=64),
        identity: Identity = Depends(require_identity),
) -> dict:
    return eligible_approvers_payload(
        auth_from(request),
        identity,
        warehouses,
    )


def _receipt(store, key, identity):
    ticket = store.get_ticket(approval_id(key))
    try:
        saved = None if ticket else store.idem_get(key)
    except TimeoutError:
        return {"status": "review", "intent": "unknown", "slots": {}, "path": "receipt",
                "reply": "查询回执超时，请稍后核对原单，未重复提交。"}
    if ticket:
        original = ticket["payload"]
        label = {"pending": "待审批", "processing": "处理中", "approved": "已通过",
                 "review": "待核对", "rejected": "已驳回", "failed": "未完成"}.get(ticket["status"], "未知")
        result = {"status": "need_approval" if ticket["status"] == "pending" else ticket["status"],
                  "ticket_id": ticket["ticket_id"],
                  "reply": f"原工单 {ticket['ticket_id']}，当前状态为{label}。"}
    elif saved and saved.get("order_no"):
        original = saved.get("payload")
        if not original or "intent" not in original:
            return {"status": "review", "intent": "unknown", "slots": {}, "path": "receipt",
                    "reply": "原单回执暂时无法读取，请核对后再操作，未重复提交。"}
        result = {"status": "replayed", "results": [original],
                  "reply": f"已入账，原单号 {saved['order_no']}，未重复执行。"}
    else:
        return None
    if unauthorized_warehouses(identity.warehouses, original["intent"], original["slots"]):
        return {"status": "forbidden", "reply": "无权查看原单"}
    return {**result, "intent": original["intent"], "slots": original["slots"],
            "path": "receipt", "replayed": True}


@router.get("/receipts/{request_id}")
def receipt(request_id: str, request: Request, identity: Identity = Depends(require_identity)):
    if not fullmatch(r"[A-Za-z0-9_-]{8,80}", request_id):
        return JSONResponse(status_code=400, content={"reply": "请求号格式错误"})
    key = f"req/{actor_scope(identity)}/{request_id}"
    result = _receipt(request.app.state.agent.store, key, identity)
    return no_store(JSONResponse(content=result or {
        "status": "review", "reply": "尚未查到单据，请稍后核对，勿重复提交。"
    }, status_code=403 if result and result["status"] == "forbidden" else 200))


@router.post("/chat", response_model=ChatResponse)
def chat(
        req: ChatRequest,
        request: Request,
        identity: Identity = Depends(require_identity),
):
    validate_origin(request)
    auth = auth_from(request)
    subject = user_quota_subject(identity)
    try:
        requested_approver = resolve_requested_approver(
            auth,
            identity,
            req.approver_id,
        )
    except ApproverSelectionError as exc:
        return no_store(JSONResponse(
            status_code=exc.status_code,
            content={"status": "forbidden", "reply": exc.reply},
        ))
    consume_quota(
        auth,
        bucket="chat_user",
        subject=subject,
        limit=config.CHAT_QUOTA_PER_MINUTE,
    )
    consume_quota(
        auth,
        bucket="chat_session",
        subject=f"{subject}:{req.session_id}",
        limit=config.CHAT_SESSION_QUOTA_PER_MINUTE,
    )
    consume_quota(
        auth,
        bucket="chat_ip",
        subject=f"ip:{client_ip(request)}",
        limit=config.CHAT_QUOTA_PER_MINUTE,
    )
    key = f"req/{actor_scope(identity)}/{req.request_id}" if req.request_id else ""
    store = request.app.state.agent.store
    if key:
        binding = key + "/binding"
        digest = sha256(req.model_dump_json(exclude={"repeat_of", "repeat_reason"}).encode()).hexdigest()
        fields = {k: sha256(str(v).encode()).hexdigest() for k, v in
                  req.model_dump(exclude={"repeat_of", "repeat_reason", "request_id"}).items()}
        owner = uuid4().hex
        state, previous = store.idem_claim(binding, owner)
        if state == "claimed":
            if not store.idem_complete(binding, owner, {"payload": {"digest": digest, "fields": fields}}):
                return JSONResponse(status_code=409, content={"reply": "请求号绑定失败"})
        elif state != "replayed" or previous["payload"].get("digest") != digest:
            bound = ((previous or {}).get("payload") or {}).get("fields", {})
            labels = {"text": "业务指令", "session_id": "会话", "approver_id": "指定审批人"}
            changes = [labels.get(k, k) for k, v in fields.items() if k in bound and bound[k] != v]
            detail = "，已变化字段为" + "、".join(changes) if changes else ""
            return JSONResponse(status_code=409, content={"reply": "请求号已占用，请核对原请求"+detail})
        existing = _receipt(store, key, identity)
        if existing:
            if existing["status"] == "forbidden":
                return JSONResponse(status_code=403, content=existing)
            return {**existing, "session_id": server_session_id(identity, req.session_id),
                    "request_id": req.request_id}
    authorization = repeat_authorization.set((req.repeat_of, (req.repeat_reason or "").strip()))
    token = request_key.set(key)
    try:
        result = request.app.state.agent.handle(
            req.text,
            server_session_id(identity, req.session_id),
            identity.display_name,
            identity.role,
            operator_id=identity.user_id,
            warehouses=identity.warehouses,
            quota_subject=subject,
            requested_approver=requested_approver,
        )
    finally:
        repeat_authorization.reset(authorization)
        request_key.reset(token)
    if key:
        result["request_id"] = req.request_id
    if result.get("trace"):
        request.state.trace_id = result["trace"][0].get("trace_id")
    if result.get("status") == "forbidden":
        return JSONResponse(status_code=403, content=result)
    return result


@router.post("/approve")
def approve(
        req: ApproveRequest,
        request: Request,
        identity: Identity = Depends(require_supervisor),
) -> dict:
    validate_origin(request)
    status, result = approve_ticket(
        request.app.state.agent,
        req.ticket_id,
        identity,
        comment=req.comment,
        expected_version=req.expected_version,
    )
    if status != 200:
        return JSONResponse(status_code=status, content=result)
    return result


@router.post("/reject")
def reject(
        req: RejectRequest,
        request: Request,
        identity: Identity = Depends(require_supervisor),
) -> dict:
    validate_origin(request)
    status, result = reject_ticket(
        request.app.state.agent,
        req.ticket_id,
        identity,
        comment=req.comment,
        expected_version=req.expected_version,
    )
    if status != 200:
        return JSONResponse(status_code=status, content=result)
    return result


@router.post("/tickets/{ticket_id}/assign")
def assign_ticket(
        ticket_id: str,
        req: AssignApproverRequest,
        request: Request,
        identity: Identity = Depends(require_supervisor),
):
    validate_origin(request)
    status, result = reassign_ticket(
        request.app.state.agent,
        auth_from(request),
        ticket_id=ticket_id,
        identity=identity,
        approver_id=req.approver_id,
        expected_version=req.expected_version,
        reason=req.reason,
    )
    return no_store(JSONResponse(status_code=status, content=result))


@router.get("/history")
def history(
        session_id: str = Query("default", min_length=1, max_length=128),
        identity: Identity = Depends(require_identity),
        request: Request = None,
) -> dict:
    agent = request.app.state.agent
    session = agent.memory.get(server_session_id(identity, session_id), refresh=True)
    pending_detail = (
        agent.store.get_ticket(session.pending_ticket)
        if session.pending_ticket
        else None
    )
    return {
        "session_id": session_id,
        "turns": session.turns,
        "history": session.history,
        "pending": session.pending,
        "pending_ticket": session.pending_ticket,
        "pending_ticket_detail": pending_detail,
    }


@router.get("/stock")
def stock(
        sku: str | None = Query(None, description="按 SKU 过滤，如 SKU-1001"),
        warehouse: str | None = Query(None, description="按仓库过滤，如 WH-A"),
        identity: Identity = Depends(require_identity),
        request: Request = None,
) -> dict:
    agent = request.app.state.agent
    if identity.warehouses is not None and not identity.warehouses:
        return JSONResponse(
            status_code=403,
            content={"status": "forbidden", "reply": "当前账号未分配任何仓库权限"},
        )
    if (
        warehouse
        and identity.warehouses is not None
        and warehouse not in identity.warehouses
    ):
        return JSONResponse(
            status_code=403,
            content={"status": "forbidden", "reply": f"无权访问仓库：{warehouse}"},
        )
    rows = []
    for line in agent.store.lines():
        if sku and line.sku != sku:
            continue
        if warehouse and line.warehouse != warehouse:
            continue
        if identity.warehouses is not None and line.warehouse not in identity.warehouses:
            continue
        info = agent.store.sku_info(line.sku)
        if line.qty <= 0:
            continue
        rows.append({
            "sku": line.sku,
            "name": info.name if info else line.sku,
            "warehouse": line.warehouse,
            "batch": line.batch,
            "qty": line.qty,
            "expiry": str(line.exp_date),
        })
    return {"count": len(rows), "rows": rows}


@router.get("/dashboard")
def dashboard(
        identity: Identity = Depends(require_identity),
        request: Request = None,
) -> dict:
    agent = request.app.state.agent
    if identity.warehouses is not None and not identity.warehouses:
        return JSONResponse(
            status_code=403,
            content={"status": "forbidden", "reply": "当前账号未分配任何仓库权限"},
        )
    rows: list[dict] = []
    totals_by_stock: dict[tuple[str, str], int] = {}
    for line in agent.store.lines():
        if line.qty <= 0:
            continue
        if identity.warehouses is not None and line.warehouse not in identity.warehouses:
            continue
        info = agent.store.sku_info(line.sku)
        days = line.days_to_expire()
        rows.append({
            "sku": line.sku,
            "name": info.name if info else line.sku,
            "unit": info.unit if info else "件",
            "category": info.category if info else "未分类",
            "warehouse": line.warehouse,
            "warehouse_name": WAREHOUSES.get(line.warehouse, line.warehouse),
            "batch": line.batch,
            "qty": line.qty,
            "expiry": line.exp_date.isoformat() if line.exp_date else None,
            "days_to_expire": days,
            "urgent": days is not None and days <= config.EXPIRY_URGENT_DAYS,
        })
        key = (line.sku, line.warehouse)
        totals_by_stock[key] = totals_by_stock.get(key, 0) + line.qty

    expiring = [
        row for row in rows
        if row["days_to_expire"] is not None
        and 0 <= row["days_to_expire"] <= config.EXPIRY_WARN_DAYS
    ]
    low_stock = []
    for (sku, wh), qty in totals_by_stock.items():
        safety = config.SAFETY_STOCK.get(sku, config.DEFAULT_SAFETY_STOCK)
        if qty < safety:
            info = agent.store.sku_info(sku)
            low_stock.append({
                "sku": sku,
                "name": info.name if info else sku,
                "warehouse": wh,
                "warehouse_name": WAREHOUSES.get(wh, wh),
                "qty": qty,
                "safety": safety,
                "gap": safety - qty,
            })
    tickets = tickets_visible_to_identity(agent.store.pending_tickets(), identity)
    return {
        "as_of": date.today().isoformat(),
        "summary": {
            "sku_count": len({row["sku"] for row in rows}),
            "category_count": len({row["category"] for row in rows}),
            "warehouse_count": len({row["warehouse"] for row in rows}),
            "total_qty": sum(row["qty"] for row in rows),
            "low_stock_count": len(low_stock),
            "expiring_count": len(expiring),
            "urgent_count": sum(1 for row in expiring if row["urgent"]),
            "pending_ticket_count": len(tickets),
        },
        "rows": rows,
        "low_stock": sorted(low_stock, key=lambda item: (item["warehouse"], item["sku"])),
        "expired": [r for r in rows if (r["days_to_expire"] or 0) < 0],
        "undated": [r for r in rows if r["days_to_expire"] is None],
        "expiring": sorted(expiring, key=lambda item: item["days_to_expire"]),
        "tickets": tickets,
        "collaboration": collaboration_payload(
            agent,
            auth_from(request),
            identity,
        ),
    }


@router.get("/tickets")
def tickets(
        identity: Identity = Depends(require_identity),
        request: Request = None,
) -> dict:
    open_items = tickets_visible_to_identity(
        request.app.state.agent.store.pending_tickets(),
        identity,
    )
    return {"count": len(open_items), "rows": open_items}


@router.get("/tickets/history")
def ticket_history(
        limit: int = Query(100, ge=1, le=500),
        identity: Identity = Depends(require_identity),
        request: Request = None,
) -> dict:
    all_tickets = request.app.state.agent.store.list_tickets(limit=None)
    visible = tickets_visible_to_identity(all_tickets, identity)[:limit]
    return {"count": len(visible), "rows": visible}


@router.get("/audit")
def audit(
        limit: int = Query(20, ge=1, le=500),
        identity: Identity = Depends(require_identity),
        request: Request = None,
) -> list[dict]:
    return [
        event
        for event in request.app.state.agent.audit.recent(limit)
        if event_visible_to_identity(event, identity)
    ]

@router.post("/planning/scenario")
def scenario(req: Scenario, request: Request, identity: Identity = Depends(require_supervisor)):
    validate_origin(request)
    store = request.app.state.agent.store
    if any(w not in identity.effective_warehouses for w in (req.warehouse, req.target) if w is not None):
        return JSONResponse(status_code=403, content={"reply": "仓库不在授权范围内"})
    if req.day and req.day > date.today():
        return JSONResponse(status_code=422, content={"reply": "不能查询未来的日报"})
    if not store.sku_info(req.sku) or req.target == req.warehouse:
        return JSONResponse(status_code=422, content={"reply": "请检查商品与目标仓"})
    return no_store(JSONResponse(content=calculate(store, req)))
