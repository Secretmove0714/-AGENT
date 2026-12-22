"""FastAPI 应用工厂入口。

路由按业务域拆分在 routers/，业务逻辑位于 services/ 与领域层；本模块只保留
应用生命周期、中间件、异常处理和静态资源入口，保持全部既有 HTTP 路径兼容。
"""
from __future__ import annotations

import os
import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

if __package__ in (None, ""):
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "cargo_agent_lc"

from . import __version__
from .audit import AuditLog
from .auth import AuthManager, Identity
from .budget import BudgetExceeded
from .console import harden_console
from .dependencies import (
    optional_identity as _optional_identity,
    require_identity as require_identity,
    require_supervisor as require_supervisor,
    validate_origin as validate_origin,
)
from .errors import (
    AuthenticationRequired,
    LoginRateLimited,
    OriginRejected,
    PermissionDenied,
    QuotaExceeded,
)
from .image_safety import AVATAR_MAX_BYTES as AVATAR_MAX_BYTES
from .network import client_ip, external_scheme
from .observability import configure_logging, observability_middleware
from .routers import admin, approvals, auth, decisions, system, workbench
from .services.avatar_service import (
    AVATAR_DATA_URL_MAX_LENGTH as AVATAR_DATA_URL_MAX_LENGTH,
    decode_avatar_data_url as decode_avatar_data_url,
)

harden_console()

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(application: FastAPI):
    configure_logging()
    # 完整认证配置必须由环境提供，缺失时启动失败，绝不使用弱默认密码。
    auth_manager = AuthManager.from_env()
    application.state.auth = auth_manager
    from .agent import build_store

    store = build_store()
    audit_path = os.getenv("AUDIT_PATH", "data/audit.jsonl") or None
    audit_backend = None
    if os.getenv("DB_URL", "").strip() and hasattr(store, "pool"):
        from .pg_audit import PgAuditBackend

        audit_backend = PgAuditBackend(store.pool)
    audit_log = AuditLog(audit_path, backend=audit_backend)
    application.state.audit = audit_log

    def model_quota_check(subject: str) -> None:
        from . import config

        if config.MODEL_QUOTA_PER_MINUTE <= 0:
            return
        allowed, retry_after = auth_manager.quota_limiter.consume(
            "model_call",
            subject,
            config.MODEL_QUOTA_PER_MINUTE,
            config.QUOTA_WINDOW_SECONDS,
        )
        if not allowed:
            raise BudgetExceeded(
                "model_quota",
                "模型调用配额已用完，请稍后再试",
                retry_after=retry_after,
            )

    from .agent import CargoAgentLC

    application.state.agent = CargoAgentLC(
        store=store,
        audit_log=audit_log,
        model_quota_check=model_quota_check,
    )
    from .tools import deliver_audit
    from .services.approval_service import recover_stale_tickets

    async def retry_audits():
        while True:
            try:
                await asyncio.to_thread(recover_stale_tickets, store, audit_log)
                batch = await asyncio.to_thread(store.pending_audits)
                for order, events in batch:
                    await asyncio.to_thread(deliver_audit, store, audit_log, order, events)
            except Exception:
                logging.getLogger(__name__).exception("inventory_audit_retry_failed")
            try:
                import time
                retention = int(os.getenv("RECEIPT_ARCHIVE_DAYS", "90"))
                if retention > 0:
                    await asyncio.to_thread(store.archive_receipts, time.time() - retention * 86400)
            except Exception:
                logging.getLogger(__name__).exception("receipt_archive_failed")
            await asyncio.sleep(30)

    worker = asyncio.create_task(retry_audits())
    try:
        yield
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        auth_manager.close()
        close_store = getattr(store, "close", None)
        if callable(close_store):
            close_store()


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
async def request_observability(request: Request, call_next):
    return await observability_middleware(request, call_next)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self'; "
        "font-src 'self'; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "object-src 'none'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'",
    )
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
    )
    if external_scheme(request) == "https":
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    return response


def get_agent():
    return app.state.agent


def get_auth() -> AuthManager:
    return app.state.auth


def optional_identity(request: Request) -> Identity | None:
    return _optional_identity(request)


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
        content={"status": "forbidden", "reply": exc.reply},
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


@app.exception_handler(QuotaExceeded)
async def quota_exceeded_handler(
        request: Request, exc: QuotaExceeded) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={
            "status": "rate_limited",
            "reply": "访问配额已用完，请稍后再试",
            "retry_after_seconds": exc.retry_after,
        },
        headers={
            "Cache-Control": "no-store",
            "Retry-After": str(exc.retry_after),
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    if request.url.path == "/auth/login":
        auth = get_auth()
        address = client_ip(request)
        if auth.rate_limiter.is_limited(address):
            return JSONResponse(
                status_code=429,
                content={
                    "status": "rate_limited",
                    "reply": "尝试次数过多，请稍后再试",
                },
                headers={"Cache-Control": "no-store"},
            )
        auth.rate_limiter.record_failure(address)
        return JSONResponse(
            status_code=401,
            content={"status": "error", "reply": "密码错误"},
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse(status_code=422, content={"detail": exc.errors()})


@app.exception_handler(Exception)
async def unhandled_exception_handler(
        request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=500, content={
        "status": "error",
        "reply": (
            f"服务内部错误：{type(exc).__name__}。"
            "操作未生效，请稍后重试或联系管理员。"
        ),
    })


app.include_router(auth.router)
app.include_router(approvals.router)
app.include_router(decisions.router)
app.include_router(workbench.router)
app.include_router(admin.router)
app.include_router(system.router)


@app.get("/static/{file_path:path}")
def static_file(file_path: str, request: Request):
    """登录页所需静态资源匿名；其他静态文件需要有效会话。"""
    requested = (STATIC_DIR / file_path).resolve()
    try:
        requested.relative_to(STATIC_DIR.resolve())
    except ValueError:
        return JSONResponse(
            status_code=404,
            content={"status": "error", "reply": "文件不存在"},
        )
    if not requested.is_file():
        return JSONResponse(
            status_code=404,
            content={"status": "error", "reply": "文件不存在"},
        )
    public_files = {"login.html", "css/login.css", "js/login.js"}
    if file_path not in public_files and optional_identity(request) is None:
        return RedirectResponse("/login", status_code=303)
    response = FileResponse(requested)
    # 静态页面与脚本没有内容哈希文件名，必须每次重新验证 ETag，
    # 防止新版 HTML 与旧版 CSS/JS 混用导致布局错乱。
    response.headers["Cache-Control"] = "no-cache"
    return response


if __name__ == "__main__":
    print("cargo_agent_lc.app 是 ASGI 应用模块，请这样启动：")
    print("    python run_server.py")
    print("    uvicorn cargo_agent_lc.app:app --reload")
