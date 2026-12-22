"""审批 HTTP 适配服务：身份只取已验证 Identity。"""
from __future__ import annotations

from ..auth import Identity
from ..schemas.api import ApprovalDecision


def approve_ticket(
    agent,
    ticket_id: str,
    identity: Identity,
    *,
    comment: str | None = None,
    expected_version: int | None = None,
) -> tuple[int, dict]:
    result = agent.approve(
        ticket_id,
        approver=identity.display_name,
        role=identity.role,
        approver_id=identity.user_id,
        warehouses=identity.warehouses,
        comment=comment,
        expected_version=expected_version,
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
    if decision.status == "conflict":
        return 409, result
    return 200, result


def reject_ticket(
    agent,
    ticket_id: str,
    identity: Identity,
    *,
    comment: str | None = None,
    expected_version: int | None = None,
) -> tuple[int, dict]:
    result = agent.reject_ticket(
        ticket_id,
        approver=identity.display_name,
        role=identity.role,
        approver_id=identity.user_id,
        warehouses=identity.warehouses,
        comment=comment,
        expected_version=expected_version,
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
    if decision.status == "conflict":
        return 409, result
    return 200, result


def recover_stale_tickets(store, audit):
    from datetime import datetime, timedelta

    cutoff = (datetime.now() - timedelta(minutes=5)).isoformat(timespec="seconds")
    for row in store.stale_tickets(cutoff):
        ticket_id = row["ticket_id"]
        # Fence the old executor first. The state change and the inventory transaction
        # contend for the same ticket lock, so the following read sees a settled receipt.
        if not store.transition_ticket(ticket_id, from_status="processing", to_status="review",
                                       approver=row["approver"] or "系统",
                                       expected_version=row["version"]):
            continue
        key = "ticket/" + ticket_id
        receipt = store.idem_get(key) or {}
        payload = receipt.get("payload") or {}
        data = payload.get("data") or {}
        matched = (receipt.get("order_no") and receipt["order_no"] == data.get("order_no")
                   and payload.get("verify", {}).get("passed") and store.verify_receipt(key, data))
        audit.write("approval_timeout", critical=True, ticket=ticket_id, order=receipt.get("order_no"),
                    status="approved" if matched else "review")
        if matched:
            store.transition_ticket(ticket_id, from_status="review", to_status="approved",
                                    approver=row["approver"] or "系统", expected_version=row["version"] + 1)
