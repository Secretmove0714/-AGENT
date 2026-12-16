"""后台控制：概览、邀请、账号生命周期、审计分页与流式导出。"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse

from ..auth import Identity
from ..dependencies import (
    auth_from,
    optional_identity,
    require_identity,
    require_supervisor,
    validate_origin,
)
from ..schemas.api import (
    InviteCreateRequest,
    ResetPasswordRequest,
    UserStatusRequest,
    UserWarehousesRequest,
)
from ..services.audit_service import (
    admin_overview_payload,
    query_audit,
    stream_audit_csv,
)
from ..services.session_service import no_store

router = APIRouter()
STATIC_DIR = Path(__file__).resolve().parents[2] / "static"


@router.get("/admin", include_in_schema=False)
def admin_page(request: Request):
    if optional_identity(request) is None:
        return RedirectResponse("/login", status_code=303)
    return no_store(FileResponse(STATIC_DIR / "admin.html"))


@router.get("/admin/overview")
def admin_overview(
        request: Request,
        limit: int = Query(500, ge=20, le=1000),
        start: str | None = Query(None, max_length=40),
        end: str | None = Query(None, max_length=40),
        user: str | None = Query(None, max_length=128),
        event: str | None = Query(None, max_length=64),
        warehouse: str | None = Query(None, max_length=16),
        status: str | None = Query(None, max_length=32),
        q: str | None = Query(None, max_length=200),
        page: int = Query(1, ge=1),
        page_size: int | None = Query(None, ge=1, le=500),
        identity: Identity = Depends(require_identity),
) -> dict:
    return admin_overview_payload(
        request.app.state.agent,
        auth_from(request),
        limit,
        identity,
        start=start,
        end=end,
        user=user,
        event=event,
        warehouse=warehouse,
        status=status,
        q=q,
        page=page,
        page_size=page_size,
    )


@router.get("/admin/invites")
def admin_invites(
        request: Request,
        _: Identity = Depends(require_supervisor),
) -> dict:
    auth = auth_from(request)
    users = {user.id: user.nickname for user in auth.users.list_all(limit=2000)}
    rows = []
    for invite in auth.list_approver_invites():
        row = dict(invite)
        last_user = row.get("last_used_by")
        row["last_used_by_nickname"] = users.get(last_user) if last_user else None
        rows.append(row)
    return {"count": len(rows), "rows": rows}


@router.post("/admin/invites")
def admin_create_invite(
        req: InviteCreateRequest,
        request: Request,
        identity: Identity = Depends(require_supervisor),
):
    validate_origin(request)
    auth = auth_from(request)
    expires_at = int(datetime.now().timestamp()) + req.expires_in_minutes * 60
    invite = auth.create_approver_invite(
        created_by=identity.display_name,
        expires_at=expires_at,
        max_uses=req.max_uses,
    )
    request.app.state.agent.audit.write(
        "approval_invite_created",
        critical=True,
        operator=identity.display_name,
        user_id=identity.user_id,
        invite_id=invite["invite_id"],
        expires_at=invite["expires_at"],
        max_uses=invite["max_uses"],
    )
    return no_store(JSONResponse(
        {
            "status": "ok",
            "invite": invite,
            "reply": "邀请已创建，注册码只显示这一次，请立即安全转交",
        },
        status_code=201,
    ))


@router.post("/admin/invites/{invite_id}/revoke")
def admin_revoke_invite(
        invite_id: str,
        request: Request,
        identity: Identity = Depends(require_supervisor),
):
    validate_origin(request)
    auth = auth_from(request)
    if not auth.revoke_approver_invite(invite_id, identity.display_name):
        return no_store(JSONResponse(
            status_code=404,
            content={"status": "error", "reply": "邀请不存在、已过期或已失效"},
        ))
    request.app.state.agent.audit.write(
        "approval_invite_revoked",
        critical=True,
        operator=identity.display_name,
        user_id=identity.user_id,
        invite_id=invite_id,
    )
    return no_store(JSONResponse({
        "status": "ok",
        "reply": "审批人邀请已撤销",
    }))


@router.post("/admin/users/{user_id}/status")
def admin_set_user_status(
        user_id: str,
        req: UserStatusRequest,
        request: Request,
        identity: Identity = Depends(require_supervisor),
):
    validate_origin(request)
    auth = auth_from(request)
    user = auth.users.get(user_id)
    if user is None:
        return no_store(JSONResponse(
            status_code=404,
            content={"status": "error", "reply": "账号不存在"},
        ))
    if req.status == "disabled" and identity.user_id == user_id:
        return no_store(JSONResponse(
            status_code=400,
            content={"status": "error", "reply": "不能停用当前登录账号"},
        ))
    auth.users.set_status(user_id, req.status)
    request.app.state.agent.audit.write(
        "account_status_changed",
        critical=True,
        operator=identity.display_name,
        user_id=identity.user_id,
        target_user_id=user_id,
        status=req.status,
    )
    return no_store(JSONResponse({
        "status": "ok",
        "user_id": user_id,
        "account_status": req.status,
        "reply": (
            "账号已停用，旧会话已全部失效"
            if req.status == "disabled"
            else "账号已重新启用，请使用新登录获取会话"
        ),
    }))


@router.post("/admin/users/{user_id}/reset-password")
def admin_reset_password(
        user_id: str,
        req: ResetPasswordRequest,
        request: Request,
        identity: Identity = Depends(require_supervisor),
):
    validate_origin(request)
    auth = auth_from(request)
    if not auth.users.reset_password(user_id, req.new_password):
        return no_store(JSONResponse(
            status_code=404,
            content={"status": "error", "reply": "账号不存在"},
        ))
    request.app.state.agent.audit.write(
        "password_reset",
        critical=True,
        operator=identity.display_name,
        user_id=identity.user_id,
        target_user_id=user_id,
    )
    response = JSONResponse({
        "status": "ok",
        "user_id": user_id,
        "reply": "密码已重置，该账号的所有旧会话已失效",
    })
    if identity.user_id == user_id:
        from ..services.session_service import clear_session_cookie

        return clear_session_cookie(response, auth, request)
    return no_store(response)


@router.post("/admin/users/{user_id}/revoke-sessions")
def admin_revoke_user_sessions(
        user_id: str,
        request: Request,
        identity: Identity = Depends(require_supervisor),
):
    validate_origin(request)
    auth = auth_from(request)
    if not auth.users.invalidate_all_sessions(user_id):
        return no_store(JSONResponse(
            status_code=404,
            content={"status": "error", "reply": "账号不存在"},
        ))
    request.app.state.agent.audit.write(
        "sessions_revoked",
        critical=True,
        operator=identity.display_name,
        user_id=identity.user_id,
        target_user_id=user_id,
        scope="all_devices",
    )
    response = JSONResponse({
        "status": "ok",
        "user_id": user_id,
        "reply": "已撤销该账号的全部登录设备",
    })
    if identity.user_id == user_id:
        from ..services.session_service import clear_session_cookie

        return clear_session_cookie(response, auth, request)
    return no_store(response)


@router.post("/admin/users/{user_id}/warehouses")
def admin_assign_warehouses(
        user_id: str,
        req: UserWarehousesRequest,
        request: Request,
        identity: Identity = Depends(require_supervisor),
):
    validate_origin(request)
    auth = auth_from(request)
    updated = auth.users.assign_warehouses(user_id, req.warehouses)
    if updated is None:
        return no_store(JSONResponse(
            status_code=404,
            content={"status": "error", "reply": "账号不存在"},
        ))
    request.app.state.agent.audit.write(
        "warehouse_scope_changed",
        critical=True,
        operator=identity.display_name,
        user_id=identity.user_id,
        target_user_id=user_id,
        warehouses=list(updated.warehouses or []),
    )
    return no_store(JSONResponse({
        "status": "ok",
        "user_id": user_id,
        "warehouses": list(updated.warehouses or []),
        "reply": "仓库权限已更新",
    }))


@router.get("/admin/audit")
def admin_audit_query(
        request: Request,
        start: str | None = Query(None, max_length=40),
        end: str | None = Query(None, max_length=40),
        user: str | None = Query(None, max_length=128),
        event: str | None = Query(None, max_length=64),
        session: str | None = Query(None, max_length=256),
        ticket: str | None = Query(None, max_length=64),
        order: str | None = Query(None, max_length=64),
        warehouse: str | None = Query(None, max_length=16),
        status: str | None = Query(None, max_length=32),
        q: str | None = Query(None, max_length=200),
        page: int = Query(1, ge=1),
        page_size: int = Query(50, ge=1, le=500),
        identity: Identity = Depends(require_identity),
) -> dict:
    return query_audit(
        request.app.state.agent.audit,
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
        page=page,
        page_size=page_size,
    )


@router.get("/admin/audit/export")
def admin_audit_export(
        request: Request,
        start: str | None = Query(None, max_length=40),
        end: str | None = Query(None, max_length=40),
        user: str | None = Query(None, max_length=128),
        event: str | None = Query(None, max_length=64),
        session: str | None = Query(None, max_length=256),
        ticket: str | None = Query(None, max_length=64),
        order: str | None = Query(None, max_length=64),
        warehouse: str | None = Query(None, max_length=16),
        status: str | None = Query(None, max_length=32),
        q: str | None = Query(None, max_length=200),
        identity: Identity = Depends(require_identity),
):
    filename = "cargo-audit.csv"
    if start and re.fullmatch(r"\d{4}-\d{2}-\d{2}", start):
        filename = f"cargo-audit-{start}.csv"
    return StreamingResponse(
        stream_audit_csv(
            request.app.state.agent.audit,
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
        ),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
