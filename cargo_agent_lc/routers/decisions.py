"""Versioned multi-warehouse analysis, confirmation and receipt-only reporting."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..auth import Identity
from ..dependencies import auth_from, require_supervisor, validate_origin
from .. import config
from ..services import decisions as service
from ..services.session_service import no_store, consume_quota, user_quota_subject
from datetime import datetime, timezone

router = APIRouter(prefix="/planning/tasks")


class Version(BaseModel):
    version: int = Field(ge=1)


def validate_action(request, user):
    validate_origin(request)
    consume_quota(auth_from(request), bucket="chat_user", subject=user_quota_subject(user),
                  limit=config.CHAT_QUOTA_PER_MINUTE)


def check(task, user, version=None):
    try:
        service.access(task, user)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    if version is not None and version != task["version"]:
        raise HTTPException(409, "版本已变化，请刷新方案")


def show(task):
    return no_store(JSONResponse(service.report(task)))


@router.post("")
def create(body: service.PlanRequest, request: Request, user: Identity = Depends(require_supervisor)):
    validate_action(request, user)
    agent = request.app.state.agent
    try:
        task = service.plan(agent, user, body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    agent.audit.write("plan_created", task=task["id"], operator_id=user.user_id,
                      operator=user.display_name, warehouses=list(task["snapshots"]))
    agent.store.update_workflow("task/"+task["id"], lambda data: data.update(task))
    return show(task)


@router.get("/{task_id}")
def get(task_id: str, request: Request, user: Identity = Depends(require_supervisor)):
    store = request.app.state.agent.store
    task = store.workflow("task/"+task_id)
    check(task, user)
    return show(service.reconcile(store, task))


@router.get("/{task_id}/receipts/{line_id}")
def receipt(task_id: str, line_id: str, request: Request, user: Identity = Depends(require_supervisor)):
    store = request.app.state.agent.store
    task = store.workflow("task/"+task_id)
    check(task, user)
    row = next((r for r in task["rows"] if r["request_id"] == line_id), None)
    if not row or row["status"] not in service.ACTIVE | {"posted"}:
        raise HTTPException(404, "无已核对单据")
    row["status"] = "review"
    service.reconcile(store, task)
    if row["status"] != "posted":
        raise HTTPException(409, "单据待核对，请刷新报告")
    q = task["inputs"]
    return no_store(JSONResponse(dict(order=row["order"], sku=q["sku"], batch=q["batch"],
                                      source=q["source"], destination=row["warehouse"], qty=row["qty"],
                                      unit=q["unit"], operator=row["operator"])))


@router.post("/{task_id}/select")
def select(task_id: str, body: service.Confirm, request: Request,
           user: Identity = Depends(require_supervisor)):
    validate_origin(request)
    store = request.app.state.agent.store
    key = "task/"+task_id
    draft = store.workflow(key)
    check(draft, user, body.version)
    try:
        service.select(draft, body, request.app.state.agent, user)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    def update(task):
        check(task, user, body.version)
        task.update(draft)
        task["version"] += 1
        return task

    updated = store.update_workflow(key, update)
    request.app.state.agent.audit.write(
        "plan_cancelled" if body.cancel else "plan_selected", task=task_id,
        version=updated["version"], operator=user.display_name, operator_id=user.user_id,
        warehouses=list(updated["snapshots"]), selected=body.selected)
    return show(service.reconcile(store, updated))


@router.post("/{task_id}/confirm")
def confirm(task_id: str, body: Version, request: Request, user: Identity = Depends(require_supervisor)):
    validate_action(request, user)
    agent = request.app.state.agent
    store, key = agent.store, "task/"+task_id
    task = store.workflow(key)
    check(task, user, body.version)
    service.reconcile(store, task)
    if task["status"] not in {"ready", "executing"}:
        raise HTTPException(409, "请先保存勾选项并核对方案")
    if any(r["status"] in service.ACTIVE | {"failed", "invalid", "rejected"} for r in task["rows"]):
        raise HTTPException(409, "关联行尚未结清或已失效，暂停后续提交")
    row = next((r for r in task["rows"] if r["status"] in {"ready", "queued"}), None)
    if row is None:
        raise HTTPException(409, "没有可执行明细")
    agent.audit.write("plan_confirmed", critical=True, task=task_id, version=body.version,
                      operator=user.display_name, operator_id=user.user_id,
                      warehouses=list(task["snapshots"]), line=row["request_id"], qty=row["qty"])

    def claim(current):
        check(current, user, body.version)
        for r in task["rows"]:
            if r["status"] == "ready":
                r.update(status="queued")
        row.update(status="processing", confirmed=row["qty"], started=datetime.now(timezone.utc).timestamp())
        task.update(status="executing", version=body.version+1)
        current.update(task)
    store.update_workflow(key, claim)
    outcome = service.execute_next(agent, user, task, row)

    def finish(current):
        check(current, user)
        for r in current["rows"]:
            if r["request_id"] == row["request_id"]:
                r.update(outcome)
        current["version"] += 1
        return current
    return show(service.reconcile(store, store.update_workflow(key, finish)))
