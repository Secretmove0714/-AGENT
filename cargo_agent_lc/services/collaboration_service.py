"""多人协作动态：最近活跃成员、库存变更和审批动态。"""
from __future__ import annotations

from datetime import datetime, timedelta

from ..auth import Identity
from .audit_service import event_visible_to_identity


ACTIVITY_WINDOW_MINUTES = 15
ROLE_LABELS = {"warehouse_keeper": "员工", "supervisor": "主管"}


def _parse_timestamp(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone().replace(tzinfo=None)
    return parsed


def _actor(event: dict) -> str:
    return str(event.get("operator") or event.get("approver") or "").strip()


def collaboration_payload(
    agent,
    auth,
    identity: Identity,
    *,
    window_minutes: int = ACTIVITY_WINDOW_MINUTES,
) -> dict:
    now = datetime.now()
    cutoff = now - timedelta(minutes=window_minutes)
    recent_events: list[tuple[datetime, dict]] = []
    for event in agent.audit.recent(500):
        parsed = _parse_timestamp(event.get("ts"))
        if parsed is not None and cutoff <= parsed <= now + timedelta(seconds=60):
            recent_events.append((parsed, event))
    recent_events.sort(key=lambda item: item[0], reverse=True)

    users = {user.nickname: user.role for user in auth.users.list_all(limit=2000)}
    active: dict[str, dict] = {}
    changes: list[dict] = []
    decisions: list[dict] = []

    for parsed, event in recent_events:
        event_name = str(event.get("event") or "")
        actor = _actor(event)
        if actor and event_name not in {"login_failed", "agent_trace"}:
            role = str(event.get("role") or users.get(actor) or "")
            existing = active.get(actor)
            if existing is None or parsed > existing["_at"]:
                active[actor] = {
                    "_at": parsed,
                    "operator": actor,
                    "role": role,
                    "role_display_name": ROLE_LABELS.get(role, "成员"),
                    "last_seen": parsed.isoformat(timespec="seconds"),
                    "is_current": actor == identity.display_name,
                }

        if not event_visible_to_identity(event, identity):
            continue
        if event_name == "tool_call" and event.get("order"):
            changes.append({
                "ts": parsed.isoformat(timespec="seconds"),
                "operator": actor or "系统",
                "role": ROLE_LABELS.get(str(event.get("role") or ""), "成员"),
                "tool": str(event.get("tool") or "库存操作"),
                "order": str(event.get("order")),
            })
        elif event_name in {"approval_done", "approval_rejected"}:
            decisions.append({
                "ts": parsed.isoformat(timespec="seconds"),
                "operator": actor or "系统",
                "action": "通过并执行" if event_name == "approval_done" else "驳回",
                "ticket": str(event.get("ticket") or ""),
                "status": str(event.get("status") or ""),
                "comment": event.get("comment"),
            })

    active_users = sorted(
        active.values(),
        key=lambda item: (not item["is_current"], item["_at"]),
        reverse=True,
    )
    for item in active_users:
        item.pop("_at", None)

    return {
        "window_minutes": window_minutes,
        "active_user_count": len(active_users),
        "active_users": active_users[:20],
        "inventory_changes": changes[:12],
        "recent_decisions": decisions[:12],
    }
