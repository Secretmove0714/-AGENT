"""主管审批中心页面入口与收件箱 API。"""
from __future__ import annotations

from typing import Literal
from datetime import datetime
from ..schemas.api import ApproveRequest
from ..dependencies import validate_origin
from ..authorization import unauthorized_warehouses

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse

from ..auth import Identity
from ..dependencies import require_supervisor
from ..services.approval_inbox_service import (
    approval_inbox_payload,
    approval_summary_payload,
)
from ..services.session_service import no_store

router = APIRouter()


@router.get("/approvals", include_in_schema=False)
def approvals_page(
    _: Identity = Depends(require_supervisor),
):
    return RedirectResponse("/?open=approvals", status_code=303)


@router.get("/approvals/inbox")
def approvals_inbox(
    request: Request,
    scope: Literal[
        "pending_for_me",
        "unassigned",
        "pending_all",
        "processing",
        "review",
        "approved",
        "rejected",
        "failed",
        "processed",
        "all",
    ] = Query("pending_for_me"),
    q: str | None = Query(None, max_length=200),
    warehouse: str | None = Query(None, max_length=16),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    identity: Identity = Depends(require_supervisor),
) -> JSONResponse:
    payload = approval_inbox_payload(
        request.app.state.agent,
        identity,
        scope=scope,
        q=q,
        warehouse=warehouse,
        page=page,
        page_size=page_size,
    )
    return no_store(JSONResponse(payload))


@router.get("/approvals/summary")
def approvals_summary(
    request: Request,
    identity: Identity = Depends(require_supervisor),
) -> JSONResponse:
    return no_store(JSONResponse(
        approval_summary_payload(request.app.state.agent, identity)
    ))

@router.post("/reconcile")
def reconcile(req: ApproveRequest, request: Request, identity: Identity = Depends(require_supervisor)):
    """Resolve only from a durable matching receipt. Never run an inventory tool here."""
    validate_origin(request)
    agent = request.app.state.agent
    ticket = agent.store.get_ticket(req.ticket_id)
    if not ticket:
        return JSONResponse(status_code=404, content={"reply": "工单不存在"})
    info = ticket["payload"]
    if (unauthorized_warehouses(identity.warehouses, info["intent"], info["slots"])
            or info.get("operator") == identity.display_name
            or (identity.user_id and info.get("operator_id") == identity.user_id)
            or (ticket.get("assignment_mode") == "designated"
                and ticket.get("assigned_approver_id") != identity.user_id)):
        return JSONResponse(status_code=403, content={"reply": "无权核对此工单"})
    if not (req.comment or "").strip() or req.expected_version != ticket["version"]:
        return JSONResponse(status_code=409, content={"reply": "请刷新工单并填写核对依据"})
    status = ticket["status"]
    if status == "processing":
        elapsed = datetime.now() - datetime.fromisoformat(ticket["updated_at"] or ticket["created_at"])
        if elapsed.total_seconds() < 300:
            return JSONResponse(status_code=409, content={"reply": "处理中未满五分钟，请稍候"})
    elif status != "review":
        return JSONResponse(status_code=409, content={"reply": "工单状态已变化"})
    key = "ticket/" + req.ticket_id
    receipt = agent.store.idem_get(key) or {}
    payload = receipt.get("payload") or {}
    data = payload.get("data") or {}
    matched = bool(receipt.get("order_no") and receipt["order_no"] == data.get("order_no")
                   and payload.get("verify", {}).get("passed")
                   and agent.store.verify_receipt(key, data))
    target = "approved" if matched else "review"
    # Only a fenced executor using the new atomic receipt protocol is safe to retry.
    if (status == "review" and info.get("atomic_receipt") and not receipt.get("order_no")
            and not payload and receipt.get("status") != "completed"):
        target = "pending"
    agent.audit.write("approval_reconcile", critical=True, operator=identity.display_name,
                      operator_id=identity.user_id, ticket=req.ticket_id, comment=req.comment,
                      order=receipt.get("order_no"), target=target,
                      warehouses=list(identity.effective_warehouses))
    if not agent.store.transition_ticket(req.ticket_id, from_status=status, to_status=target,
                                         approver=identity.display_name, approver_id=identity.user_id,
                                         comment=req.comment, expected_version=req.expected_version):
        return JSONResponse(status_code=409, content={"reply": "工单已变化，请刷新"})
    return {"status": target, "reply": (f"原单 {receipt['order_no']} 核对通过，未重复入账"
                                      if matched else "已确认未入账，恢复待审批，请重新审核"
                                      if target == "pending" else "单据或流水证据不足，保留待核对状态")}
