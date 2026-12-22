from datetime import date, datetime, timezone, timedelta
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
import pytest

from cargo_agent_lc import CargoAgentLC, Store
from cargo_agent_lc.models import StockLine
from cargo_agent_lc.app import app
from cargo_agent_lc.request_identity import request_key
from cargo_agent_lc.services.decisions import evaluate


@pytest.fixture
def client():
    with TestClient(app, headers={"Origin": "http://testserver"}) as c:
        assert c.post("/auth/login", json={"password":"test-supervisor-password"}).status_code == 200
        yield c


def test_semantic_duplicate(client):
    def send(r, text, **kw):
        return client.post("/chat", json={"request_id": r, "text": text, "session_id": r, **kw}).json()
    a = "从A仓调60箱牛奶到B仓"
    b = "从A仓调拨60箱牛奶到B仓"
    assert send("first000", a)["status"] == "ok"
    blocked = send("second00", b)
    assert blocked["status"] == "duplicate"
    assert app.state.agent.store.total("SKU-1001","WH-A") == 760
    challenge = blocked["results"][0]["repeat_of"]
    assert send("other000", b, repeat_of=challenge, repeat_reason="new")["status"] == "duplicate"
    assert send("second00", b, repeat_of=challenge, repeat_reason="第二张客户单")["status"] == "ok"
    assert send("second00", b)["status"] == "replayed"
    assert app.state.agent.store.total("SKU-1001","WH-A") == 700


def test_parallel_equivalent_requests():
    a = CargoAgentLC(store=Store(), model=None, audit_path=None)
    def run(i):
        token = request_key.set("req/actor/" + str(i))
        try:
            return a.handle("从A仓调60箱牛奶到B仓", str(i))["status"]
        finally:
            request_key.reset(token)
    with ThreadPoolExecutor(8) as pool:
        result = list(pool.map(run, range(20)))
    assert result.count("ok") == 1
    assert len(a.store.orders) == 1


def inputs():
    feed = []
    for wh, qty in [("WH-A",360), ("WH-B",150), ("WH-C",90)]:
        for kind in ["sale","transit"]:
            feed.append(dict(system="WMS", line=wh+kind, kind=kind, warehouse=wh, sku="SKU-1001",
                             day=str(date.today()), collected=datetime.now(timezone.utc).isoformat(),
                             unit="箱", qty=qty if kind=="sale" else 0))
    return dict(batch="LOT12", sku="SKU-1001", unit="箱", source="WH-A", safety=20,
                feed=feed, reason="测试数据", targets=[
                    dict(warehouse="WH-B", gap=30, capacity=25, days=0),
                    dict(warehouse="WH-C", gap=20, capacity=15, days=0)])


def seed():
    store = app.state.agent.store
    store._lines = {store._key("SKU-1001","WH-A","LOT12"):
                    StockLine("SKU-1001","WH-A","LOT12",100,exp_date=date.today()+timedelta(days=5))}
    return store


URL = "/planning/tasks"


def prepare(c):
    s = seed()
    r = c.post(URL, json=inputs()).json()
    assert r["status"] == "draft" and r["before"] == 40 and r["after"] == 0
    assert [i["suggested"] for i in r["rows"]] == [25,15]
    path = URL+"/"+r["id"]
    data = dict(version=1, selected={"WH-B":25, "WH-C":15})
    assert c.post(path+"/select",json=data).json()["version"] == 2
    assert c.post(path+"/select",json=data).status_code == 409
    assert not s.orders
    return path, s


def test_plan_partial_complete(client):
    path, store = prepare(client)
    r = client.post(path+"/confirm",json={"version":2}).json()
    assert r["report"]["posted"] == 25 and r["status"] == "partial", r
    assert client.post(path+"/confirm",json={"version":2}).status_code == 409
    r = client.post(path+"/confirm",json={"version":r["version"]}).json()
    assert r["report"]["posted"] == 40
    assert client.get(path).json()["status"] == "completed"
    assert client.get(r["rows"][0]["receipt_url"]).json()["qty"] == 25
    assert store.total("SKU-1001","WH-A") == 60 and len(store.orders) == 2


def test_changed_stock_and_cancel(client):
    path, store = prepare(client)
    store._lines[next(iter(store._lines))].qty -= 1
    r = client.post(path+"/confirm",json={"version":2}).json()
    assert r["rows"][0]["status"] == "invalid" and not store.orders
    path, store = prepare(client)
    r = client.post(path+"/select",json={"version":2, "selected":{}, "cancel":True}).json()
    assert r["status"] == "cancelled" and not store.orders


def test_source_and_limits(client):
    seed()
    q = inputs()
    q["feed"].append(dict(q["feed"][0]))
    assert client.post(URL,json=q).json()["available"] == 40
    q["feed"][-1]["qty"] = 1
    assert client.post(URL,json=q).status_code == 422
    q = inputs()
    q["targets"][1]["days"] = 5
    assert client.post(URL,json=q).json()["after"] == 15
    q["feed"].pop()
    assert client.post(URL,json=q).status_code == 422
    assert "超限" in evaluate({"B":25,"C":20},100,60,{"B":30,"C":20})
    with patch("cargo_agent_lc.services.decisions.allocate", return_value={"WH-B":30,"WH-C":15}) as m:
        assert client.post(URL,json=inputs()).json()["status"] == "blocked"
        assert m.call_count == 3


def test_access_revoked(client):
    from cargo_agent_lc.auth import Identity
    from cargo_agent_lc.dependencies import require_supervisor
    path, store = prepare(client)
    app.dependency_overrides[require_supervisor] = lambda: Identity(
        "supervisor", 0, 9999999999, warehouses=("WH-A",))
    try:
        assert client.get(path).status_code == 403
        assert client.post(path+"/select", json={"version":2,"selected":{},"cancel":True}).status_code == 403
        assert client.post(path+"/confirm", json={"version":2}).status_code == 403
        assert not store.orders
    finally:
        app.dependency_overrides.pop(require_supervisor)


def test_disconnect_after_commit(client):
    path, store = prepare(client)
    run = app.state.agent._run_rule
    def disconnect(*args, **kwargs):
        run(*args, **kwargs)
        raise ConnectionError()
    with patch.object(app.state.agent, "_run_rule", side_effect=disconnect):
        data = client.post(path+"/confirm", json={"version":2}).json()
    assert data["report"]["posted"] == 25
    assert client.get(path).json()["report"]["posted"] == 25
    assert client.post(path+"/confirm",json={"version":data["version"]}).json()["report"]["posted"] == 40
    assert len(store.orders) == 2


def test_archive_missing(client):
    import time
    store = app.state.agent.store
    body = {"text":"从A仓调60箱牛奶到B仓","request_id":"archive01"}
    assert client.post("/chat", json=body).json()["status"] == "ok"
    store.archive_receipts(time.time()+1)
    assert store._archive
    store._archive.clear()
    assert client.post("/chat", json=body).json()["status"] == "review"
    assert len(store.orders) == 1
    body["request_id"] = "archive02"
    blocked = client.post("/chat", json=body).json()
    assert blocked["status"] == "duplicate" and blocked["results"][0]["repeat_of"] is None


def test_wrong_unit(client):
    body = {"text":"从A仓调60瓶牛奶到B仓","request_id":"units0001"}
    assert client.post("/chat", json=body).json()["status"] == "rejected"
    assert not app.state.agent.store.orders


def test_read_only_feed(client, tmp_path, monkeypatch):
    import json
    seed()
    q = inputs()
    file = tmp_path/"feed.json"
    monkeypatch.setenv("PLAN_FEED_PATH",str(file))
    q["source_mode"] = "connector"
    rows = q.pop("feed")
    assert client.post(URL,json=q).status_code == 422
    rows.append(dict(rows[0], kind="return", qty=30, line="A-return"))
    file.write_text(json.dumps(rows),encoding="utf8")
    data = client.post(URL,json=q).json()
    assert data["available"] == 45 and data["stats"]["WH-A"]["sales"] == 330
    assert json.loads(file.read_text(encoding="utf8")) == rows


def test_open_ticket_cannot_be_repeated():
    a = CargoAgentLC(store=Store(), model=None, audit_path=None)
    for i, expected in enumerate(["need_approval", "duplicate"]):
        token = request_key.set(f"req/employee/{i}")
        try:
            result = a.handle("从A仓调600箱牛奶到B仓", str(i), role="employee")
            assert result["status"] == expected, result
            if i:
                assert result["results"][0]["repeat_of"] is None
        finally:
            request_key.reset(token)
    assert not a.store.orders


def test_fefo_and_edited_quantity(client):
    store = seed()
    store._lines[store._key("SKU-1001","WH-A","EARLY")] = StockLine(
        "SKU-1001","WH-A","EARLY",50,exp_date=date.today()+timedelta(days=2))
    task = client.post(URL,json=inputs()).json()
    assert task["forecast"][0]["expected_left"] == 26
    assert task["local"] == 36 and task["before"] == 64
    path = URL+"/"+task["id"]
    selected = client.post(path+"/select",json={"version":1,"selected":{"WH-C":10}}).json()
    assert selected["after"] == 54
    assert client.post(path+"/confirm",json={"version":2}).json()["report"]["posted"] == 10
    assert store.total("SKU-1001","WH-A") == 140


def test_unknown_second_row_and_timeout(client):
    path, store = prepare(client)
    first = client.post(path+"/confirm",json={"version":2}).json()
    with patch.object(app.state.agent,"_run_rule",side_effect=ConnectionError()):
        result = client.post(path+"/confirm",json={"version":first["version"]}).json()
    assert result["status"] == "partial" and result["report"]["posted"] == 25
    assert result["report"]["unresolved"] == 15
    assert client.post(path+"/confirm",json={"version":result["version"]}).status_code == 409
    with patch.object(store,"idem_get",side_effect=TimeoutError()):
        assert client.get(path).json()["report"]["unresolved"] == 15
    assert len(store.orders) == 1


def test_pending_version_and_changed_stock(client,monkeypatch):
    from cargo_agent_lc import config
    monkeypatch.setitem(config.ROLE_LIMITS["supervisor"], "qty", 20)
    path, store = prepare(client)
    revised = client.post(path+"/select", json={"version":2,"selected":{"WH-B":15}}).json()
    assert revised["rows"][0]["risk"] == "allow"
    assert client.post(path+"/confirm",json={"version":2}).status_code == 409
    data = client.post(path+"/select", json={"version":3,"selected":{"WH-B":25}}).json()
    assert data["rows"][0]["risk"] == "need_approval"
    pending = client.post(path+"/confirm",json={"version":4}).json()
    row = pending["rows"][0]
    assert row["status"] == "pending" and not store.orders
    store._lines[next(iter(store._lines))].qty -= 1
    app.state.agent.approve(row["ticket_id"], "另一位主管", "supervisor")
    assert client.get(path).json()["rows"][0]["status"] == "invalid"
    assert not store.orders
