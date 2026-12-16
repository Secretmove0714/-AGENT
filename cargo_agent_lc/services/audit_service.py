"""审计查询、角色/仓库脱敏、后台聚合与服务端分页。"""
from __future__ import annotations

import csv
import io
from collections import Counter
from datetime import datetime
from typing import Any, Iterator

from ..audit import AuditLog
from ..auth import AuthManager, Identity
from ..authorization import required_warehouses


def ticket_warehouses(ticket: dict) -> tuple[str, ...]:
    payload = ticket.get("payload") or {}
    return required_warehouses(
        payload.get("intent", ""),
        payload.get("slots") or {},
    )


def event_warehouses(event: dict) -> tuple[str, ...]:
    values = event.get("warehouses")
    if isinstance(values, list):
        return tuple(str(item) for item in values if item)
    warehouse = event.get("warehouse")
    if warehouse:
        return (str(warehouse),)
    slots = event.get("slots")
    if isinstance(slots, dict):
        return required_warehouses(
            event.get("intent", ""),
            slots,
        )
    return ()


def event_visible_to_identity(event: dict, identity: Identity) -> bool:
    if identity.warehouses is not None:
        warehouses = event_warehouses(event)
        if any(warehouse not in identity.warehouses for warehouse in warehouses):
            return False
    if identity.can_approve:
        return True
    return bool(
        (identity.user_id and event.get("operator_id") == identity.user_id)
        or (identity.user_id and event.get("user_id") == identity.user_id)
        or event.get("operator") == identity.display_name
        or event.get("approver") == identity.display_name
    )


def tickets_visible_to_identity(
    tickets: list[dict],
    identity: Identity,
) -> list[dict]:
    scoped: list[dict] = []
    for ticket in tickets:
        if identity.warehouses is not None:
            warehouses = ticket_warehouses(ticket)
            if any(warehouse not in identity.warehouses for warehouse in warehouses):
                continue
        if identity.can_approve:
            scoped.append(ticket)
            continue
        if (
            ticket.get("payload", {}).get("operator") == identity.display_name
            or (
                identity.user_id
                and ticket.get("payload", {}).get("operator_id") == identity.user_id
            )
        ):
            scoped.append(ticket)
    return scoped


def audit_actor(event: dict) -> str:
    return str(event.get("operator") or event.get("approver") or "系统")


def admin_overview_payload(
    agent,
    auth: AuthManager,
    limit: int,
    identity: Identity,
    *,
    start: str | None = None,
    end: str | None = None,
    user: str | None = None,
    event: str | None = None,
    warehouse: str | None = None,
    status: str | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int | None = None,
) -> dict:
    size = max(1, min(int(page_size or limit), 500))
    current_page = max(1, int(page))
    if any((start, end, user, event, warehouse, status, q)):
        matched_events = _filter_identity_events(
            agent.audit,
            identity,
            start=start,
            end=end,
            user=user,
            event=event,
            warehouse=warehouse,
            status=status,
            q=q,
        )
    else:
        all_events = list(reversed(agent.audit.recent(max(limit, 500))))
        matched_events = [
            item for item in all_events
            if event_visible_to_identity(item, identity)
        ]
    total_events = len(matched_events)
    offset = (current_page - 1) * size
    events = matched_events[offset:offset + size]
    event_counts: Counter[str] = Counter()
    actor_events: Counter[str] = Counter()
    actor_calls: Counter[str] = Counter()
    actor_tool_calls: Counter[str] = Counter()
    actor_roles: dict[str, str] = {}
    daily_events: Counter[str] = Counter()
    daily_calls: Counter[str] = Counter()

    for event in events:
        event_name = str(event.get("event") or "unknown")
        actor = audit_actor(event)
        day = str(event.get("ts") or "")[:10]
        event_counts[event_name] += 1
        actor_events[actor] += 1
        if day:
            daily_events[day] += 1
        if event_name == "nlu":
            actor_calls[actor] += 1
            if day:
                daily_calls[day] += 1
        elif event_name == "tool_call":
            actor_tool_calls[actor] += 1
        role = event.get("role")
        if role in {"warehouse_keeper", "supervisor"}:
            actor_roles[actor] = str(role)

    operator_rows = [
        {
            "operator": actor,
            "events": count,
            "chat_calls": actor_calls[actor],
            "tool_calls": actor_tool_calls[actor],
            "role": actor_roles.get(actor),
        }
        for actor, count in actor_events.most_common()
    ]
    visible_users = auth.users.list_all() if identity.can_approve else []
    if not identity.can_approve and identity.user_id:
        current_user = auth.users.get(identity.user_id)
        visible_users = [current_user] if current_user else []
    users = [
        {
            "id": user.id,
            "nickname": user.nickname,
            "role": user.role,
            "role_display_name": "主管" if user.role == "supervisor" else "员工",
            "has_avatar": bool(user.avatar_filename),
            "created_at": user.created_at,
            "last_login_at": user.last_login_at,
            "status": user.status,
            "warehouses": (
                list(user.warehouses)
                if user.warehouses is not None
                else ["WH-A", "WH-B", "WH-C"]
            ),
            "warehouse_scope_explicit": user.warehouses is not None,
        }
        for user in visible_users
    ]
    pending_tickets = tickets_visible_to_identity(
        agent.store.pending_tickets(),
        identity,
    )
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "window_limit": limit,
        "pagination": {
            "page": current_page,
            "page_size": size,
            "total": total_events,
            "pages": (total_events + size - 1) // size if total_events else 0,
        },
        "scope": "all" if identity.can_approve else "self",
        "scope_label": (
            "主管：全量业务与账号记录"
            if identity.can_approve
            else "员工：仅个人调用与账号记录"
        ),
        "summary": {
            "events": len(events),
            "chat_calls": event_counts["nlu"],
            "tool_calls": event_counts["tool_call"],
            "approval_actions": (
                event_counts["approval_done"]
                + event_counts["approval_rejected"]
            ),
            "approval_required": event_counts["approval_required"],
            "login_success": event_counts["login_success"],
            "failures": (
                event_counts["agent_error"] + event_counts["login_failed"]
            ),
            "active_operators": len(actor_events),
            "registered_users": len(users),
            "pending_tickets": len(pending_tickets),
        },
        "event_counts": [
            {"event": event, "count": count}
            for event, count in event_counts.most_common()
        ],
        "operators": operator_rows,
        "daily": [
            {
                "date": day,
                "events": count,
                "chat_calls": daily_calls[day],
            }
            for day, count in sorted(daily_events.items())
        ],
        "events": events,
        "users": users,
        "audit_health": agent.audit.health(),
    }


def _filter_identity_events(
    audit: AuditLog,
    identity: Identity,
    *,
    start: str | None = None,
    end: str | None = None,
    user: str | None = None,
    event: str | None = None,
    session: str | None = None,
    ticket: str | None = None,
    order: str | None = None,
    warehouse: str | None = None,
    status: str | None = None,
    q: str | None = None,
) -> list[dict]:
    collected: list[dict] = []
    page = 1
    while True:
        chunk = audit.query(
            start=start,
            end=end,
            user=user,
            event=event,
            session=session,
            ticket=ticket,
            order=order,
            warehouse=warehouse,
            status=status,
            q=q,
            page=page,
            page_size=500,
        )
        collected.extend(chunk["items"])
        if page >= chunk["pages"] or not chunk["items"]:
            break
        page += 1
    return [
        item for item in collected
        if event_visible_to_identity(item, identity)
    ]


def query_audit(
    audit: AuditLog,
    identity: Identity,
    *,
    start: str | None = None,
    end: str | None = None,
    user: str | None = None,
    event: str | None = None,
    session: str | None = None,
    ticket: str | None = None,
    order: str | None = None,
    warehouse: str | None = None,
    status: str | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    page = max(1, int(page))
    page_size = max(1, min(int(page_size), 500))
    rows = _filter_identity_events(
        audit,
        identity,
        start=start,
        end=end,
        user=user,
        event=event,
        session=session,
        ticket=ticket,
        order=order,
        warehouse=warehouse,
        status=status,
        q=q,
    )
    total = len(rows)
    offset = (page - 1) * page_size
    return {
        "items": rows[offset:offset + page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size if total else 0,
        "scope": "all" if identity.can_approve else "self",
        "warehouse_scope": (
            list(identity.warehouses)
            if identity.warehouses is not None
            else None
        ),
    }


def stream_audit_csv(
    audit: AuditLog,
    identity: Identity,
    **filters: Any,
) -> Iterator[str]:
    def safe_cell(value: Any) -> str:
        text = str(value or "")
        if text and text[0] in {"=", "+", "-", "@", "\t", "\r"}:
            return "'" + text
        return text

    rows = _filter_identity_events(audit, identity, **filters)
    yield "\ufeff"
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    columns = [
        "ts", "event", "operator", "role", "session", "ticket",
        "order", "warehouse", "status", "event_hash",
    ]
    buffer.seek(0)
    buffer.truncate(0)
    writer.writerow(columns)
    yield buffer.getvalue()
    for row in rows:
        buffer.seek(0)
        buffer.truncate(0)
        writer.writerow([safe_cell(value) for value in [
            row.get("ts") or "",
            row.get("event") or "",
            row.get("operator") or row.get("approver") or "",
            row.get("role") or "",
            row.get("session") or "",
            row.get("ticket") or "",
            row.get("order") or "",
            row.get("warehouse") or ",".join(event_warehouses(row)),
            row.get("status") or "",
            row.get("event_hash") or "",
        ]])
        yield buffer.getvalue()
