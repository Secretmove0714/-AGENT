"""Session Cookie、身份载荷、头像落盘和配额辅助。"""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import Request
from fastapi.responses import JSONResponse

from .. import config
from ..auth import (
    SESSION_COOKIE,
    SESSION_TTL_SECONDS,
    AuthManager,
    Identity,
)
from ..errors import QuotaExceeded
from ..network import external_scheme


def no_store(response):
    response.headers["Cache-Control"] = "no-store"
    return response


def identity_payload(identity: Identity) -> dict:
    return {
        "role": identity.role,
        "display_name": identity.display_name,
        "role_display_name": identity.role_display_name,
        "can_approve": identity.can_approve,
        "user_id": identity.user_id,
        "nickname": identity.nickname,
        "avatar_url": identity.avatar_url,
        "created_at": identity.created_at,
        "expires_at": identity.expires_at,
        "warehouses": list(identity.effective_warehouses),
        "warehouse_scope_unrestricted": identity.warehouses is None,
    }


def actor_scope(identity: Identity) -> str:
    return f"user:{identity.user_id}" if identity.user_id else f"legacy:{identity.role}"


def server_session_id(identity: Identity, client_session_id: str) -> str:
    return f"{actor_scope(identity)}:{client_session_id}"


def consume_quota(
    auth: AuthManager,
    *,
    bucket: str,
    subject: str,
    limit: int,
) -> None:
    if limit <= 0:
        return
    allowed, retry_after = auth.quota_limiter.consume(
        bucket,
        subject,
        limit,
        config.QUOTA_WINDOW_SECONDS,
    )
    if not allowed:
        raise QuotaExceeded(retry_after)


def user_quota_subject(identity: Identity) -> str:
    return (
        f"user:{identity.user_id}"
        if identity.user_id
        else f"legacy:{identity.role}:{identity.nickname or identity.display_name}"
    )


def session_response(
    request: Request,
    auth: AuthManager,
    identity: Identity,
    status_code: int = 200,
) -> JSONResponse:
    token = auth.issue_session(identity)
    response = JSONResponse(
        {
            "status": "ok",
            **identity_payload(identity),
            "redirect": "/",
        },
        status_code=status_code,
    )
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=auth.cookie_secure(external_scheme(request)),
        samesite="lax",
        path="/",
    )
    return no_store(response)


def clear_session_cookie(
    response,
    auth: AuthManager,
    request: Request,
):
    response.delete_cookie(
        key=SESSION_COOKIE,
        path="/",
        secure=auth.cookie_secure(external_scheme(request)),
        httponly=True,
        samesite="lax",
    )
    return no_store(response)


def save_avatar(
    auth: AuthManager,
    user_id: str,
    avatar: tuple[bytes, str] | None,
) -> None:
    if avatar is None:
        return
    image_bytes, extension = avatar
    avatar_dir = Path(auth.config.avatar_dir).expanduser().resolve()
    avatar_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{user_id}.{extension}"
    temporary = avatar_dir / f".{user_id}.upload"
    final_path = avatar_dir / filename
    try:
        temporary.write_bytes(image_bytes)
        os.replace(temporary, final_path)
        auth.users.set_avatar(user_id, filename)
    except Exception:
        temporary.unlink(missing_ok=True)
        final_path.unlink(missing_ok=True)
        raise
