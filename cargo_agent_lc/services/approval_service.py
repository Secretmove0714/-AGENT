"""审批 HTTP 适配服务：身份只取已验证 Identity。"""
from __future__ import annotations

from ..auth import Identity
from ..schemas.api import ApprovalDecision


def approve_ticket(agent, ticket_id: str, identity: Identity) -> tuple[int, dict]:
    result = agent.approve(
        ticket_id,
        approver=identity.display_name,
        role=identity.role,
        approver_id=identity.user_id,
        warehouses=identity.warehouses,
    )
    decision = ApprovalDecision(
        ticket_id=ticket_id,
        status=str(result.get("status") or "error"),
        approver=identity.display_name,
        approved=result.get("status") in {"ok", "replayed"},
        reply=str(result.get("reply") or ""),
    )
    if decision.status == "forbidden":
        return 403, result
    return 200, result


def reject_ticket(agent, ticket_id: str, identity: Identity) -> tuple[int, dict]:
    result = agent.reject_ticket(
        ticket_id,
        approver=identity.display_name,
        role=identity.role,
        approver_id=identity.user_id,
        warehouses=identity.warehouses,
    )
    decision = ApprovalDecision(
        ticket_id=ticket_id,
        status=str(result.get("status") or "error"),
        approver=identity.display_name,
        approved=False,
        reply=str(result.get("reply") or ""),
    )
    if decision.status == "forbidden":
        return 403, result
    return 200, result
