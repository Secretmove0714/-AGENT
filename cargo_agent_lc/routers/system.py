"""系统说明、健康探针与 OpenAPI 文档路由。"""
from __future__ import annotations

import os
import secrets
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response

from ..auth import Identity
from ..dependencies import auth_from, optional_identity, require_identity
from ..observability import METRICS
from ..services.catalog_service import system_overview_payload
from ..services.session_service import no_store

router = APIRouter()
STATIC_DIR = Path(__file__).resolve().parents[2] / "static"


@router.get("/system", include_in_schema=False)
def system_page(request: Request):
    if optional_identity(request) is None:
        return RedirectResponse("/login", status_code=303)
    return no_store(FileResponse(STATIC_DIR / "system.html"))


@router.get("/system/overview")
def system_overview(
        request: Request,
        _: Identity = Depends(require_identity),
) -> dict:
    return system_overview_payload(
        request.app.state.agent,
        auth_from(request),
    )


@router.get("/health")
def health(request: Request) -> dict:
    agent = request.app.state.agent
    knowledge = agent.knowledge.status()
    return {
        "ok": True,
        "model": agent.llm_name,
        "sku_count": len(agent.store.catalog),
        "architecture": "multi_agent",
        "agent_count": len(agent.multi_agent.agent_catalog()),
        "knowledge_documents": knowledge["documents"],
        "knowledge_chunks": knowledge["chunks"],
        "audit_ok": agent.audit.health()["ok"],
    }


@router.get("/health/live")
def health_live() -> dict:
    return {"ok": True, "status": "live"}


def _check_store(store) -> dict:
    pool = getattr(store, "pool", None)
    if pool is not None:
        try:
            with pool.connection() as conn:
                conn.execute("SELECT 1").fetchone()
            return {"ok": True, "backend": "postgresql"}
        except Exception as exc:
            return {
                "ok": False,
                "backend": "postgresql",
                "error": type(exc).__name__,
            }
    snapshot_path = getattr(store, "snapshot_path", None)
    if snapshot_path is not None:
        try:
            snapshot_path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                prefix=".snapshot-ready-",
                dir=str(snapshot_path.parent),
                delete=True,
            ) as probe:
                probe.write(b"probe\n")
                probe.flush()
                os.fsync(probe.fileno())
            return {"ok": True, "backend": "snapshot"}
        except OSError as exc:
            return {
                "ok": False,
                "backend": "snapshot",
                "error": type(exc).__name__,
            }
    return {"ok": True, "backend": "memory"}


@router.get("/health/ready")
def health_ready(request: Request):
    agent = request.app.state.agent
    database = _check_store(agent.store)
    knowledge_status = agent.knowledge.status()
    knowledge = {
        "ok": bool(knowledge_status.get("enabled"))
        and int(knowledge_status.get("documents") or 0) > 0,
        "documents": knowledge_status.get("documents", 0),
    }
    audit = agent.audit.check_writable()
    audit_health = agent.audit.health()
    ready = bool(
        database.get("ok")
        and knowledge.get("ok")
        and audit.get("ok")
        and audit_health.get("ok")
    )
    content = {
        "ok": ready,
        "status": "ready" if ready else "degraded",
        "checks": {
            "database": database,
            "knowledge": knowledge,
            "audit": {**audit, "health": audit_health},
        },
    }
    return JSONResponse(status_code=200 if ready else 503, content=content)


@router.get("/docs", include_in_schema=False)
def api_docs(request: Request):
    if optional_identity(request) is None:
        return RedirectResponse("/login", status_code=303)
    return no_store(FileResponse(STATIC_DIR / "docs.html"))


@router.get("/openapi.json", include_in_schema=False)
def openapi_schema(
        request: Request,
        _: Identity = Depends(require_identity),
) -> dict:
    return request.app.openapi()


@router.get("/metrics", include_in_schema=False)
def metrics(request: Request):
    configured_token = os.getenv("METRICS_TOKEN", "").strip()
    authorization = request.headers.get("authorization", "")
    bearer_ok = bool(configured_token) and secrets.compare_digest(
        authorization.encode("utf-8"),
        f"Bearer {configured_token}".encode("utf-8"),
    )
    if not bearer_ok:
        identity = optional_identity(request)
        if identity is None:
            return JSONResponse(
                status_code=401,
                content={"status": "unauthorized", "reply": "请先登录"},
            )
        if not identity.can_approve:
            return JSONResponse(
                status_code=403,
                content={"status": "forbidden", "reply": "仅主管可读取指标"},
            )
    return Response(
        content=METRICS.render_prometheus(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )
