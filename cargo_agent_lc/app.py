"""FastAPI 服务入口：密码登录、HttpOnly Session、API 与 Web 工作台。"""
from __future__ import annotations

import os
import secrets
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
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


harden_console()

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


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

    password: str = Field(min_length=1, max_length=256, repr=False)


def _no_store(response):
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/login", include_in_schema=False)
def login_page(request: Request):
    if optional_identity(request) is not None:
        return RedirectResponse("/", status_code=303)
    return _no_store(FileResponse(STATIC_DIR / "login.html"))


@app.post("/auth/login")
def auth_login(request: Request, req: LoginRequest):
    validate_origin(request)
    auth = get_auth()
    client_ip = request.client.host if request.client else "unknown"
    if auth.rate_limiter.is_limited(client_ip):
        raise LoginRateLimited()

    identity = auth.authenticate(req.password)
    if identity is None:
        auth.rate_limiter.record_failure(client_ip)
        return _no_store(JSONResponse(
            status_code=401,
            content={"status": "error", "reply": "密码错误"},
        ))

    auth.rate_limiter.clear(client_ip)
    token = auth.issue_session(identity)
    response = JSONResponse({
        "status": "ok",
        "role": identity.role,
        "display_name": identity.display_name,
        "expires_at": identity.expires_at,
        "redirect": "/",
    })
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


@app.get("/auth/me")
def auth_me(identity: Identity = Depends(require_identity)) -> dict:
    return _no_store(JSONResponse({
        "authenticated": True,
        "role": identity.role,
        "display_name": identity.display_name,
        "can_approve": identity.can_approve,
        "created_at": identity.created_at,
        "expires_at": identity.expires_at,
    }))


@app.post("/auth/logout")
def auth_logout(
        request: Request,
        identity: Identity = Depends(require_identity),
):
    validate_origin(request)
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
    operator = f"session:{identity.role}"
    return get_agent().handle(req.text, req.session_id, operator, identity.role)


@app.post("/approve")
def approve(req: ApproveRequest, request: Request,
            identity: Identity = Depends(require_supervisor)) -> dict:
    validate_origin(request)
    return get_agent().approve(
        req.ticket_id, approver=identity.display_name, role=identity.role
    )


@app.post("/reject")
def reject(req: RejectRequest, request: Request,
           identity: Identity = Depends(require_supervisor)) -> dict:
    validate_origin(request)
    return get_agent().reject_ticket(
        req.ticket_id, approver=identity.display_name, role=identity.role
    )


@app.get("/history")
def history(
        session_id: str = Query("default", min_length=1, max_length=128),
        _: Identity = Depends(require_identity),
) -> dict:
    a = get_agent()
    session = a.memory.get(session_id)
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
def dashboard(_: Identity = Depends(require_identity)) -> dict:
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

    tickets = a.store.pending_tickets()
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
def tickets(_: Identity = Depends(require_identity)) -> dict:
    open_items = get_agent().store.pending_tickets()
    return {"count": len(open_items), "rows": open_items}


@app.get("/tools")
def tools(_: Identity = Depends(require_identity)) -> list[dict]:
    a = get_agent()
    ctx = ToolContext(store=a.store, gate=a.gate, memory=a.memory, audit=a.audit)
    out = []
    for tool in build_tools(ctx):
        schema = tool.args_schema.model_json_schema()
        out.append({
            "name": tool.name,
            "description": tool.description,
            "params": schema.get("properties", {}),
            "required": schema.get("required", []),
        })
    return out


@app.get("/audit")
def audit(
        limit: int = Query(20, ge=1, le=500),
        _: Identity = Depends(require_identity),
) -> list[dict]:
    return get_agent().audit.recent(limit)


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
