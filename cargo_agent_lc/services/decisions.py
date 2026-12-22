"""Bounded, deterministic planning for one SKU and one dated outbound batch."""
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
from uuid import uuid4
from typing import Literal
from pydantic import StrictInt

from pydantic import BaseModel, ConfigDict, Field

from ..models import Intent, ParsedIntent
from ..request_identity import approval_id, inventory_expectation, request_key
from .session_service import actor_scope

STEPS = ["核对范围", "读取批次", "核对销量和在途", "计算临期风险", "分配数量", "独立复核"]
ACTIVE = {"processing", "review", "pending"}
TERMINAL = {"posted", "cancelled", "failed", "invalid", "rejected"}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class Feed(Strict):
    system: str = Field(min_length=1, max_length=80)
    line: str = Field(min_length=1, max_length=100)
    kind: Literal["sale", "return", "transit"]
    warehouse: str
    sku: str
    unit: str
    day: date
    collected: datetime
    qty: int = Field(ge=0, le=10**9, strict=True)


class Destination(Strict):
    warehouse: str
    days: int = Field(ge=0, le=365, strict=True)
    gap: int = Field(ge=0, le=10**8, strict=True)
    capacity: int = Field(ge=0, le=10**8, strict=True)


class PlanRequest(Strict):
    sku: str = Field(min_length=1, max_length=80)
    unit: str = Field(min_length=1, max_length=20)
    source: str
    batch: str = Field(min_length=1, max_length=80)
    horizon: int = Field(default=30, ge=1, le=365, strict=True)
    safety: int = Field(ge=0, le=10**8, strict=True)
    targets: list[Destination] = Field(min_length=1, max_length=20)
    feed: list[Feed] = Field(default_factory=list, max_length=5000)
    source_mode: Literal["provided", "connector"] = "provided"
    reason: str = Field(min_length=1, max_length=300)


class Confirm(Strict):
    version: int = Field(ge=1)
    selected: dict[str, StrictInt] = Field(max_length=20)
    cancel: bool = False


def read_feed(q, scope):
    """Read only a server-configured export. Users cannot provide paths or URLs."""
    path = os.getenv("PLAN_FEED_PATH")
    if not path or q.feed:
        raise ValueError("未配置只读数据源，或同时提供了多种来源")
    try:
        with Path(path).open("rb") as file:
            raw = file.read(8_000_001)
        if len(raw) > 8_000_000:
            raise ValueError
        rows = json.loads(raw)
        if not isinstance(rows, list):
            raise ValueError
        items = [Feed.model_validate(r) for r in rows
                 if isinstance(r, dict) and r.get("sku") == q.sku and r.get("warehouse") in scope]
        if len(items) > 5000:
            raise ValueError
        return items
    except (OSError, ValueError) as exc:
        raise ValueError("业务数据源不可用或格式异常，已停止测算") from exc


def demand(q, now):
    seen, totals, covered = {}, {}, set()
    scope = {q.source, *(t.warehouse for t in q.targets)}
    for row in q.feed:
        if row.warehouse not in scope or row.sku != q.sku or row.unit != q.unit:
            raise ValueError("来源中的商品、仓库或单位与任务不一致")
        key = (row.system, row.line)
        if key in seen:
            if seen[key] != row:
                raise ValueError("来源单行存在冲突，停止计算")
            continue
        seen[key] = row
        if row.collected.tzinfo is None or not 0 <= (now-row.collected).total_seconds() <= 86400:
            raise ValueError("数据缺时区或采集时间不在最近 24 小时内")
        age = (date.today()-row.day).days
        if not 0 <= age < 30 or (row.kind == "transit" and age):
            raise ValueError("销售与退货须在近 30 天内，在途须为今日快照")
        covered.add((row.warehouse, row.kind))
        item = totals.setdefault(row.warehouse, dict(sales=0, transit=0))
        if row.kind == "transit":
            item["transit"] += row.qty
        else:
            item["sales"] += row.qty if row.kind == "sale" else -row.qty
    if any((wh, "sale") not in covered or (wh, "transit") not in covered
           or totals[wh]["sales"] < 0 for wh in scope):
        raise ValueError("请逐仓提供 30 天销售与今日在途，缺失不可当作零，退货不能超过销售")
    return totals


def snapshot(store, sku, wh, batch):
    lines = store.lines(sku, wh)
    line = next((x for x in lines if x.batch == batch), None)
    return dict(total=sum(x.qty for x in lines), qty=line.qty if line else 0,
                other_batches={x.batch: [x.qty, str(x.exp_date)] for x in lines if x.qty and x.batch != batch},
                expiry=str(line.exp_date) if line and line.exp_date else None)


def validate_snapshot(store, params, exp):
    if exp["day"] != date.today().isoformat() or datetime.now(timezone.utc).timestamp() > exp["until"]:
        raise ValueError("业务日或来源数据已过期，请重新测算")
    for wh, expected in exp["balances"].items():
        if snapshot(store, params["sku"], wh, params["batch"]) != expected:
            raise ValueError("库存或效期已变化，请重新测算并确认")


def allocate(available, limits):
    result = {}
    for wh in sorted(limits, key=lambda w: (-limits[w], w)):
        result[wh] = min(available, limits[wh])
        available -= result[wh]
    return result


def evaluate(candidate, supply, local, limits):
    if set(candidate) != set(limits):
        return "仓库集合不匹配"
    if any(type(v) is not int or v < 0 or v > limits[w] for w, v in candidate.items()):
        return "接收仓超限或数量无效：" + "、".join(
            w for w, v in candidate.items() if type(v) is not int or v < 0 or v > limits[w])
    excess = sum(candidate.values()) - (supply - local)
    if excess > 0:
        return f"调出量超限 {excess}，请复核 " + "、".join(w for w,v in candidate.items() if v)
    if not sum(candidate.values()):
        return "无可减少的到期剩余或接收能力不足"
    if sum(candidate.values()) != min(supply-local, sum(limits.values())):
        return "未充分利用可调量或接收能力"
    return ""


def plan(agent, identity, q):
    scope = [q.source] + [t.warehouse for t in q.targets]
    if len(scope) != len(set(scope)) or not set(scope) <= set(identity.effective_warehouses):
        raise ValueError("仓库重复或超出授权范围")
    info = agent.store.sku_info(q.sku)
    if not info or q.unit != info.unit:
        raise ValueError("请核对商品编码与台账单位")
    if q.source_mode == "connector":
        q = q.model_copy(update={"feed": read_feed(q, scope)})
    now = datetime.now(timezone.utc)
    totals = demand(q, now)
    snaps = {w: snapshot(agent.store, q.sku, w, q.batch) for w in scope}
    origin = snaps[q.source]
    if not origin["expiry"] or not origin["qty"]:
        raise ValueError("调出批次无效或缺少到期日")
    days = (date.fromisoformat(origin["expiry"])-date.today()).days
    if not 0 < days <= q.horizon:
        raise ValueError("批次不在可调拨的临期窗口内")
    # Simulate dated stock in FEFO order. Carry the fractional daily demand
    # until rounding the quantity reserved for this batch.
    batches = sorted((x for x in agent.store.lines(q.sku, q.source)
                      if x.exp_date and x.exp_date > date.today() and x.qty > 0),
                     key=lambda x: (x.exp_date, x.batch))
    forecast = []
    consumed = prior = projected = 0
    for item in batches:
        remaining_days = (item.exp_date - date.today()).days
        need = max(0, totals[q.source]["sales"] * remaining_days - consumed * 30)
        used = min(need // 30, item.qty)
        forecast.append(dict(batch=item.batch, days=remaining_days, qty=item.qty,
                             expected_left=item.qty-used))
        if item.batch == q.batch:
            prior, projected = consumed, need
        consumed += used
    if snapshot(agent.store, q.sku, q.source, q.batch) != origin:
        raise ValueError("库存变化，请重新测算")
    if not any(x["batch"] == q.batch and x["qty"] == origin["qty"] and x["days"] == days
               for x in forecast):
        raise ValueError("库存变化，请重新测算")
    local = min(origin["qty"], max(q.safety, (projected + 29) // 30))
    limits = {}
    for t in q.targets:
        dest, stats = snaps[t.warehouse], totals[t.warehouse]
        if dest["qty"] and origin["expiry"] != dest["expiry"]:
            raise ValueError("接收仓同批号效期冲突")
        sellable = max(0, days-t.days)
        consumption = stats["sales"] * sellable // 30
        capacity = max(0, consumption - dest["total"] - stats["transit"])
        limits[t.warehouse] = min(capacity, t.gap, t.capacity)
    # Recompute limits from immutable evidence, independently of the allocator.
    required = max(0, (totals[q.source]["sales"] * days + 29) // 30 - prior)
    reserve = min(origin["qty"], max(q.safety, required))
    verified = {}
    for t in q.targets:
        daily_total = totals[t.warehouse]["sales"]
        demand_until_expiry = max(0, daily_total * (days - t.days) // 30)
        net = demand_until_expiry - snaps[t.warehouse]["total"] - totals[t.warehouse]["transit"]
        verified[t.warehouse] = max(0, min(net, t.capacity, t.gap))
    errors = []
    for attempt in range(3):
        proposed = allocate(origin["qty"] - local, limits)
        error = evaluate(proposed, origin["qty"], reserve, verified)
        if not error and local != reserve:
            error = "本地保留量需重算"
        if not error:
            break
        errors.append(error)
        local, limits = reserve, dict(verified)
        if not sum(limits.values()) or local == origin["qty"]:
            break
    task = dict(id=uuid4().hex, version=1, owner=actor_scope(identity), inputs=q.model_dump(mode="json"),
                snapshots=snaps, steps=STEPS, stats=totals, created=now.isoformat(),
                day=date.today().isoformat(), until=min(x.collected.timestamp() for x in q.feed)+86400,
                local=local, available=origin["qty"]-local, errors=errors, rows=[],
                before=max(0, origin["qty"]-projected//30), forecast=forecast,
                operator=identity.display_name,
                status="blocked" if error else "draft")
    if error:
        return task
    task["evidence"] = dict(sales_days=30, transport_window=days,
                            protected=reserve, limits=verified, recalculations=len(errors))
    for wh, qty in proposed.items():
        args = dict(sku=q.sku, batch=q.batch, from_wh=q.source, to_wh=wh, qty=qty)
        risk = agent.gate.precheck(ParsedIntent(Intent.TRANSFER, args), identity.role, identity.warehouses)
        if qty and risk.decision.value not in {"allow", "need_approval"}:
            raise ValueError("风险复核未通过，请检查库存和授权")
        task["rows"].append(dict(warehouse=wh, limit=limits[wh], suggested=qty, qty=qty,
                                 status="draft" if qty else "excluded", risk=risk.decision.value,
                                 request_id=uuid4().hex))
    task["after"] = task["before"] - sum(proposed.values())
    return task


def access(task, user):
    if not task or task["owner"] != actor_scope(user) or not set(task["snapshots"]) <= set(user.effective_warehouses):
        raise PermissionError("任务不存在或已失去相关仓库权限")


def row_key(task, row):
    return f"req/{task['owner']}/{row['request_id']}"


def reconcile(store, task):
    """Read only. A crash after commit is resolved from the original receipt."""
    for row in task["rows"]:
        if row["status"] not in ACTIVE:
            continue
        key = row_key(task, row)
        ticket = store.get_ticket(approval_id(key))
        if ticket:
            row["ticket_id"] = ticket["ticket_id"]
            if ticket["status"] != "approved":
                row["status"] = ticket["status"]
                if row["status"] in {"failed", "rejected"}:
                    try:
                        validate_snapshot(store, task["inputs"], expectation(task, row))
                    except ValueError as exc:
                        row.update(status="invalid", message=str(exc))
                continue
            key = "ticket/" + row["ticket_id"]
        try:
            receipt = store.idem_get(key) or {}
        except TimeoutError:
            row.update(status="review", message="原单查询超时，稍后刷新报告")
            continue
        data = (receipt.get("payload") or {}).get("data") or {}
        if receipt.get("order_no"):
            q = task["inputs"]
            matches = (data.get("order_no") == receipt["order_no"]
                       and data.get("sku") == q["sku"] and data.get("from") == q["source"]
                       and data.get("to") == row["warehouse"] and data.get("qty") == row["qty"]
                       and data.get("allocation") == [{"batch": q["batch"], "qty": row["qty"]}]
                       and store.verify_receipt(key, data))
            row.update(status="posted" if matches else "review", order=receipt["order_no"])
            if matches:
                row.update(operator=data.get("operator") or task.get("operator"),
                           receipt_url=f"/planning/tasks/{task['id']}/receipts/{row['request_id']}")
        elif row["status"] == "processing" and datetime.now(timezone.utc).timestamp()-row["started"] > 300:
            row["status"] = "review"
    return task


def report(task):
    rows = task["rows"]
    def count(states):
        return sum(r["qty"] for r in rows if r["status"] in states)
    task["report"] = dict(planned=sum(r["suggested"] for r in rows),
                          confirmed=sum(r.get("confirmed", 0) for r in rows),
                          posted=count({"posted"}), unresolved=count(ACTIVE),
                          awaiting_confirmation=count({"queued", "ready"}), cancelled=count({"cancelled"}),
                          failed=count({"failed", "invalid", "rejected"}))
    for row in rows:
        row["posted"] = row["qty"] if row["status"] == "posted" else 0
        row["unresolved"] = row["qty"] if row["status"] in ACTIVE else 0
    if task["status"] not in {"draft", "blocked", "ready"}:
        statuses = {r["status"] for r in rows} - {"excluded"}
        if statuses <= {"posted", "cancelled"}:
            task["status"] = "completed" if "posted" in statuses else "cancelled"
        elif "posted" in statuses:
            task["status"] = "partial"
        elif statuses & ACTIVE:
            task["status"] = "waiting"
        else:
            task["status"] = "stopped"
    return task


def select(task, cmd, agent, user):
    if cmd.cancel:
        for row in task["rows"]:
            if row["status"] in {"draft", "ready", "queued"}:
                row["status"] = "cancelled"
        task["status"] = "cancelled"
        return
    if task["status"] not in {"draft", "ready"}:
        raise ValueError("已开始的任务不能变更方案")
    if not set(cmd.selected) <= {r["warehouse"] for r in task["rows"]}:
        raise ValueError("未知的调入仓")
    if sum(cmd.selected.values()) <= 0 or sum(cmd.selected.values()) > task["available"]:
        raise ValueError("合计调拨量超出可调范围")
    for row in task["rows"]:
        qty = cmd.selected.get(row["warehouse"], 0)
        if qty < 0 or qty > row["suggested"]:
            raise ValueError("只能在建议上限内选择数量")
        row.update(qty=qty, status="ready" if qty else "excluded")
        if qty:
            q = task["inputs"]
            slots = dict(sku=q["sku"], batch=q["batch"], from_wh=q["source"],
                         to_wh=row["warehouse"], qty=qty)
            validate_snapshot(agent.store, slots, expectation(task, row))
            risk = agent.gate.precheck(ParsedIntent(Intent.TRANSFER, slots), user.role, user.warehouses)
            if risk.decision.value not in {"allow", "need_approval"}:
                raise ValueError("风险复核未通过，请重新测算")
            row["risk"] = risk.decision.value
    task.update(status="ready", after=task["before"]-sum(cmd.selected.values()))


def expectation(task, row):
    q = task["inputs"]
    source = q["source"]
    moved = sum(r["qty"] for r in task["rows"] if r["status"] == "posted")
    expected = dict(task["snapshots"][source])
    expected["total"] -= moved
    expected["qty"] -= moved
    return dict(day=task["day"], until=task["until"],
                balances={source: expected, row["warehouse"]: task["snapshots"][row["warehouse"]]})


def execute_next(agent, identity, task, row):
    q = task["inputs"]
    slots = dict(sku=q["sku"], batch=q["batch"], from_wh=q["source"],
                 to_wh=row["warehouse"], qty=row["qty"])
    exp = expectation(task, row)
    try:
        validate_snapshot(agent.store, slots, exp)
    except ValueError as exc:
        return dict(status="invalid", message=str(exc))
    key = row_key(task, row)
    token = request_key.set(key)
    guard = inventory_expectation.set(exp)
    try:
        session = agent.memory.get("task:" + task["id"] + ":" + row["warehouse"], refresh=True)
        result = agent._run_rule(ParsedIntent(Intent.TRANSFER, slots), session,
                                 "多仓调拨 " + task["id"], identity.display_name,
                                 identity.role, identity.user_id, warehouses=identity.warehouses)
        status = {"ok": "processing", "replayed": "processing", "need_approval": "pending",
                  "review": "review", "processing": "processing"}.get(result["status"], "failed")
        return dict(status=status, message=result["reply"])
    except Exception:
        return dict(status="review", message="执行中断，请核对原回执")
    finally:
        inventory_expectation.reset(guard)
        request_key.reset(token)
