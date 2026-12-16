"""工作台业务 API：对话、库存、审批、知识库与兼容审计接口。"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from .. import config
from ..auth import Identity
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
    ChatRequest,
    ChatResponse,
    RejectRequest,
)
from ..services.approval_service import approve_ticket, reject_ticket
from ..services.audit_service import (
    event_visible_to_identity,
    tickets_visible_to_identity,
)
from ..services.catalog_service import tool_catalog
from ..services.session_service import (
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


@router.post("/chat", response_model=ChatResponse)
def chat(
        req: ChatRequest,
        request: Request,
        identity: Identity = Depends(require_identity),
):
    validate_origin(request)
    auth = auth_from(request)
    subject = user_quota_subject(identity)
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
    result = request.app.state.agent.handle(
        req.text,
        server_session_id(identity, req.session_id),
        identity.display_name,
        identity.role,
        operator_id=identity.user_id,
        warehouses=identity.warehouses,
        quota_subject=subject,
    )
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
        request.app.state.agent, req.ticket_id, identity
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
        request.app.state.agent, req.ticket_id, identity
    )
    if status != 200:
        return JSONResponse(status_code=status, content=result)
    return result


@router.get("/history")
def history(
        session_id: str = Query("default", min_length=1, max_length=128),
        identity: Identity = Depends(require_identity),
        request: Request = None,
) -> dict:
    agent = request.app.state.agent
    session = agent.memory.get(server_session_id(identity, session_id))
    return {
        "session_id": session_id,
        "turns": session.turns,
        "history": session.history,
        "pending": session.pending,
        "pending_ticket": session.pending_ticket,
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
        and row["days_to_expire"] <= config.EXPIRY_WARN_DAYS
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
        "expiring": sorted(expiring, key=lambda item: item["days_to_expire"]),
        "tickets": tickets,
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
