"""审批人资格解析、查询和工单改派服务。"""
from __future__ import annotations

from ..auth import (
    ApproverSelectionError,
    AuthManager,
    Identity,
)
from ..authorization import ApproverAssignmentError, prepare_ticket_assignment
from ..store import WAREHOUSES


def parse_warehouse_filter(value: str | None) -> tuple[str, ...]:
    if not value:
        return ()
    selected: list[str] = []
    for item in value.split(","):
        warehouse = item.strip().upper()
        if warehouse in WAREHOUSES and warehouse not in selected:
            selected.append(warehouse)
    return tuple(selected)


def eligible_approvers_payload(
    auth: AuthManager,
    identity: Identity,
    warehouses: str | None = None,
) -> dict:
    required = parse_warehouse_filter(warehouses)
    rows = auth.eligible_approvers(identity, required)
    return {
        "count": len(rows),
        "required_warehouses": list(required),
        "rows": rows,
    }


def resolve_requested_approver(
    auth: AuthManager,
    identity: Identity,
    approver_id: str | None,
) -> dict | None:
    if not approver_id:
        return None
    return auth.resolve_designated_approver(approver_id, identity)


def reassign_ticket(
    agent,
    auth: AuthManager,
    *,
    ticket_id: str,
    identity: Identity,
    approver_id: str,
    expected_version: int | None,
    reason: str,
) -> tuple[int, dict]:
    ticket = agent.store.get_ticket(ticket_id)
    if ticket is None:
        return 404, {"status": "error", "reply": "工单不存在", "ticket_id": ticket_id}
    if ticket.get("status") != "pending":
        return 409, {
            "status": "conflict",
            "reply": "只有待审批工单可以改派",
            "ticket_id": ticket_id,
            "current_version": int(ticket.get("version", 1)),
        }
    current_version = int(ticket.get("version", 1))
    if expected_version is not None and current_version != int(expected_version):
        return 409, {
            "status": "conflict",
            "reply": "工单已被其他用户更新，请刷新后重试",
            "ticket_id": ticket_id,
            "current_version": current_version,
        }
    try:
        target = auth.resolve_designated_approver(
            approver_id, identity, allow_self=True
        )
    except ApproverSelectionError as exc:
        return exc.status_code, {
            "status": "error",
            "reply": exc.reply,
            "ticket_id": ticket_id,
        }
    payload = ticket.get("payload") or {}
    requester_id = payload.get("operator_id")
    requester_name = payload.get("operator")
    if (
        (requester_id and requester_id == target["user_id"])
        or (requester_name and requester_name == target["nickname"])
    ):
        return 403, {
            "status": "forbidden",
            "reply": "不能将工单改派给申请人本人",
            "ticket_id": ticket_id,
        }
    try:
        prepare_ticket_assignment(
            target,
            payload.get("intent", ""),
            payload.get("slots") or {},
        )
    except ApproverAssignmentError as exc:
        return 403, {
            "status": "forbidden",
            "reply": str(exc),
            "ticket_id": ticket_id,
        }
    old_id = ticket.get("assigned_approver_id")
    old_name = ticket.get("assigned_approver_name")
    if not agent.store.assign_ticket(
        ticket_id,
        approver_id=target["user_id"],
        approver_name=target["nickname"],
        assigned_by_id=identity.user_id,
        reason=reason,
        expected_version=expected_version,
    ):
        latest = agent.store.get_ticket(ticket_id)
        return 409, {
            "status": "conflict",
            "reply": "工单状态或版本已变化，请刷新后重试",
            "ticket_id": ticket_id,
            "current_version": int((latest or {}).get("version", 1)),
        }
    agent.audit.write(
        "approval_reassigned",
        critical=True,
        ticket=ticket_id,
        operator=identity.display_name,
        operator_id=identity.user_id,
        role=identity.role,
        previous_approver_id=old_id,
        previous_approver_name=old_name,
        assigned_approver_id=target["user_id"],
        assigned_approver_name=target["nickname"],
        reason=reason.strip()[:500],
        expected_version=expected_version,
    )
    updated = agent.store.get_ticket(ticket_id)
    return 200, {
        "status": "ok",
        "reply": f"工单已改派给 {target['nickname']}",
        "ticket": updated,
    }
