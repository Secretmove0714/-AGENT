"""主管审批收件箱：权限视图、筛选、分页和汇总。"""
from __future__ import annotations

from datetime import datetime

from ..auth import Identity
from ..authorization import required_warehouses
from .audit_service import tickets_visible_to_identity


INTENT_LABELS = {
    "inbound": "入库",
    "outbound": "出库",
    "transfer": "调拨",
    "stocktake": "盘点",
}
STATUS_LABELS = {
    "pending": "待审批",
    "processing": "处理中",
    "review": "待核对",
    "approved": "已通过",
    "rejected": "已驳回",
    "failed": "处理失败",
}


def _is_requester(ticket: dict, identity: Identity) -> bool:
    payload = ticket.get("payload") or {}
    requester_id = payload.get("operator_id")
    requester_name = payload.get("operator")
    return bool(
        (identity.user_id and requester_id and identity.user_id == requester_id)
        or (requester_name and requester_name == identity.display_name)
    )


def _waiting_seconds(ticket: dict) -> int:
    try:
        created = datetime.fromisoformat(str(ticket.get("created_at") or ""))
    except ValueError:
        return 0
    return max(0, int((datetime.now() - created).total_seconds()))


def _view_model(ticket: dict, identity: Identity, agent) -> dict:
    payload = dict(ticket.get("payload") or {})
    status = str(ticket.get("status") or "pending")
    mode = str(ticket.get("assignment_mode") or "any")
    assigned_id = ticket.get("assigned_approver_id")
    assigned_name = ticket.get("assigned_approver_name")
    requester_self = _is_requester(ticket, identity)
    pending = status == "pending"
    designated = mode == "designated"
    assigned_to_me = bool(designated and identity.user_id and assigned_id == identity.user_id)
    can_act = bool(
        identity.can_approve
        and pending
        and not requester_self
        and (not designated or assigned_to_me)
    )
    if not pending:
        access_label = STATUS_LABELS.get(status, status)
    elif requester_self:
        access_label = "等待其他主管审批"
    elif designated and assigned_to_me:
        access_label = "等待你审批"
    elif designated:
        access_label = f"仅{assigned_name or '指定主管'}可处理"
    else:
        access_label = "未指定审批人 · 我可处理"
    warehouses = list(required_warehouses(payload.get("intent", ""), payload.get("slots") or {}))
    slots = payload.get("slots") or {}
    sku = str(slots.get("sku") or "")
    info = agent.store.sku_info(sku) if sku else None
    return {
        **ticket,
        "payload": payload,
        "risk": {"reasons": list(payload.get("reasons") or [])},
        "warehouses": warehouses,
        "intent_label": INTENT_LABELS.get(str(payload.get("intent") or ""), "业务"),
        "sku": sku or None,
        "product_name": info.name if info else (sku or "未指定商品"),
        "unit": info.unit if info else "件",
        "qty": slots.get("qty", slots.get("counted_qty")),
        "status_label": STATUS_LABELS.get(status, status),
        "is_requester": requester_self,
        "designated_to_me": assigned_to_me,
        "can_approve": can_act,
        "can_reject": can_act,
        "can_reassign": bool(identity.can_approve and pending),
        "access_label": access_label,
        "waiting_seconds": _waiting_seconds(ticket) if pending else 0,
    }


def approval_inbox_payload(
    agent,
    identity: Identity,
    *,
    scope: str = "pending_for_me",
    q: str | None = None,
    warehouse: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict:
    if hasattr(agent.store, "pool"):
        from .pg_inbox import inbox_page
        data = inbox_page(agent.store, identity, scope, warehouse, q, page, page_size)
        data["items"] = [_view_model(t, identity, agent) for t in data["items"]]
        return data
    visible = tickets_visible_to_identity(agent.store.list_tickets(None), identity)
    rows = [_view_model(ticket, identity, agent) for ticket in visible]
    warehouse_filter = str(warehouse or "").strip().upper()
    if warehouse_filter:
        rows = [
            row for row in rows if warehouse_filter in row["warehouses"]
        ]
    query = str(q or "").strip().casefold()
    if query:
        def matches(row: dict) -> bool:
            payload = row["payload"]
            text = " ".join([
                str(row.get("ticket_id") or ""),
                str(payload.get("operator") or ""),
                str(payload.get("operator_id") or ""),
                str(payload.get("intent") or ""),
                str(row.get("intent_label") or ""),
                str(row.get("product_name") or ""),
                str(row.get("assigned_approver_name") or ""),
                str(payload.get("tool") or ""),
                str((payload.get("slots") or {}).get("sku") or ""),
            ]).casefold()
            return query in text
        rows = [row for row in rows if matches(row)]
    summary = {
        "review": sum(row["status"] == "review" for row in rows),
        "processing": sum(row["status"] == "processing" for row in rows),
        "pending_for_me": sum(
            1 for row in rows if row["status"] == "pending" and row["can_approve"]
        ),
        "unassigned": sum(
            1
            for row in rows
            if row["status"] == "pending"
            and row.get("assignment_mode", "any") == "any"
        ),
        "pending_all": sum(1 for row in rows if row["status"] == "pending"),
        "approved": sum(1 for row in rows if row["status"] == "approved"),
        "rejected": sum(1 for row in rows if row["status"] == "rejected"),
        "failed": sum(1 for row in rows if row["status"] == "failed"),
        "processed": sum(
            1 for row in rows if row["status"] in {"approved", "rejected", "failed"}
        ),
    }
    selected = [row for row in rows if row["status"] == "pending"] if scope in {
        "pending_for_me", "unassigned", "pending_all"
    } else rows
    if scope == "pending_for_me":
        selected = [row for row in selected if row["can_approve"]]
    elif scope == "unassigned":
        selected = [
            row for row in selected
            if row.get("assignment_mode", "any") == "any"
        ]
    elif scope in {"review", "processing", "approved", "rejected", "failed"}:
        selected = [row for row in rows if row["status"] == scope]
    elif scope == "processed":
        selected = [
            row for row in rows
            if row["status"] in {"approved", "rejected", "failed"}
        ]
    elif scope == "all":
        selected = rows
    total = len(selected)
    size = max(1, min(int(page_size), 100))
    current_page = max(1, int(page))
    offset = (current_page - 1) * size
    return {
        "scope": scope,
        "summary": summary,
        "items": selected[offset:offset + size],
        "total": total,
        "page": current_page,
        "page_size": size,
        "pages": max(1, (total + size - 1) // size),
    }


def approval_summary_payload(agent, identity: Identity) -> dict:
    return approval_inbox_payload(agent, identity)["summary"]
