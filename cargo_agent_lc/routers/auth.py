"""登录、注册、Session、密码与头像路由。"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from ..dependencies import (
    auth_from,
    optional_identity,
    require_identity,
    validate_origin,
)
from ..errors import LoginRateLimited
from ..network import client_ip
from ..schemas.api import (
    ChangePasswordRequest,
    LoginRequest,
    RegisterRequest,
)
from ..services.avatar_service import decode_avatar_data_url
from ..services.session_service import (
    clear_session_cookie,
    identity_payload,
    no_store,
    save_avatar,
    session_response,
)
from ..user_store import DuplicateNickname, InvalidInviteCode, normalize_nickname

router = APIRouter()
STATIC_DIR = Path(__file__).resolve().parents[2] / "static"


@router.get("/login", include_in_schema=False)
def login_page(request: Request):
    if optional_identity(request) is not None:
        return RedirectResponse("/", status_code=303)
    return no_store(FileResponse(STATIC_DIR / "login.html"))


@router.get("/register", include_in_schema=False)
def employee_registration_entry(request: Request):
    if optional_identity(request) is not None:
        return RedirectResponse("/", status_code=303)
    return RedirectResponse("/login?mode=register", status_code=303)


@router.get("/register/approver", include_in_schema=False)
def approver_registration_entry(request: Request):
    if optional_identity(request) is not None:
        return RedirectResponse("/", status_code=303)
    return RedirectResponse("/login?mode=approver", status_code=303)


@router.post("/auth/login")
def auth_login(request: Request, req: LoginRequest):
    validate_origin(request)
    auth = auth_from(request)
    agent = request.app.state.agent
    address = client_ip(request)
    if auth.rate_limiter.is_limited(address):
        raise LoginRateLimited()
    identity = auth.authenticate(req.password, req.nickname)
    if identity is None:
        auth.rate_limiter.record_failure(address)
        agent.audit.write(
            "login_failed",
            operator=req.nickname or "legacy-password",
        )
        return no_store(JSONResponse(
            status_code=401,
            content={
                "status": "error",
                "reply": "账号或密码错误" if req.nickname else "密码错误",
            },
        ))
    auth.rate_limiter.clear(address)
    agent.audit.write(
        "login_success",
        operator=identity.display_name,
        role=identity.role,
        user_id=identity.user_id,
    )
    return session_response(request, auth, identity)


@router.post("/auth/register")
def auth_register(request: Request, req: RegisterRequest):
    validate_origin(request)
    auth = auth_from(request)
    agent = request.app.state.agent
    address = client_ip(request)
    if auth.registration_limiter.is_limited(address):
        raise LoginRateLimited()
    try:
        avatar = decode_avatar_data_url(req.avatar_data_url)
        display_nickname = normalize_nickname(req.nickname)
        user = auth.register_account(
            display_nickname,
            req.password,
            req.role,
            invite_code=req.approver_code,
        )
    except InvalidInviteCode:
        auth.registration_limiter.record_failure(address)
        return no_store(JSONResponse(
            status_code=403,
            content={"status": "forbidden", "reply": "审批人注册码错误"},
        ))
    except DuplicateNickname:
        auth.registration_limiter.record_failure(address)
        return no_store(JSONResponse(
            status_code=409,
            content={"status": "error", "reply": "该昵称已被使用"},
        ))
    except ValueError as exc:
        auth.registration_limiter.record_failure(address)
        return no_store(JSONResponse(
            status_code=400,
            content={"status": "error", "reply": str(exc)},
        ))

    try:
        save_avatar(auth, user.id, avatar)
    except Exception:
        if req.role == "supervisor":
            auth.users.release_invite_for_user(user.id)
        auth.users.delete(user.id)
        raise

    auth.registration_limiter.clear(address)
    refreshed_user = auth.users.get(user.id)
    if refreshed_user is None:
        return no_store(JSONResponse(
            status_code=500,
            content={"status": "error", "reply": "注册失败，请稍后重试"},
        ))
    auth.users.mark_login(refreshed_user.id)
    identity = auth.identity_for_user(refreshed_user)
    agent.audit.write(
        "user_registered",
        critical=identity.role == "supervisor",
        operator=identity.display_name,
        role=identity.role,
        user_id=identity.user_id,
    )
    return session_response(request, auth, identity, status_code=201)


@router.get("/auth/me")
def auth_me(identity=Depends(require_identity)):
    return no_store(JSONResponse({
        "authenticated": True,
        **identity_payload(identity),
    }))


@router.post("/auth/password")
def auth_change_password(
        req: ChangePasswordRequest,
        request: Request,
        identity=Depends(require_identity),
):
    validate_origin(request)
    auth = auth_from(request)
    if not auth.change_password(
        identity, req.current_password, req.new_password
    ):
        return no_store(JSONResponse(
            status_code=400,
            content={"status": "error", "reply": "当前密码不正确"},
        ))
    auth.revoke_session(identity)
    request.app.state.agent.audit.write(
        "password_changed",
        critical=True,
        operator=identity.display_name,
        user_id=identity.user_id,
        role=identity.role,
    )
    response = JSONResponse({
        "status": "ok",
        "reply": "密码已修改，所有旧会话均已失效，请重新登录",
    })
    return clear_session_cookie(response, auth, request)


@router.post("/auth/sessions/revoke-all")
def auth_revoke_all_sessions(
        request: Request,
        identity=Depends(require_identity),
):
    validate_origin(request)
    auth = auth_from(request)
    if not identity.user_id:
        return no_store(JSONResponse(
            status_code=400,
            content={
                "status": "error",
                "reply": "兼容角色登录没有个人账号，无法撤销全部设备",
            },
        ))
    auth.revoke_all_sessions(identity.user_id)
    request.app.state.agent.audit.write(
        "sessions_revoked",
        critical=True,
        operator=identity.display_name,
        user_id=identity.user_id,
        role=identity.role,
        scope="all_devices",
    )
    response = JSONResponse({
        "status": "ok",
        "reply": "已撤销该账号的全部登录会话",
    })
    return clear_session_cookie(response, auth, request)


@router.get("/avatars/{user_id}", include_in_schema=False)
def user_avatar(user_id: str, request: Request, identity=Depends(require_identity)):
    if identity.user_id != user_id:
        return JSONResponse(
            status_code=403,
            content={"status": "forbidden", "reply": "无权访问该头像"},
        )
    auth = auth_from(request)
    user = auth.users.get(user_id)
    if user is None or not user.avatar_filename:
        return JSONResponse(
            status_code=404,
            content={"status": "error", "reply": "头像不存在"},
        )
    avatar_dir = Path(auth.config.avatar_dir).expanduser().resolve()
    requested = (avatar_dir / user.avatar_filename).resolve()
    try:
        requested.relative_to(avatar_dir)
    except ValueError:
        return JSONResponse(
            status_code=404,
            content={"status": "error", "reply": "头像不存在"},
        )
    if not requested.is_file():
        return JSONResponse(
            status_code=404,
            content={"status": "error", "reply": "头像不存在"},
        )
    response = FileResponse(requested)
    response.headers["Cache-Control"] = "private, max-age=300"
    return response


@router.post("/auth/logout")
def auth_logout(request: Request, identity=Depends(require_identity)):
    validate_origin(request)
    auth = auth_from(request)
    auth.revoke_session(identity)
    request.app.state.agent.audit.write(
        "logout",
        operator=identity.display_name,
        role=identity.role,
        user_id=identity.user_id,
    )
    response = RedirectResponse("/login", status_code=303)
    return clear_session_cookie(response, auth, request)
