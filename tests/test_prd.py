"""PRD acceptance tests on isolated inventory."""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from cargo_agent_lc import CargoAgentLC, Store
from cargo_agent_lc.auth import Identity
from cargo_agent_lc.request_identity import request_key
from cargo_agent_lc.services.approval_inbox_service import approval_inbox_payload

MOVE = "从A仓调60箱牛奶到B仓"
LARGE = "从A仓调600箱牛奶到B仓"
SKU = "SKU-1001"


def make_agent(path=None):
    return CargoAgentLC(store=Store(snapshot_path=path), model=None, audit_path=None)


@pytest.mark.parametrize("failure", ["verification", "completion", "owner"])
def test_transaction_rollback(tmp_path, failure):
    path = tmp_path / "stock.json"
    agent = make_agent(path)
    before = agent.store.snapshot()
    fault = {
        "verification": patch.object(agent.gate, "verify_write", return_value={"passed": False}),
        "completion": patch.object(agent.store, "idem_complete", side_effect=RuntimeError),
        "owner": patch.object(agent.store, "idem_complete", return_value=False),
    }
    with fault[failure]:
        result = agent.handle(MOVE)
    assert result["status"] not in ("ok", "replayed")
    for store in [agent.store, Store(snapshot_path=path)]:
        assert store.snapshot() == before
        assert not store.orders and not store.moves


def test_concurrent_request_and_expired_lease(tmp_path):
    agent = make_agent(tmp_path / "stock.json")
    before = agent.store.total(SKU, "WH-B")

    def run(i):
        token = request_key.set("req/test/one")
        try:
            return agent.handle(MOVE, str(i))["status"]
        finally:
            request_key.reset(token)

    with ThreadPoolExecutor(10) as pool:
        responses = list(pool.map(run, range(20)))
    assert responses.count("ok") == 1
    assert agent.store.total(SKU, "WH-A") == 760
    assert agent.store.total(SKU, "WH-B") == before + 60
    agent.store.idem["req/test/one"]["ts"] = 1
    assert run(21) == "replayed"
    assert len(agent.store.orders) == 1


def test_ticket_interrupted():
    a = make_agent()
    ticket = a.handle(LARGE)["ticket_id"]
    with patch.object(a.multi_agent, "execute_approved_ticket", side_effect=RuntimeError):
        r = a.approve(ticket, "主管", "supervisor")
    assert r["status"] == "review"
    assert "审批通过" not in r["reply"]
    assert a.store.get_ticket(ticket)["status"] == "review"


def test_old_pending_visible():
    a = make_agent()
    t = a.handle(LARGE)["ticket_id"]
    a.store.approvals[t]["created_at"] = "2020-01-01T00:00:00"
    for i in range(1001):
        other = a.store.create_ticket(a.store.approvals[t]["payload"])
        a.store.approvals[other]["status"] = "approved"
    user = Identity("supervisor", 0, 9999999999, user_id="sup")
    result = approval_inbox_payload(a, user, q=t)
    assert result["total"] == result["summary"]["pending_for_me"] == 1
    assert result["summary"]["approved"] == 0


def test_browser_request_identity():
    from cargo_agent_lc.app import app
    with TestClient(app, headers={"Origin": "http://testserver"}) as c:
        assert c.post("/auth/login", json={"password": "test-employee-password"}).status_code == 200
        body = {"text": MOVE, "request_id": "abcd1234"}
        assert c.post("/chat", json=body).json()["status"] == "ok"
        assert c.post("/chat", json=body).json()["status"] == "replayed"
        assert c.get("/receipts/abcd1234").json()["status"] == "replayed"
        assert c.post("/chat", json={**body, "text": LARGE}).status_code == 409
        body = {"text": LARGE, "request_id": "approve123"}
        first = c.post("/chat", json=body).json()
        second = c.post("/chat", json=body).json()
        assert first["ticket_id"] == second["ticket_id"]
        assert len(app.state.agent.store.approvals) == 1


def test_draft_cancel():
    a = make_agent()
    assert a.handle("从A仓调牛奶到B仓")["status"] == "clarify"
    assert a.handle("取消")["status"] == "cancelled"
    assert a.memory.get("default").pending is None
    assert not a.store.orders


def test_plan_reconfirmation():
    a = make_agent()
    assert a.handle("预览" + MOVE)["status"] == "draft"
    s = a.memory.get("default")
    old = s.draft["code"]
    assert a.handle("改成40箱")["status"] == "draft"
    assert a.handle("确认执行 " + old)["status"] == "clarify"
    assert not a.store.orders
    assert a.handle("确认执行 " + s.draft["code"])["status"] == "ok"
    assert a.store.total(SKU, "WH-A") == 780


@pytest.mark.parametrize("qty", range(1, 21))
@pytest.mark.parametrize("case", ["transfer", "inbound", "outbound", "forbidden", "approval"])
def test_action_matrix(qty, case):
    a = make_agent()
    scope = ("WH-A",) if case == "forbidden" else ("WH-A", "WH-B")
    text, expected, delta = {
        "transfer": (f"从A仓调{qty}箱牛奶到B仓", "ok", -qty),
        "inbound": (f"入库{qty}箱牛奶到A仓", "ok", qty),
        "outbound": (f"从A仓出库{qty}箱牛奶", "ok", -qty),
        "forbidden": (f"从A仓调{qty}箱牛奶到B仓", "forbidden", 0),
        "approval": (f"从A仓调{qty+600}箱牛奶到B仓", "need_approval", 0),
    }[case]
    r = a.handle(text, warehouses=scope)
    assert r["status"] == expected
    assert r["slots"]["sku"] == SKU
    assert r["slots"]["qty"] == (qty + 600 if case == "approval" else qty)
    assert bool(r["ticket_id"]) == (case == "approval")
    assert a.store.total(SKU, "WH-A") == 820 + delta
    assert len(a.store.orders) == int(bool(delta))


def test_scenario_fefo_and_missing_data():
    from datetime import date, timedelta
    from cargo_agent_lc.models import StockLine
    from cargo_agent_lc.services.planning import calculate, Scenario
    store = Store(seed=False)
    store._lines["a"] = StockLine(SKU, "WH-A", "sample", 100, exp_date=date.today()+timedelta(days=5))
    q = Scenario(sku=SKU, warehouse="WH-A")
    assert calculate(store, q)["replenish"] is None
    q.sales, q.lead, q.transit, q.safety = 360, 5, 10, 30
    q.target, q.capacity, q.gap = "WH-B", 40, 50
    r = calculate(store, q)
    assert r["loss"] == r["transfer"] == 40
    assert r["replenish"] == 0
    assert not store.orders


def test_audit_retry_after_restart(tmp_path):
    from cargo_agent_lc.tools import deliver_audit
    path = tmp_path / "store.json"
    a = make_agent(path)
    write = a.audit.write

    def inject(kind, **fields):
        if kind == "tool_call":
            raise OSError("offline")
        return write(kind, **fields)

    with patch.object(a.audit, "write", side_effect=inject):
        result = a.handle(MOVE)
    assert result["status"] == "review"
    b = make_agent(path)
    (order, events), = b.store.pending_audits()
    deliver_audit(b.store, b.audit, order, events)
    assert not b.store.pending_audits()
    assert b.handle(MOVE)["status"] == "replayed"
    assert b.store.total(SKU, "WH-A") == 760


def test_report_balance_and_transfer_conservation():
    from datetime import date
    from cargo_agent_lc.services.planning import daily_report
    a = make_agent()
    a.handle(MOVE)
    a.store.apply_stocktake(warehouse="WH-A", sku=SKU, counted_qty=750, operator="u", idem_key="i")
    x, y = [daily_report(a.store, SKU, wh, date.today().isoformat()) for wh in ("WH-A", "WH-B")]
    assert x["opening"] == 820 and x["closing"] == 750 and x["adjustment"] == -10
    assert x["sent"] == y["received"] == 60


def test_recovery_after_inventory_commit():
    from cargo_agent_lc.services.approval_service import recover_stale_tickets
    a = make_agent()
    t = a.handle(LARGE)["ticket_id"]
    transition = a.store.transition_ticket

    def lose_response(ticket_id, **kw):
        if kw["from_status"] == "processing":
            return False
        return transition(ticket_id, **kw)

    with patch.object(a.store, "transition_ticket", side_effect=lose_response):
        assert a.approve(t, "主管", "supervisor")["status"] == "conflict"
    a.store.approvals[t]["updated_at"] = "2020-01-01T01:00:00"
    recover_stale_tickets(a.store, a.audit)
    assert a.store.get_ticket(t)["status"] == "approved"
    assert len(a.store.orders) == 1


def test_reconcile_without_commit_requires_supervisor_evidence():
    from cargo_agent_lc.app import app
    with TestClient(app, headers={"Origin": "http://testserver"}) as c:
        a = app.state.agent
        t = a.handle(LARGE)["ticket_id"]
        with patch.object(a.multi_agent, "execute_approved_ticket", side_effect=RuntimeError):
            assert a.approve(t, "主管", "supervisor")["status"] == "review"
        assert c.post("/auth/login", json={"password": "test-supervisor-password"}).status_code == 200
        body = {"ticket_id": t, "expected_version": a.store.get_ticket(t)["version"]}
        assert c.post("/reconcile", json=body).status_code == 409
        body["comment"] = "流水与单据均未生成"
        assert c.post("/reconcile", json=body).json()["status"] == "pending"
        assert c.post("/reconcile", json=body).status_code == 409
        assert a.approve(t, "主管", "supervisor")["status"] == "ok"
        assert len(a.store.orders) == 1


def test_near_expiry_preview_read_only():
    a = make_agent()
    r = a.handle("找出未来30天临期的牛奶，给我调拨方案，确认后再执行", warehouses=("WH-A",))
    assert r["status"] == "ok" and "M2409" in r["reply"]
    assert "WH-B" not in r["reply"] and not a.store.orders
