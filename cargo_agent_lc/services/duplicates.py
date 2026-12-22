"""Compare canonical business actions after resolution, before tickets or writes."""
from hashlib import sha256
import json
import time
from datetime import datetime

from ..authorization import unauthorized_warehouses
from ..nlu import QTY_RE
from ..request_identity import approval_id, repeat_authorization, request_key


def _state(store, previous):
    key = previous["key"]
    ticket = store.get_ticket(approval_id(key))
    if ticket:
        status = ticket["status"]
        if status in {"failed", "rejected"}:
            return "closed", ticket["ticket_id"]
        if status != "approved":
            return "open", ticket["ticket_id"]
        key = "ticket/" + ticket["ticket_id"]
    try:
        receipt = store.idem_get(key)
    except TimeoutError:
        return "open", previous["key"].rsplit("/", 1)[-1]
    if receipt and receipt.get("order_no"):
        if "intent" not in (receipt.get("payload") or {}):
            return "open", receipt["order_no"]
        return ("closed" if time.time() - receipt["ts"] > 300 else "posted",
                receipt["order_no"])
    return "open", previous["key"].rsplit("/", 1)[-1]


def run_checked(ctx, proposal, execute, raw=""):
    key = request_key.get()
    slots, intent = proposal.slots, proposal.intent.value
    if not key or unauthorized_warehouses(ctx.warehouses, intent, slots):
        return execute()
    if intent == "stocktake" and slots.get("counted_qty") is None:
        return execute()
    info = ctx.store.sku_info(slots.get("sku"))
    if not info:
        return execute()
    if any(unit != info.unit for _, unit in QTY_RE.findall(raw)):
        return {"status": "blocked", "intent": intent, "slots": slots,
                "reasons": [f"计量单位不符，请使用台账单位“{info.unit}”重新提交"]}
    source = slots.get("from_wh") if intent == "transfer" else slots.get("warehouse")
    qty = slots.get("counted_qty") if intent == "stocktake" else slots.get("qty")
    material = [key.rsplit("/", 1)[0], intent, info.sku, source, slots.get("to_wh"),
                info.unit, qty, slots.get("batch") or ""]
    group = "duplicate/" + sha256(json.dumps(material).encode()).hexdigest()
    token, reason = repeat_authorization.get()
    store = ctx.store
    for _ in range(4):
        old = store.workflow(group)
        if old.get("key") == key:
            return execute()
        state, ref = _state(store, old) if old else ("closed", "")
        challenge = sha256((group + old.get("key", "") + key).encode()).hexdigest()
        if state == "open" or (state == "posted" and (token != challenge or not reason)):
            when = datetime.fromtimestamp(old["time"]).strftime("%m-%d %H:%M")
            route = str(source or "") + (" → " + slots["to_wh"] if intent == "transfer" else "")
            detail = f"{info.name} {qty}{info.unit}，{route}，批次 {slots.get('batch') or '自动'}"
            action = "原业务未结，只可核对进度。" if state == "open" else "若确为新业务，请填写另建原因。"
            return {"status": "duplicate", "intent": intent, "slots": slots,
                    "original": old["key"].rsplit("/", 1)[-1],
                    "comparison": detail, "original_status": state,
                    "repeat_of": challenge if state == "posted" else None,
                    "message": f"未重复提交。原业务 {when}，编号 {ref}。{action}"}

        def claim(current):
            if current != old:
                return False
            current.update(key=key, time=time.time(), reason=reason if state == "posted" else "")
            return True

        if store.update_workflow(group, claim):
            break
    else:
        return {"status": "processing", "slots": slots, "intent": intent}

    if state == "posted":
        ctx.audit.write("repeat_confirmed", critical=True, operator=ctx.operator,
                        operator_id=ctx.operator_id, order=ref, reason=reason, request_key=key)
    result = execute()
    if result.payload.get("status") in {"blocked", "forbidden", "error"}:
        def release(current):
            if current.get("key") == key:
                current.clear()
                current.update(old)
        store.update_workflow(group, release)
    return result
