"""FastAPI 服务入口：密码登录、HttpOnly Session、API 与 Web 工作台。"""
from __future__ import annotations

import base64
import binascii
import os
from collections import Counter
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

if __package__ in (None, ""):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from . import __version__, config
from .agent import CargoAgentLC
from .auth import (
    SESSION_COOKIE,
    SESSION_TTL_SECONDS,
    AuthManager,
    Identity,
)
from .console import harden_console
from .store import WAREHOUSES
from .tools import ToolContext, build_tools
from .user_store import (
    DuplicateNickname,
    normalize_nickname,
)


harden_console()

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
AVATAR_MAX_BYTES = 2 * 1024 * 1024
AVATAR_DATA_URL_MAX_LENGTH = 3_000_000


def decode_avatar_data_url(data_url: str | None) -> tuple[bytes, str] | None:
    """验证浏览器上传的图片 Data URL；不信任文件名和声明的 MIME。"""
    if not data_url:
        return None
    if len(data_url) > AVATAR_DATA_URL_MAX_LENGTH:
        raise ValueError("头像文件不能超过 2 MB")
    try:
        header, payload = data_url.split(",", 1)
    except ValueError as exc:
        raise ValueError("头像数据格式不正确") from exc
    if not header.startswith("data:image/") or not header.endswith(";base64"):
        raise ValueError("头像仅支持 JPG、PNG 或 WebP")
    declared_type = header[5:-7].lower()
    try:
        image_bytes = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("头像数据格式不正确") from exc
    if not image_bytes:
        raise ValueError("头像文件为空")
    if len(image_bytes) > AVATAR_MAX_BYTES:
        raise ValueError("头像文件不能超过 2 MB")

    is_jpeg = image_bytes.startswith(b"\xff\xd8\xff")
    is_png = image_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    is_webp = (
        len(image_bytes) >= 12
        and image_bytes[:4] == b"RIFF"
        and image_bytes[8:12] == b"WEBP"
    )
    signatures = {
        "image/jpeg": (is_jpeg, "jpg"),
        "image/png": (is_png, "png"),
        "image/webp": (is_webp, "webp"),
    }
    valid, extension = signatures.get(declared_type, (False, ""))
    if not valid:
        raise ValueError("头像仅支持 JPG、PNG 或 WebP，且文件内容必须匹配格式")
    return image_bytes, extension


class AuthenticationRequired(Exception):
    pass


class PermissionDenied(Exception):
    pass


class OriginRejected(Exception):
    pass


class LoginRateLimited(Exception):
    pass


@asynccontextmanager
async def lifespan(application: FastAPI):
    # 配置缺失时服务启动失败，避免在无密码或无签名密钥的状态下运行。
    application.state.auth = AuthManager.from_env()
    from .agent import build_store

    application.state.agent = CargoAgentLC(
        store=build_store(),
        audit_path=os.getenv("AUDIT_PATH", "data/audit.jsonl") or None,
    )
    yield


app = FastAPI(
    title="货物管理多 Agent（LangChain + FastAPI）",
    version=__version__,
    description="签名 Session → 主管分派 → 专业 Agent 提案 → 确定性风控 → 唯一执行服务",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'",
    )
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault(
        "Permissions-Policy",
        "camera=(), microphone=(), geolocation=()",
    )
    if request.url.scheme == "https":
        response.headers.setdefault(
            "Strict-Transport-Security",
            "max-age=31536000; includeSubDomains",
        )
    return response


def get_agent() -> CargoAgentLC:
    return app.state.agent


def get_auth() -> AuthManager:
    return app.state.auth


def optional_identity(request: Request) -> Identity | None:
    return get_auth().read_session(request.cookies.get(SESSION_COOKIE))


def require_identity(request: Request) -> Identity:
    identity = optional_identity(request)
    if identity is None:
        raise AuthenticationRequired()
    return identity


def require_supervisor(identity: Identity = Depends(require_identity)) -> Identity:
    if not identity.can_approve:
        raise PermissionDenied()
    return identity


def validate_origin(request: Request) -> None:
    """Cookie 认证的写请求必须来自同源浏览器。"""
    origin = request.headers.get("origin", "").strip()
    if not origin:
        raise OriginRejected()
    parsed = urlsplit(origin)
    expected_host = request.url.netloc.lower()
    if (
        parsed.scheme.lower() != request.url.scheme.lower()
        or parsed.netloc.lower() != expected_host
        or request.headers.get("sec-fetch-site", "").lower() == "cross-site"
    ):
        raise OriginRejected()


@app.exception_handler(AuthenticationRequired)
async def authentication_required_handler(
        request: Request, exc: AuthenticationRequired) -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={"status": "unauthorized", "reply": "请先登录"},
    )


@app.exception_handler(PermissionDenied)
async def permission_denied_handler(
        request: Request, exc: PermissionDenied) -> JSONResponse:
    return JSONResponse(
        status_code=403,
        content={"status": "forbidden", "reply": "无审批权限"},
    )


@app.exception_handler(OriginRejected)
async def origin_rejected_handler(
        request: Request, exc: OriginRejected) -> JSONResponse:
    return JSONResponse(
        status_code=403,
        content={"status": "forbidden", "reply": "请求来源校验失败"},
    )


@app.exception_handler(LoginRateLimited)
async def login_rate_limited_handler(
        request: Request, exc: LoginRateLimited) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={"status": "rate_limited", "reply": "尝试次数过多，请稍后再试"},
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
        request: Request, exc: RequestValidationError):
    if request.url.path == "/auth/login":
        auth = get_auth()
        client_ip = request.client.host if request.client else "unknown"
        if auth.rate_limiter.is_limited(client_ip):
            return JSONResponse(
                status_code=429,
                content={"status": "rate_limited", "reply": "尝试次数过多，请稍后再试"},
                headers={"Cache-Control": "no-store"},
            )
        auth.rate_limiter.record_failure(client_ip)
        return JSONResponse(
            status_code=401,
            content={"status": "error", "reply": "密码错误"},
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse(status_code=422, content={"detail": exc.errors()})


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=500, content={
        "status": "error",
        "reply": f"服务内部错误：{type(exc).__name__}。操作未生效，请稍后重试或联系管理员。",
    })


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=500, description="用户自然语言指令")
    session_id: str = Field(default="default", min_length=1, max_length=128)


class ApproveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticket_id: str = Field(min_length=1, max_length=64)


class RejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticket_id: str = Field(min_length=1, max_length=64)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nickname: str | None = Field(default=None, min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256, repr=False)


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nickname: str = Field(min_length=2, max_length=24)
    password: str = Field(min_length=8, max_length=128, repr=False)
    role: Literal["warehouse_keeper", "supervisor"] = "warehouse_keeper"
    approver_code: str | None = Field(default=None, max_length=128, repr=False)
    avatar_data_url: str | None = Field(
        default=None,
        max_length=AVATAR_DATA_URL_MAX_LENGTH,
        repr=False,
    )


def _no_store(response):
    response.headers["Cache-Control"] = "no-store"
    return response


def _identity_payload(identity: Identity) -> dict:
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
    }


def _actor_scope(identity: Identity) -> str:
    return f"user:{identity.user_id}" if identity.user_id else f"legacy:{identity.role}"


def _server_session_id(identity: Identity, client_session_id: str) -> str:
    """客户端会话 ID 只作为标签，真正存储键必须包含服务器身份。"""
    return f"{_actor_scope(identity)}:{client_session_id}"


def _session_response(
        request: Request,
        auth: AuthManager,
        identity: Identity,
        status_code: int = 200,
) -> JSONResponse:
    token = auth.issue_session(identity)
    response = JSONResponse(
        {
            "status": "ok",
            **_identity_payload(identity),
            "redirect": "/",
        },
        status_code=status_code,
    )
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=auth.cookie_secure(request.url.scheme),
        samesite="lax",
        path="/",
    )
    return _no_store(response)


def _save_avatar(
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


def _audit_actor(event: dict) -> str:
    return str(
        event.get("operator")
        or event.get("approver")
        or "系统"
    )


def _event_visible_to_identity(event: dict, identity: Identity) -> bool:
    if identity.can_approve:
        return True
    return bool(
        (
            identity.user_id
            and event.get("operator_id") == identity.user_id
        )
        or (
            identity.user_id
            and event.get("user_id") == identity.user_id
        )
        or event.get("operator") == identity.display_name
        or event.get("approver") == identity.display_name
    )


def _tickets_visible_to_identity(
    tickets: list[dict],
    identity: Identity,
) -> list[dict]:
    if identity.can_approve:
        return tickets
    return [
        ticket
        for ticket in tickets
        if (
            ticket.get("payload", {}).get("operator") == identity.display_name
            or (
                identity.user_id
                and ticket.get("payload", {}).get("operator_id")
                == identity.user_id
            )
        )
    ]


def _admin_overview_payload(limit: int, identity: Identity) -> dict:
    agent = get_agent()
    auth = get_auth()
    all_events = list(reversed(agent.audit.recent(limit)))
    if identity.can_approve:
        events = all_events
    else:
        events = [
            event
            for event in all_events
            if _event_visible_to_identity(event, identity)
        ]
    event_counts: Counter[str] = Counter()
    actor_events: Counter[str] = Counter()
    actor_calls: Counter[str] = Counter()
    actor_tool_calls: Counter[str] = Counter()
    actor_roles: dict[str, str] = {}
    daily_events: Counter[str] = Counter()
    daily_calls: Counter[str] = Counter()

    for event in events:
        event_name = str(event.get("event") or "unknown")
        actor = _audit_actor(event)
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
            "role_display_name": (
                "主管" if user.role == "supervisor" else "员工"
            ),
            "has_avatar": bool(user.avatar_filename),
            "created_at": user.created_at,
            "last_login_at": user.last_login_at,
            "status": user.status,
        }
        for user in visible_users
    ]
    pending_tickets = _tickets_visible_to_identity(
        agent.store.pending_tickets(),
        identity,
    )

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "window_limit": limit,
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
                event_counts["agent_error"]
                + event_counts["login_failed"]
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
    }


def _tool_catalog() -> list[dict]:
    agent = get_agent()
    context = ToolContext(
        store=agent.store,
        gate=agent.gate,
        memory=agent.memory,
        audit=agent.audit,
    )
    output = []
    for tool in build_tools(context):
        schema = tool.args_schema.model_json_schema()
        output.append({
            "name": tool.name,
            "description": tool.description,
            "params": schema.get("properties", {}),
            "required": schema.get("required", []),
        })
    return output


def _system_overview_payload() -> dict:
    agent = get_agent()
    auth = get_auth()
    knowledge = agent.knowledge.status()
    agents = agent.multi_agent.agent_catalog()
    tools = _tool_catalog()

    layers = [
        {
            "id": "experience",
            "title": "交互与账户层",
            "subtitle": "浏览器原生 HTML / CSS / JavaScript",
            "items": ["注册登录", "作业工作台", "调用审计后台", "系统架构页"],
        },
        {
            "id": "api",
            "title": "接口与安全层",
            "subtitle": "FastAPI + 签名 Session",
            "items": ["身份鉴权", "Origin 校验", "限流", "头像与账号存储"],
        },
        {
            "id": "orchestration",
            "title": "多 Agent 编排层",
            "subtitle": "LangChain / LangGraph + 规则快路径",
            "items": ["意图识别", "槽位补全", "专业 Agent 分派", "链路追踪"],
        },
        {
            "id": "control",
            "title": "风险与执行层",
            "subtitle": "确定性 RiskGate + 唯一写入服务",
            "items": ["硬阻断", "审批工单", "幂等控制", "回读校验"],
        },
        {
            "id": "data",
            "title": "数据与知识层",
            "subtitle": "库存 Store / PostgreSQL + 本地 RAG",
            "items": ["批次库存", "业务审计", "会话记忆", "制度知识库"],
        },
    ]
    boundaries = [
        {
            "title": "身份与权限边界",
            "tone": "blue",
            "items": [
                "员工可查询库存和发起业务，但不能审批。",
                "主管可审批和驳回，但审批前仍会重新核验库存与配额。",
                "申请人不能审批自己的工单，避免职责重叠。",
                "自助注册只能选择员工或持注册码的审批人，不能注入 admin 角色。",
                "员工后台只显示个人记录，主管后台才显示全量账号与业务记录。",
                "浏览器不能通过请求体伪造 operator、approver 或 role。",
            ],
        },
        {
            "title": "模型与数据边界",
            "tone": "green",
            "items": [
                "模型只负责理解语言、补槽和生成结构化提案。",
                "库存事实只能来自 Store、PostgreSQL 或受控工具返回。",
                "模型不能直接调用库存写入方法，也不能自行批准工单。",
                "RAG 只检索本地仓储文档，不代替实时库存查询。",
            ],
        },
        {
            "title": "库存写入边界",
            "tone": "orange",
            "items": [
                "所有写入统一经过 RiskGate、审批和唯一执行服务。",
                "无效 SKU、仓库、零/负数量、同仓调拨和库存不足会被硬阻断。",
                "超过角色数量或金额阈值、触碰禁调品类时生成审批工单。",
                "写入完成后必须通过前后库存差额和批次分配回读校验。",
            ],
        },
        {
            "title": "会话与审计边界",
            "tone": "red",
            "items": [
                "Session 默认 8 小时有效，Cookie 使用 HttpOnly 和 SameSite=Lax。",
                "会话存储键按服务器用户身份隔离，注销令牌会立即进入撤销表。",
                "同一会话同一动作在 300 秒内只执行一次。",
                "登录、对话、风险判断、工具执行和审批均写入审计。",
                "后台控制只读展示记录，库存变更必须回到工作台执行。",
            ],
        },
    ]
    skills = [
        {
            "name": "库存查询与预警",
            "description": "查询批次库存、效期和仓库分布，扫描临期与低库存。",
            "examples": ["查一下A仓的牛奶库存", "查看30天内临期商品"],
        },
        {
            "name": "仓储业务办理",
            "description": "把自然语言需求转换为入库、出库和跨仓调拨提案。",
            "examples": ["入库100箱洗衣液到C仓", "从A仓调20箱牛奶到B仓"],
        },
        {
            "name": "盘点与账实校正",
            "description": "读取账面库存并生成盘点调整提案，执行后校验账实一致。",
            "examples": ["盘点A仓，牛奶实盘800箱"],
        },
        {
            "name": "审批与风险控制",
            "description": "按角色配额、金额、库存和品类规则决定放行、审批或阻断。",
            "examples": ["从A仓出库600箱牛奶", "审批待处理调拨工单"],
        },
        {
            "name": "RAG 制度问答",
            "description": "从本地仓储制度、安全规则和常见问题中检索并返回来源。",
            "examples": ["库存不足怎么处理", "审批规则是什么"],
        },
        {
            "name": "账户与调用审计",
            "description": "个人账号、头像、角色权限和调用记录统计。",
            "examples": ["注册员工账号", "查看昨天谁调用了库存工具"],
        },
    ]
    return {
        "project": {
            "name": "货物管理多 Agent",
            "description": "面向仓储业务的受控智能体工作流",
            "architecture": "多 Agent + 确定性风控 + 唯一写入执行",
        },
        "summary": {
            "agents": len(agents),
            "tools": len(tools),
            "knowledge_documents": knowledge["documents"],
            "knowledge_chunks": knowledge["chunks"],
            "registered_users": len(auth.users.list_all()),
            "sku_count": len(agent.store.catalog),
            "model": agent.llm_name,
            "warehouses": list(WAREHOUSES.keys()),
        },
        "layers": layers,
        "agents": [
            {"name": name, **definition}
            for name, definition in agents.items()
        ],
        "skills": skills,
        "tools": tools,
        "boundaries": boundaries,
        "knowledge_sources": knowledge["sources"],
        "role_limits": [
            {
                "role": role,
                "display_name": (
                    "主管" if role == "supervisor" else "员工"
                ),
                "qty": limits["qty"],
                "value": limits["value"],
                "can_approve": limits["can_approve"],
            }
            for role, limits in config.ROLE_LIMITS.items()
            if role in {"warehouse_keeper", "supervisor"}
        ],
        "runtime": {
            "idempotency_seconds": config.IDEM_WINDOW_SECONDS,
            "expiry_warn_days": config.EXPIRY_WARN_DAYS,
            "expiry_urgent_days": config.EXPIRY_URGENT_DAYS,
            "session_max_entries": config.SESSION_MAX_ENTRIES,
            "approver_registration_configured": auth.approver_registration_configured,
            "audit_path": os.getenv("AUDIT_PATH", "data/audit.jsonl"),
            "knowledge_path": knowledge.get("directory") or os.getenv(
                "KNOWLEDGE_PATH", "knowledge"
            ),
        },
    }


@app.get("/login", include_in_schema=False)
def login_page(request: Request):
    if optional_identity(request) is not None:
        return RedirectResponse("/", status_code=303)
    return _no_store(FileResponse(STATIC_DIR / "login.html"))


@app.get("/register", include_in_schema=False)
def employee_registration_entry(request: Request):
    if optional_identity(request) is not None:
        return RedirectResponse("/", status_code=303)
    return RedirectResponse("/login?mode=register", status_code=303)


@app.get("/register/approver", include_in_schema=False)
def approver_registration_entry(request: Request):
    if optional_identity(request) is not None:
        return RedirectResponse("/", status_code=303)
    return RedirectResponse("/login?mode=approver", status_code=303)


@app.post("/auth/login")
def auth_login(request: Request, req: LoginRequest):
    validate_origin(request)
    auth = get_auth()
    client_ip = request.client.host if request.client else "unknown"
    if auth.rate_limiter.is_limited(client_ip):
        raise LoginRateLimited()

    identity = auth.authenticate(req.password, req.nickname)
    if identity is None:
        auth.rate_limiter.record_failure(client_ip)
        get_agent().audit.write(
            "login_failed",
            operator=req.nickname or "legacy-password",
        )
        return _no_store(JSONResponse(
            status_code=401,
            content={
                "status": "error",
                "reply": "账号或密码错误" if req.nickname else "密码错误",
            },
        ))

    auth.rate_limiter.clear(client_ip)
    get_agent().audit.write(
        "login_success",
        operator=identity.display_name,
        role=identity.role,
        user_id=identity.user_id,
    )
    return _session_response(request, auth, identity)


@app.post("/auth/register")
def auth_register(request: Request, req: RegisterRequest):
    validate_origin(request)
    auth = get_auth()
    client_ip = request.client.host if request.client else "unknown"
    if auth.registration_limiter.is_limited(client_ip):
        raise LoginRateLimited()

    if req.role == "supervisor" and not auth.approver_registration_configured:
        return _no_store(JSONResponse(
            status_code=503,
            content={
                "status": "unavailable",
                "reply": "审批人注册暂未配置，请联系管理员设置独立注册码",
            },
        ))
    if req.role == "supervisor" and not auth.verify_approver_registration_code(
        req.approver_code
    ):
        auth.registration_limiter.record_failure(client_ip)
        return _no_store(JSONResponse(
            status_code=403,
            content={"status": "forbidden", "reply": "审批人注册码错误"},
        ))

    try:
        avatar = decode_avatar_data_url(req.avatar_data_url)
        display_nickname = normalize_nickname(req.nickname)
        user = auth.users.create_user(display_nickname, req.password, req.role)
    except DuplicateNickname:
        auth.registration_limiter.record_failure(client_ip)
        return _no_store(JSONResponse(
            status_code=409,
            content={"status": "error", "reply": "该昵称已被使用"},
        ))
    except ValueError as exc:
        auth.registration_limiter.record_failure(client_ip)
        return _no_store(JSONResponse(
            status_code=400,
            content={"status": "error", "reply": str(exc)},
        ))

    try:
        _save_avatar(auth, user.id, avatar)
    except Exception:
        auth.users.delete(user.id)
        raise

    auth.registration_limiter.clear(client_ip)
    refreshed_user = auth.users.get(user.id)
    if refreshed_user is None:
        return _no_store(JSONResponse(
            status_code=500,
            content={"status": "error", "reply": "注册失败，请稍后重试"},
        ))
    auth.users.mark_login(refreshed_user.id)
    identity = auth.identity_for_user(refreshed_user)
    get_agent().audit.write(
        "user_registered",
        operator=identity.display_name,
        role=identity.role,
        user_id=identity.user_id,
    )
    return _session_response(request, auth, identity, status_code=201)


@app.get("/auth/me")
def auth_me(identity: Identity = Depends(require_identity)) -> dict:
    return _no_store(JSONResponse({
        "authenticated": True,
        **_identity_payload(identity),
    }))


@app.get("/avatars/{user_id}", include_in_schema=False)
def user_avatar(
        user_id: str,
        identity: Identity = Depends(require_identity),
):
    if identity.user_id != user_id:
        return JSONResponse(
            status_code=403,
            content={"status": "forbidden", "reply": "无权访问该头像"},
        )
    auth = get_auth()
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


@app.post("/auth/logout")
def auth_logout(
        request: Request,
        identity: Identity = Depends(require_identity),
):
    validate_origin(request)
    get_auth().revoke_session(identity)
    get_agent().audit.write(
        "logout",
        operator=identity.display_name,
        role=identity.role,
        user_id=identity.user_id,
    )
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(
        key=SESSION_COOKIE,
        path="/",
        secure=get_auth().cookie_secure(request.url.scheme),
        httponly=True,
        samesite="lax",
    )
    return _no_store(response)


@app.get("/", include_in_schema=False)
def index(request: Request):
    if optional_identity(request) is None:
        return RedirectResponse("/login", status_code=303)
    return _no_store(FileResponse(STATIC_DIR / "index.html"))


@app.get("/admin", include_in_schema=False)
def admin_page(request: Request):
    if optional_identity(request) is None:
        return RedirectResponse("/login", status_code=303)
    return _no_store(FileResponse(STATIC_DIR / "admin.html"))


@app.get("/admin/overview")
def admin_overview(
        limit: int = Query(500, ge=20, le=1000),
        identity: Identity = Depends(require_identity),
) -> dict:
    return _admin_overview_payload(limit, identity)


@app.get("/system", include_in_schema=False)
def system_page(request: Request):
    if optional_identity(request) is None:
        return RedirectResponse("/login", status_code=303)
    return _no_store(FileResponse(STATIC_DIR / "system.html"))


@app.get("/system/overview")
def system_overview(_: Identity = Depends(require_identity)) -> dict:
    return _system_overview_payload()


@app.get("/health")
def health() -> dict:
    a = get_agent()
    knowledge = a.knowledge.status()
    return {
        "ok": True,
        "model": a.llm_name,
        "sku_count": len(a.store.catalog),
        "architecture": "multi_agent",
        "agent_count": len(a.multi_agent.agent_catalog()),
        "knowledge_documents": knowledge["documents"],
        "knowledge_chunks": knowledge["chunks"],
    }


@app.get("/docs", include_in_schema=False)
def api_docs(request: Request):
    if optional_identity(request) is None:
        return RedirectResponse("/login", status_code=303)
    return get_swagger_ui_html(
        openapi_url="/openapi.json",
        title=app.title + " API 文档",
    )


@app.get("/openapi.json", include_in_schema=False)
def openapi_schema(_: Identity = Depends(require_identity)) -> dict:
    return app.openapi()


@app.get("/agents")
def agents(_: Identity = Depends(require_identity)) -> dict:
    catalog = get_agent().multi_agent.agent_catalog()
    return {"count": len(catalog), "agents": catalog}


@app.get("/knowledge/status")
def knowledge_status(_: Identity = Depends(require_identity)) -> dict:
    return get_agent().knowledge.status()


@app.get("/knowledge/search")
def knowledge_search(
        q: str = Query(min_length=1, max_length=500),
        top_k: int = Query(3, ge=1, le=8),
        _: Identity = Depends(require_identity),
) -> dict:
    return get_agent().knowledge.retrieval_payload(q, top_k)


@app.post("/knowledge/reload")
def knowledge_reload(
        request: Request,
        _: Identity = Depends(require_supervisor),
) -> dict:
    validate_origin(request)
    return get_agent().knowledge.reload()


@app.post("/chat")
def chat(req: ChatRequest, request: Request,
         identity: Identity = Depends(require_identity)) -> dict:
    validate_origin(request)
    operator = identity.display_name
    return get_agent().handle(
        req.text,
        _server_session_id(identity, req.session_id),
        operator,
        identity.role,
        operator_id=identity.user_id,
    )


@app.post("/approve")
def approve(req: ApproveRequest, request: Request,
            identity: Identity = Depends(require_supervisor)) -> dict:
    validate_origin(request)
    result = get_agent().approve(
        req.ticket_id,
        approver=identity.display_name,
        role=identity.role,
        approver_id=identity.user_id,
    )
    if result.get("status") == "forbidden":
        return JSONResponse(status_code=403, content=result)
    return result


@app.post("/reject")
def reject(req: RejectRequest, request: Request,
           identity: Identity = Depends(require_supervisor)) -> dict:
    validate_origin(request)
    result = get_agent().reject_ticket(
        req.ticket_id,
        approver=identity.display_name,
        role=identity.role,
        approver_id=identity.user_id,
    )
    if result.get("status") == "forbidden":
        return JSONResponse(status_code=403, content=result)
    return result


@app.get("/history")
def history(
        session_id: str = Query("default", min_length=1, max_length=128),
        identity: Identity = Depends(require_identity),
) -> dict:
    a = get_agent()
    storage_session_id = _server_session_id(identity, session_id)
    session = a.memory.get(storage_session_id)
    return {
        "session_id": session_id,
        "turns": session.turns,
        "history": session.history,
        "pending": session.pending,
        "pending_ticket": session.pending_ticket,
    }


@app.get("/stock")
def stock(
        sku: str | None = Query(None, description="按 SKU 过滤，如 SKU-1001"),
        warehouse: str | None = Query(None, description="按仓库过滤，如 WH-A"),
        _: Identity = Depends(require_identity),
) -> dict:
    a = get_agent()
    rows = []
    for line in a.store.lines():
        if sku and line.sku != sku:
            continue
        if warehouse and line.warehouse != warehouse:
            continue
        info = a.store.sku_info(line.sku)
        if line.qty <= 0:
            continue
        rows.append({
            "sku": line.sku,
            "name": info.name if info else line.sku,
            "warehouse": line.warehouse,
            "batch": line.batch,
            "qty": line.qty,
            "expiry": str(line.exp_date),
        })
    return {"count": len(rows), "rows": rows}


@app.get("/dashboard")
def dashboard(identity: Identity = Depends(require_identity)) -> dict:
    a = get_agent()
    rows: list[dict] = []
    totals_by_stock: dict[tuple[str, str], int] = {}
    for line in a.store.lines():
        if line.qty <= 0:
            continue
        info = a.store.sku_info(line.sku)
        days = line.days_to_expire()
        rows.append({
            "sku": line.sku,
            "name": info.name if info else line.sku,
            "unit": info.unit if info else "件",
            "category": info.category if info else "未分类",
            "warehouse": line.warehouse,
            "warehouse_name": WAREHOUSES.get(line.warehouse, line.warehouse),
            "batch": line.batch,
            "qty": line.qty,
            "expiry": line.exp_date.isoformat() if line.exp_date else None,
            "days_to_expire": days,
            "urgent": days is not None and days <= config.EXPIRY_URGENT_DAYS,
        })
        key = (line.sku, line.warehouse)
        totals_by_stock[key] = totals_by_stock.get(key, 0) + line.qty

    expiring = [
        row for row in rows
        if row["days_to_expire"] is not None
        and row["days_to_expire"] <= config.EXPIRY_WARN_DAYS
    ]
    low_stock = []
    for (sku, wh), qty in totals_by_stock.items():
        safety = config.SAFETY_STOCK.get(sku, config.DEFAULT_SAFETY_STOCK)
        if qty < safety:
            info = a.store.sku_info(sku)
            low_stock.append({
                "sku": sku,
                "name": info.name if info else sku,
                "warehouse": wh,
                "warehouse_name": WAREHOUSES.get(wh, wh),
                "qty": qty,
                "safety": safety,
                "gap": safety - qty,
            })

    tickets = _tickets_visible_to_identity(a.store.pending_tickets(), identity)
    return {
        "as_of": date.today().isoformat(),
        "summary": {
            "sku_count": len({row["sku"] for row in rows}),
            "category_count": len({row["category"] for row in rows}),
            "warehouse_count": len({row["warehouse"] for row in rows}),
            "total_qty": sum(row["qty"] for row in rows),
            "low_stock_count": len(low_stock),
            "expiring_count": len(expiring),
            "urgent_count": sum(1 for row in expiring if row["urgent"]),
            "pending_ticket_count": len(tickets),
        },
        "rows": rows,
        "low_stock": sorted(low_stock, key=lambda item: (item["warehouse"], item["sku"])),
        "expiring": sorted(expiring, key=lambda item: item["days_to_expire"]),
        "tickets": tickets,
    }


@app.get("/tickets")
def tickets(identity: Identity = Depends(require_identity)) -> dict:
    open_items = _tickets_visible_to_identity(
        get_agent().store.pending_tickets(),
        identity,
    )
    return {"count": len(open_items), "rows": open_items}


@app.get("/tools")
def tools(_: Identity = Depends(require_identity)) -> list[dict]:
    return _tool_catalog()


@app.get("/audit")
def audit(
        limit: int = Query(20, ge=1, le=500),
        identity: Identity = Depends(require_identity),
) -> list[dict]:
    return [
        event
        for event in get_agent().audit.recent(limit)
        if _event_visible_to_identity(event, identity)
    ]


@app.get("/static/{file_path:path}")
def static_file(file_path: str, request: Request):
    """登录页所需静态资源匿名；其他静态文件需要有效会话。"""
    requested = (STATIC_DIR / file_path).resolve()
    try:
        requested.relative_to(STATIC_DIR.resolve())
    except ValueError:
        return JSONResponse(status_code=404, content={"status": "error", "reply": "文件不存在"})
    if not requested.is_file():
        return JSONResponse(status_code=404, content={"status": "error", "reply": "文件不存在"})
    if file_path != "login.html" and optional_identity(request) is None:
        return RedirectResponse("/login", status_code=303)
    return FileResponse(requested)


if __name__ == "__main__":
    print("cargo_agent_lc.app 是 ASGI 应用模块，请这样启动：")
    print("    python run_server.py")
    print("    uvicorn cargo_agent_lc.app:app --reload")
