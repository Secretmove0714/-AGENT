"""Read-only scenarios. Never infer demand from transfers or generic outbound orders."""
from math import ceil
from datetime import date
from pydantic import BaseModel, ConfigDict, Field


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    sku: str = Field(min_length=1, max_length=80)
    warehouse: str
    target: str | None = None
    day: date | None = None
    sales: int | None = Field(default=None, ge=0, le=10**9)
    average: float | None = Field(default=None, ge=0, le=10**9)
    lead: int | None = Field(default=None, ge=0, le=3650)
    transit: int | None = Field(default=None, ge=0, le=10**9)
    safety: int | None = Field(default=None, ge=0, le=10**9)
    capacity: int | None = Field(default=None, ge=0, le=10**9)
    gap: int | None = Field(default=None, ge=0, le=10**9)


def calculate(store, scenario):
    q = scenario
    lines = [line for line in store.lines(q.sku, q.warehouse) if line.qty > 0]
    valid = sorted((line for line in lines if line.exp_date and line.days_to_expire() >= 0),
                   key=lambda line: (line.exp_date, line.batch))
    available = sum(line.qty for line in valid)
    out = {"available": available, "excluded": sum(x.qty for x in lines) - available,
           "turnover": None, "slow": None, "replenish": None, "loss": None,
           "transfer": None, "batches": []}
    if q.sales is not None:
        daily = q.sales / 30
        out["slow"] = q.sales == 0 and bool(lines)
        if q.average:
            out["turnover"] = round(q.sales / q.average, 3)
        if q.lead is not None and q.safety is not None and q.transit is not None:
            out["replenish"] = max(0, ceil(daily * q.lead + q.safety - available - q.transit))
        sold = 0
        for line in valid:
            demand = max(0, int(daily * line.days_to_expire()) - sold)
            used = min(line.qty, demand)
            sold += used
            out["batches"].append({"batch": line.batch, "remaining": line.qty - used})
        out["loss"] = available - sold
    if q.target and q.target != q.warehouse and None not in (q.safety, q.capacity, q.gap):
        out["transfer"] = min(max(0, available - q.safety), q.capacity, q.gap)
    if q.day is not None:
        out["report"] = daily_report(store, q.sku, q.warehouse, q.day.isoformat())
    return out


def daily_report(store, sku, warehouse, day):
    closing, orders = store.reporting_snapshot(sku, warehouse, day)
    counts = dict(inbound=0, outbound=0, received=0, sent=0, adjustment=0)
    for stamp, kind, origin, target, qty, diff in orders:
        if kind == "stocktake":
            if diff is None and qty:
                return {"unavailable": "历史盘点缺少盈亏方向，无法还原余额"}
            delta = diff or 0
            field = "adjustment"
        else:
            delta = qty if target == warehouse else -qty
            field = ("received" if target == warehouse else "sent") if kind == "transfer" else kind
        if stamp > day:
            closing -= delta
        elif stamp == day:
            counts[field] += delta if field == "adjustment" else qty
    opening = (closing - counts["inbound"] + counts["outbound"]
               - counts["received"] + counts["sent"] - counts["adjustment"])
    return {**counts, "opening": opening, "closing": closing, "day": day}
