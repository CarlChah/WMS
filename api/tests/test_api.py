"""The API end to end, on a private copy of the sample warehouse."""
import io
from datetime import datetime, timedelta

import pytest


def step(c, minutes):
    r = c.post("/api/sim/step", json={"minutes": minutes})
    assert r.status_code == 200, r.text
    return r.json()


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def pick_products(c, n=3, kind="each"):
    return [s for s in ok(c.get("/api/skus?limit=400")) if s["kind"] == kind and s["on_hand"] > 200][:n]


def test_sign_in_is_needed(anon):
    assert anon.get("/api/meta").status_code == 401
    assert anon.get("/api/health").json() == {"ok": True}


def test_companies_are_apart(anon):
    a = anon.post("/api/auth/signup", json={"email": "a@example.com", "password": "long enough 1", "name": "A", "company": "A Co"}).json()
    b = anon.post("/api/auth/signup", json={"email": "b@example.com", "password": "long enough 2", "name": "B", "company": "B Co"}).json()
    ha, hb = ({"Authorization": "Bearer " + x["token"]} for x in (a, b))
    oid = anon.get("/api/orders", headers=ha).json()["orders"]
    anon.post("/api/sim/step", json={"minutes": 5}, headers=ha)
    mine = anon.get("/api/orders", headers=ha).json()["orders"]
    assert mine and anon.get(f"/api/orders/{mine[0]['id']}", headers=hb).status_code == 404
    assert anon.get("/api/live", headers=hb).json()["sim"]["now"] != anon.get("/api/live", headers=ha).json()["sim"]["now"] or not oid


def test_every_screen_answers(client):
    step(client, 90)
    for p in ("/api/meta", "/api/map", "/api/live", "/api/tower", "/api/settings", "/api/events", "/api/plans", "/api/schedule", "/api/orders", "/api/orders?status=all&q=WEB", "/api/tasks", "/api/tasks?status=done", "/api/picking", "/api/release", "/api/inbound",
              "/api/shipping", "/api/stock", "/api/stock?flag=reorder", "/api/skus?q=water", "/api/locations?empty=true", "/api/counts", "/api/reorder", "/api/slotting", "/api/labor", "/api/labor?day=2", "/api/labor/performance", "/api/reports", "/api/keys", "/api/tms", "/api/data", "/api/data/format",
              "/api/team", "/api/glossary"):
        ok(client.get(p))
    d = ok(client.get("/api/shipping"))["departures"]
    ok(client.get(f"/api/departures/{d[0]['id']}"))
    t = ok(client.get("/api/tasks"))["tasks"]
    ok(client.get(f"/api/tasks/{t[0]['id']}"))
    i = ok(client.get("/api/inbound"))["trucks"]
    ok(client.get(f"/api/inbound/{i[0]['id']}"))
    ok(client.get(f"/api/skus/{pick_products(client)[0]['id']}"))
    for x in ("orders", "tasks", "stock", "history"):
        assert client.get(f"/api/data/export/{x}.csv").status_code == 200


def test_a_new_order_is_planned_with_the_others(client):
    step(client, 20)
    sk = pick_products(client)
    cust = next(c for c in ok(client.get("/api/meta"))["customers"] if c["channel"] == "online")
    body = {"customer_id": cust["id"], "lines": [{"sku_id": s["id"], "qty": 2} for s in sk]}
    n = ok(client.get("/api/orders"))["total"]
    pv = ok(client.post("/api/orders/preview", json=body))
    assert pv["eta"] and pv["on_time"] and pv["tasks"]
    assert ok(client.get("/api/orders"))["total"] == n  # looking changes nothing
    got = ok(client.post("/api/orders", json=body))
    assert ok(client.get("/api/orders"))["total"] == n + 1
    assert got["extra_ft"] <= got["alone_ft"]  # joining others never walks further than a trip of its own
    o = ok(client.get(f"/api/orders/{got['id']}"))
    assert o["tasks"] and o["eta"]
    step(client, 400)  # past 12:30, when its truck leaves
    done = ok(client.get(f"/api/orders/{got['id']}"))
    assert done["status"] == "shipped" and done["eta"] <= done["due"]


def test_orders_from_a_file(client):
    step(client, 20)
    a, b = [s["code"] for s in pick_products(client, 2)]
    text = f"Order No;Customer;Item;Qty;Ship by\nX-1;WEB;{a};2;\nX-1;WEB;{b};1;\nX-2;S001;{a};6;2027-01-12\n"
    n = ok(client.get("/api/orders"))["total"]
    look = ok(client.post("/api/data/orders", content=text))
    assert look["ok"] and look["summary"]["orders"] == 2 and look["summary"]["lines"] == 3 and all(r["eta"] for r in look["summary"]["rows"])
    assert ok(client.get("/api/orders"))["total"] == n  # looking changes nothing
    assert ok(client.post("/api/data/orders?save=true", content=text))["saved"]
    assert ok(client.get("/api/orders"))["total"] == n + 2
    again = ok(client.post("/api/data/orders?save=true", content=text))
    assert again["ok"] and again["summary"]["orders"] == 0 and "already here" in again["notes"][0]
    wrong = ok(client.post("/api/data/orders?save=true", content=f"Order,Customer,SKU,Qty\nY-1,WEB,NOPE,2\nY-2,WEB,{a},x\n"))
    assert not wrong["ok"] and {e["row"] for e in wrong["errors"]} == {2, 3}
    assert not ok(client.post("/api/data/orders", content=b"\x89PNG\x00\x01"))["ok"]


def test_order_actions(client):
    step(client, 5)
    os = [o for o in ok(client.get("/api/orders?limit=300"))["orders"] if o["status"] == "open"]
    a, b = os[-1], os[-2]
    ok(client.post(f"/api/orders/{a['id']}/hold"))
    assert ok(client.get(f"/api/orders/{a['id']}"))["status"] == "hold"
    ok(client.post(f"/api/orders/{a['id']}/resume"))
    ok(client.post(f"/api/orders/{a['id']}/rush"))
    assert ok(client.get(f"/api/orders/{a['id']}"))["priority"] == 3
    ok(client.post(f"/api/orders/{b['id']}/cancel"))
    assert ok(client.get(f"/api/orders/{b['id']}"))["status"] == "cancelled"
    assert client.post(f"/api/orders/{b['id']}/cancel").status_code == 404
    assert client.post("/api/orders/preview", json={"customer_id": 1, "lines": []}).status_code == 400
    step(client, 240)


def test_tasks_people_and_trucks(client):
    step(client, 30)
    ts = ok(client.get("/api/tasks?limit=500"))["tasks"]
    t = next(t for t in ts if t["status"] in ("planned", "released") and t["kind"] in ("case", "each"))
    able = ok(client.get(f"/api/tasks/{t['id']}"))["able"]
    ok(client.post(f"/api/tasks/{t['id']}/assign", json={"worker_id": able[0]["id"]}))
    assert ok(client.get(f"/api/tasks/{t['id']}"))["fixed"]
    ps = ok(client.get("/api/labor"))["people"]
    ok(client.post(f"/api/workers/{ps[5]['id']}/out"))
    ok(client.post(f"/api/workers/{ps[6]['id']}/overtime", json={"minutes": 60}))
    ok(client.post(f"/api/workers/{ps[5]['id']}/back"))
    n = ok(client.post("/api/workers", json={"name": "Temp One", "skills": ["each", "pack"], "shift_start": 360, "shift_end": 900, "temp": True}))
    ok(client.patch(f"/api/workers/{n['id']}", json={"skills": ["pack"]}))
    ok(client.post(f"/api/workers/{n['id']}/leave"))
    r = ok(client.post("/api/labor/whatif", json={"day": 1, "out": [ps[5]["id"], ps[6]["id"]], "volume": 140, "extra": [{"skills": ["case"], "start": 8, "end": 12}]}))
    assert r["after"]["work_h"] > r["before"]["work_h"]
    d = ok(client.get("/api/shipping"))["departures"][0]
    ok(client.post(f"/api/departures/{d['id']}/hold", json={"minutes": 20}))
    assert ok(client.get(f"/api/departures/{d['id']}"))["leaves"] > d["leaves"]
    step(client, 120)


def test_stock_counts_and_slotting(client):
    step(client, 10)
    sl = ok(client.get("/api/slotting"))
    assert sl["moves"] and all(k["hours_after"] <= k["hours_before"] for k in sl["kinds"].values())
    m = [{"sku_id": x["sku_id"], "to_id": x["to_id"]} for x in sl["moves"][:3]]
    assert ok(client.post("/api/slotting", json={"moves": m}))["started"] >= 1
    s = ok(client.get(f"/api/skus/{pick_products(client)[1]['id']}"))
    row = next(r for r in s["stock"] if r["loc_kind"] == "reserve") if any(r["loc_kind"] == "reserve" for r in s["stock"]) else s["stock"][0]
    assert client.post(f"/api/stock/{row['id']}/adjust", json={"qty": 5}).status_code == 400  # a reason is needed
    r = client.post(f"/api/stock/{row['id']}/hold", json={"reason": "Damaged wrap"})
    assert r.status_code in (200, 409)
    c = ok(client.get("/api/counts"))["suggested"][:2]
    assert ok(client.post("/api/counts", json={"loc_ids": [x["loc_id"] for x in c]}))["added"] == 2
    ro = ok(client.get("/api/reorder"))
    for x in ro:  # what is suggested fits in reserve, unless the least that is needed does not
        assert all(1 <= i["pallets"] <= i["best"] for i in x["items"])
    if sum(x["best"] for x in ro) > sum(x["pallets"] for x in ro) > 0:
        least = sum(-(-(i["reorder_at"] - i["on_hand"] - i["coming"]) * i["pallets"] // i["qty"]) for x in ro for i in x["items"])
        assert sum(x["pallets"] for x in ro) <= max(ro[0]["room"], least)
    if ro:
        ok(client.post("/api/reorder", json={"supplier": ro[0]["supplier"], "items": [{"sku_id": i["id"], "pallets": i["pallets"]} for i in ro[0]["items"]]}))
    sk = pick_products(client, 1, "case")[0]
    ok(client.post("/api/inbound", json={"supplier": "Test", "lines": [{"sku_id": sk["id"], "pallets": 2}]}))
    step(client, 600)
    moved = ok(client.get(f"/api/skus/{m[0]['sku_id']}"))
    assert moved["loc"] == sl["moves"][0]["to"]


def test_reasons_for_a_plan_read_well():
    from types import SimpleNamespace

    from app.world import World

    w = SimpleNamespace(st=SimpleNamespace(dirty=""))
    for why in ("1 new order", "Count corrected A01-21-1", "3 new orders", "12 new orders"):
        World.dirty(w, why)
    assert w.st.dirty == "16 new orders, Count corrected A01-21-1"


def test_settings(client):
    r = ok(client.patch("/api/settings", json={"each_orders": 6, "route": "sshape", "standards": {"walk_fps": 3.5}}))
    assert next(x for x in r["rules"] if x["key"] == "each_orders")["value"] == 6
    assert next(x for x in r["standards"] if x["key"] == "walk_fps")["value"] == 3.5
    assert client.patch("/api/settings", json={"each_orders": 900}).status_code == 400
    assert client.patch("/api/settings", json={"nope": 1}).status_code == 400
    ok(client.patch("/api/settings", json={"release": "wave", "pick_each": "zone", "pick_case": "auto"}))
    step(client, 180)


def test_the_floor_screen(client):
    step(client, 5)
    x = ok(client.get("/api/labor"))["people"][-3]
    p = ok(client.post("/api/team/preview", json={"worker_id": x["id"]}))
    h = {"Authorization": "Bearer " + p["token"]}
    assert client.get("/api/orders", headers=h).status_code == 403
    me = ok(client.post("/api/floor/signin", json={}, headers=h))
    for _ in range(4):
        step(client, 30)
        me = ok(client.get("/api/floor/me", headers=h))
        if me["task"]:
            break
    assert me["worker"]["manual"]
    if me["task"]:
        t = me["task"]
        if t["kind"] in ("case", "each"):
            ok(client.post("/api/floor/stop", json={"index": 0, "qty": max(0, t["data"]["stops"][0]["qty"] - 1)}, headers=h))
        me2 = ok(client.post("/api/floor/done", json={}, headers=h))
        assert not me2["task"] or me2["task"]["id"] != t["id"]
    ok(client.post("/api/floor/signout", json={}, headers=h))


def test_a_closed_phone_hands_its_work_back(client):
    import time

    from app import runtime, tenant

    step(client, 60)
    x = next(x for x in ok(client.get("/api/labor?day=0"))["people"] if x["task"])
    q = f"?worker_id={x['id']}"
    t = ok(client.post(f"/api/floor/signin{q}", json={}))["task"]
    ok(client.get(f"/api/floor/me{q}"))
    ok(client.post("/api/sim/control", json={"running": True, "speed": 1}))
    cid = tenant.current()
    runtime.tick(cid, 0.5)
    assert ok(client.get(f"/api/floor/me{q}"))["worker"]["manual"]
    runtime.hub.phones[cid][x["id"]] = time.monotonic() - 999
    runtime.tick(cid, 0.5)
    ok(client.post("/api/sim/control", json={"running": False}))
    me = ok(client.get(f"/api/floor/me{q}"))
    assert not me["worker"]["manual"] and me["task"]["id"] == t["id"] and me["task"]["end"]  # carried on, with an end again


def test_a_delivery_that_is_not_as_announced(client):
    step(client, 5)
    k = pick_products(client, 1, "case")[0]
    i = ok(client.post("/api/inbound", json={"supplier": "X", "lines": [{"sku": k["code"], "pallets": 3}]}))
    ok(client.post(f"/api/inbound/{i['id']}/arrive", json={}))
    for _ in range(40):
        t = next((t for t in ok(client.get("/api/tasks?kind=receive&status=active"))["tasks"] if i["number"] in t["why"]), None)
        if t:
            break
        step(client, 3)
    q = f"?worker_id={t['worker_id']}"
    full = ok(client.post(f"/api/floor/signin{q}", json={}))["task"]["data"]["pallets"][0]["qty"]
    before = ok(client.get(f"/api/skus/{k['id']}"))
    ok(client.post(f"/api/floor/done{q}", json={"pallets": [{"qty": full - 4}, {"qty": 0}, {"qty": full, "status": "damaged"}]}))
    after = ok(client.get(f"/api/skus/{k['id']}"))
    assert len(after["stock"]) == len(before["stock"]) + 2 and any(s["status"] == "damaged" for s in after["stock"])
    a = next(a for a in ok(client.get("/api/tower"))["alerts"] if a["kind"] == "receipt")
    assert "not as announced" in a["message"]


def test_connections(client):
    k = ok(client.post("/api/keys", json={"label": "Shop"}))["key"]
    h = {"Authorization": "Bearer " + k}
    assert client.get("/api/link/status", headers={"Authorization": "Bearer nope"}).status_code == 401
    s = pick_products(client, 1)[0]
    r = ok(client.post("/api/link/orders", json={"ref": "SHOP-1", "customer": "WEB", "lines": [{"sku": s["code"], "qty": 2}]}, headers=h))
    assert r["ready_at"]
    assert ok(client.post("/api/link/orders", json={"ref": "SHOP-1", "customer": "WEB", "lines": [{"sku": s["code"], "qty": 2}]}, headers=h))["repeated"]
    assert ok(client.get("/api/link/orders/SHOP-1", headers=h))["lines"][0]["ordered"] == 2
    assert ok(client.get("/api/link/stock", headers=h))
    d = ok(client.get("/api/link/departures", headers=h))[0]
    later = (datetime.fromisoformat(d["leaves"]) + timedelta(minutes=30)).isoformat()
    ok(client.post(f"/api/link/departures/{d['id']}/time", json={"leaves": later}, headers=h))
    ok(client.post("/api/link/inbound", json={"supplier": "X", "lines": [{"sku": s["code"], "qty": 40}]}, headers=h))
    assert client.get("/api/orders", headers=h).status_code == 401  # a key opens nothing else
    assert client.post("/api/tms/connect", json={"link": "http://127.0.0.1/portal?key=x"}).status_code == 400


def test_trucks_from_the_tms(client, monkeypatch):
    """A stand-in for the TMS that answers like the customer portal of the real one."""
    from app import link_api

    asked = []

    def tms(t, path, body=None):
        asked.append((path, body))
        if path == "/api/portal/me":
            return {"customer": {"name": "Bayline"}, "carrier": "GehirnTruckOp", "now": "2027-01-11T06:00:00"}
        if path == "/api/portal/quotes":
            return {"id": 7, "options": [{"key": "LTL-standard", "mode": "LTL", "service": "standard", "total": 205.0, "delivery_open": None, "delivery_close": None}]}
        if path.endswith("/book"):
            return {"shipment": {"id": 5, "number": "L1", "price": 205.0, "delivery_close": None}}
        return {"shipments": [{k: None for k in ("phase", "phase_label", "pickup_open", "delivery_open", "delivery_close", "delivered_at", "miles", "mode")} | {"id": 5, "number": "L1", "price": 205.0}] if "active" in path else []}

    monkeypatch.setattr(link_api, "_call", tms)
    assert client.post("/api/tms/quote", json={"order_ids": [1]}).status_code >= 400  # not connected yet
    assert ok(client.post("/api/tms/connect", json={"link": "https://tms.example.com/portal?key=abc", "zip": "02118"}))["connected"]
    a, b = ok(client.get("/api/tms/stops"))[0]["stops"][:2]
    ids = [o["id"] for o in a["orders"]]
    q = ok(client.post("/api/tms/quote", json={"order_ids": ids}))
    sent = asked[-1][1]
    assert sent["dest_new"]["zip"] == a["zip"] and len(a["zip"]) == 5 and sent["weight"] > 40 and sent["pallets"] >= 1
    assert client.post("/api/tms/quote", json={"order_ids": ids + [b["orders"][0]["id"]]}).status_code == 400  # two customers
    assert ok(client.post("/api/tms/book", json={"order_ids": ids, "quote_id": q["quote_id"], "option": "LTL-standard"}))["tms_ref"] == "L1"
    assert client.post("/api/tms/book", json={"order_ids": ids, "quote_id": 7, "option": "LTL-standard"}).status_code == 400  # not twice
    assert a["customer_id"] not in [s["customer_id"] for s in ok(client.get("/api/tms/stops"))[0]["stops"]]
    assert [o["id"] for o in ok(client.get("/api/tms/shipments"))[0]["orders"]] == ids


@pytest.mark.parametrize("path", ["template", "sample"])
def test_own_data(client, path):
    f = client.get(f"/api/data/{path}.xlsx").content
    r = ok(client.post("/api/data/check?filename=x.xlsx", content=f))
    assert r["ok"], r["errors"][:5]
    r = ok(client.post("/api/data/upload?filename=x.xlsx", content=f))
    assert r["loaded"] and r["state"]["source"] == "upload"
    step(client, 300 if path == "template" else 60)
    sh = ok(client.get("/api/orders?status=all"))
    assert sh["total"]
    if path == "template":
        assert sh["counts"].get("shipped", 0) + sh["counts"].get("loaded", 0) + sh["counts"].get("packed", 0) >= 3, sh["counts"]
    ok(client.get("/api/slotting"))
    ok(client.get("/api/labor?day=1"))
    ok(client.post("/api/sim/reset", json={}))
    ok(client.post("/api/data/activate", json={"source": "sample"}))


def test_small_workbook_and_plain_problems(client):
    from openpyxl import Workbook

    def book(products, orders):
        wb = Workbook()
        a, b = wb.active, wb.create_sheet("Orders")
        a.title = "Products"
        for r in products:
            a.append(r)
        for r in orders:
            b.append(r)
        f = io.BytesIO()
        wb.save(f)
        return f.getvalue()

    head, oh = ["SKU", "Description", "Unit", "Units per pallet"], ["Order", "Customer", "SKU", "Qty"]
    good = book([head, ["X1", "Widget", "piece", 400], ["X2", "Crate", "case", 40]], [oh, ["1", "Ann", "X1", 3], ["1", "Ann", "X2", 2], ["2", "Bob", "X2", 44]])
    r = ok(client.post("/api/data/upload?filename=my_shop.xlsx", content=good))
    assert r["loaded"], r["errors"]
    assert len(r["notes"]) >= 3
    step(client, 420)
    assert ok(client.get("/api/orders?status=all"))["counts"].get("shipped") == 2
    r = ok(client.post("/api/data/check", content=book([head, ["X1", "Widget", "banana", "many"], ["X1", "Again", "case", 5]], [oh, ["1", "Ann", "X9", 0]])))
    assert not r["ok"] and {e["row"] for e in r["errors"]} >= {2}
    assert not ok(client.post("/api/data/check", content=b"not excel"))["ok"]


def test_running_for_real(client, monkeypatch):
    from app import services as S

    clock = [datetime(2027, 1, 13, 9, 0)]
    monkeypatch.setattr(S, "wall", lambda tz: clock[0])
    assert client.post("/api/data/live", json={"on": True, "tz": "America/New_York"}).status_code == 403  # a guest has no account to keep records in
    ok(client.post("/api/auth/signup", json={"email": "live@example.com", "password": "long enough 1", "name": "A", "company": "A Co"}))
    assert client.post("/api/data/live", json={"on": True, "tz": "America/New_York"}).status_code == 409  # not the sample
    f = client.get("/api/data/template.xlsx").content
    ok(client.post("/api/data/upload?filename=x.xlsx", content=f))
    ok(client.post("/api/data/live", json={"on": True, "tz": "America/New_York"}))
    for path, body in (("sim/step", {"minutes": 60}), ("sim/reset", {}), ("sim/control", {"speed": 60}), ("data/activate", {"source": "sample"})):
        assert client.post("/api/" + path, json=body).status_code == 409, path

    def tick(minutes=0):
        from app import db as dbm
        from app import floor, tenant

        clock[0] += timedelta(minutes=minutes)
        with tenant.writing(), dbm.session_scope() as db:
            floor.catch_up(db)

    tick(2)
    tasks = ok(client.get("/api/tasks"))["tasks"]
    assert tasks and not [t for t in tasks if t["status"] == "active"]  # nobody works until they say they are here
    assert all(d["leaves"] > "2027-01-13T09" for d in ok(client.get("/api/shipping"))["departures"])
    # one person on a phone
    done = 0
    for x in ok(client.get("/api/meta"))["workers"]:
        me = ok(client.post(f"/api/floor/signin?worker_id={x['id']}", json={}))
        if me["task"]:
            tick(5)
            assert ok(client.get(f"/api/floor/me?worker_id={x['id']}"))["task"]["id"] == me["task"]["id"]  # it waits for the person
            ok(client.post(f"/api/floor/done?worker_id={x['id']}", json={}))
            done += 1
        ok(client.post(f"/api/floor/signout?worker_id={x['id']}", json={}))
    assert done
    assert not ok(client.get("/api/tasks?status=active"))["tasks"]
    # somebody takes a task and is not heard from again: the system asks, and the office puts it back
    for x in ok(client.get("/api/meta"))["workers"]:
        me = ok(client.post(f"/api/floor/signin?worker_id={x['id']}", json={}))
        if me["task"]:
            break
        ok(client.post(f"/api/floor/signout?worker_id={x['id']}", json={}))
    if me["task"]:
        tick(100)
        a = next(a for a in ok(client.get("/api/tower"))["alerts"] if a["kind"] == "silent")
        ok(client.post(f"/api/alerts/{a['id']}", json={"option": "back"}))
        assert not ok(client.get("/api/tasks?status=active"))["tasks"]
    # the rest from paper, confirmed by the office
    for _ in range(60):
        todo = [t for t in ok(client.get("/api/tasks"))["tasks"] if t["kind"] != "count"]
        if not todo:
            break
        if not any(client.post(f"/api/tasks/{t['id']}/done", json={}).status_code == 200 for t in todo):
            break
        tick(1)
    counts = ok(client.get("/api/orders?status=all"))["counts"]
    assert counts.get("loaded", 0) + counts.get("packed", 0) >= 3, counts
    assert not counts.get("shipped")
    # hours later nothing has left by itself, but the system asks
    tick(9 * 60)
    assert not ok(client.get("/api/orders?status=all"))["counts"].get("shipped")
    asks = [a for a in ok(client.get("/api/tower"))["alerts"] if a["kind"] == "left"]
    assert asks
    for a in asks:
        ok(client.post(f"/api/alerts/{a['id']}", json={"option": "left"}))
    assert ok(client.get("/api/orders?status=all"))["counts"]["shipped"] >= 3
    ok(client.post("/api/data/live", json={"on": False}))
    step(client, 60)


def test_try_a_day(client):
    import time

    f = client.get("/api/data/template.xlsx").content  # a small warehouse, so the copies run quickly
    ok(client.post("/api/data/upload?filename=x.xlsx", content=f))
    now = ok(client.get("/api/live"))["sim"]["now"]
    n = ok(client.get("/api/orders?status=all"))["total"]
    assert client.post("/api/trial", json={}).status_code == 400  # nothing changed
    who = ok(client.get("/api/meta"))["workers"]
    job = ok(client.post("/api/trial", json={"out": [who[-1]["id"]], "rules": {"pick_each": "single"}, "extra": [{"n": 1, "skill": "pack", "start": 8, "end": 12}]}))
    assert len(job["words"]) == 3
    assert client.post("/api/trial", json={"volume": 120}).status_code == 409  # one at a time
    for _ in range(400):
        job = ok(client.get("/api/trial"))
        if job["status"] in ("done", "failed"):
            break
        time.sleep(0.25)
    assert job["status"] == "done", job
    assert job["before"]["due"] and job["after"]["trips"] > job["before"]["trips"]
    assert ok(client.get("/api/live"))["sim"]["now"] == now and ok(client.get("/api/orders?status=all"))["total"] == n  # the real one is untouched


def test_what_goes_on_paper(client):
    step(client, 150)
    sheets = ok(client.get("/api/print/work"))["items"]
    assert sheets and all(t["status"] in ("released", "active") for t in sheets)
    for t in sheets:
        assert t["kind"] not in ("case", "each") or t["stops"]
        assert t["kind"] != "each" or all(s["tote"] for s in t["stops"])
    done = next(o for o in ok(client.get("/api/orders?status=packed&limit=50"))["orders"] if o["cartons"] or o["pallets"])
    slip = ok(client.get(f"/api/print/slips?ids={done['id']}"))["items"][0]
    assert slip["packed"] and slip["number"] == done["number"] and all(l["sent"] <= l["qty"] for l in slip["items"])
    labels = ok(client.get(f"/api/print/labels?ids={done['id']}"))["items"]
    assert len(labels) == done["cartons"] + done["pallets"] and len({x["code"] for x in labels}) == len(labels)
    spots = ok(client.get("/api/print/locations?q=a01-"))["items"]
    assert spots and all(x["code"].startswith("A01-") for x in spots)
    assert client.get("/api/print/slips").status_code == 400 and client.get("/api/print/labels?ids=999999").status_code == 404


def test_returns_are_inspected(client):
    step(client, 420)  # the van with returns comes at 10:20
    items = [r for r in ok(client.get("/api/inspect"))["items"] if r["note"].startswith("Returned") and not r["moving"]]
    assert items
    r = items[0]
    n = r["qty"]
    assert client.post(f"/api/inspect/{r['id']}", json={"good": n, "damaged": 1}).status_code == 400
    before = ok(client.get(f"/api/skus/{r['sku_id']}"))
    ok(client.post(f"/api/inspect/{r['id']}", json={"good": n - 3, "damaged": 2, "scrap": 1}))
    left = [x for x in ok(client.get("/api/inspect"))["items"] if x["sku_id"] == r["sku_id"] and x["loc"] == r["loc"]]
    assert [(x["qty"], x["status"]) for x in left] == [(2, "damaged")]
    assert client.post(f"/api/inspect/{r['id']}", json={"good": n - 3}).status_code == 409
    after = ok(client.get(f"/api/skus/{r['sku_id']}"))
    assert sum(s["qty"] for s in after["stock"]) == sum(s["qty"] for s in before["stock"]) - 1


def test_a_recall_finds_and_stops_a_lot(client):
    step(client, 180)
    lots = ok(client.get("/api/lots"))["lots"]
    lot = next(x for x in lots if x["picked"] and x["on_hand"])
    q = f"/api/lots/trace?sku_id={lot['sku_id']}&lot={lot['lot']}"
    t = ok(client.get(q))
    assert t["orders"] and sum(o["qty"] for o in t["orders"]) == lot["picked"] == t["inside"] + t["gone"]
    held = ok(client.post("/api/lots/hold", json={"sku_id": lot["sku_id"], "lot": lot["lot"], "reason": "Recall 12"}))["held"]
    assert held == t["for_sale"] > 0
    assert client.post("/api/lots/hold", json={"sku_id": lot["sku_id"], "lot": lot["lot"]}).status_code == 409
    step(client, 240)
    after = ok(client.get(q))
    assert after["for_sale"] == 0 and after["on_hand"] == t["on_hand"]  # nobody took any more of it
    assert after["inside"] + after["gone"] == lot["picked"]


def test_a_day_adds_up(client):
    """Every unit is accounted for: nothing is picked twice, and what came in less what went out is what is left."""
    from collections import Counter

    from app import db as dbm
    from app import models as M
    from sqlalchemy import func, select

    def stock(db):
        return Counter(dict(db.execute(select(M.Stock.sku_id, func.sum(M.Stock.qty)).group_by(M.Stock.sku_id)).all()))

    with dbm.SessionLocal() as db:
        before, first = stock(db), db.scalar(select(func.max(M.Txn.id))) or 0
    for _ in range(3):
        step(client, 240)
        with dbm.SessionLocal() as db:
            assert not db.execute(select(M.Order.number, M.OrderLine.qty, M.OrderLine.picked).join(M.Order, M.Order.id == M.OrderLine.order_id).where(M.OrderLine.picked > M.OrderLine.qty)).all()
            for t in db.scalars(select(M.Task).where(M.Task.kind.in_(("case", "each")))):
                ids = [s["line_id"] for s in t.data["stops"]]
                assert len(ids) == len(set(ids)), t.number
    with dbm.SessionLocal() as db:
        moved = Counter(dict(db.execute(select(M.Txn.sku_id, func.sum(M.Txn.qty)).where(M.Txn.id > first, M.Txn.kind.in_(("receive", "pick", "adjust", "count"))).group_by(M.Txn.sku_id)).all()))
        after = stock(db)
        off = {k: (before[k] + moved[k], after[k]) for k in before | moved | after if before[k] + moved[k] != after[k]}
        assert not off


def test_a_truck_is_released_by_hand(client):
    step(client, 30)
    truck = next(t for t in ok(client.get("/api/release"))["trucks"] if t["waiting"])
    r = ok(client.post("/api/release", json={"departure_id": truck["id"]}))
    assert r["trips"] == truck["waiting"]
    assert next(t for t in ok(client.get("/api/release"))["trucks"] if t["id"] == truck["id"])["waiting"] == 0
    assert client.post("/api/release", json={"departure_id": truck["id"]}).status_code == 409
    assert client.post("/api/release", json={}).status_code == 400
    step(client, 120)


def test_ordinary_exports_are_understood(client):
    import json

    products = "Item #,Description,Weight (lb),Units per case,Qty on hand\n1001,Coffee 12 oz,0.8,12,400\n1002,Coffee 5 lb,5.2,6,90\n"
    orders = "Order No.,Ship To,Item #,Quantity,Ship Date\n#1,Blue Door,1001,3,12/28/2026\n#1,Blue Door,1002,1,12/28/2026\n#2,Hotel,1003,2,12/29/2026\n"
    parts = [{"name": "items.csv", "size": len(products)}, {"name": "lines.csv", "size": len(orders)}]
    r = ok(client.post("/api/data/check", params={"parts": json.dumps(parts)}, content=products + orders))
    assert r["ok"], r["errors"]
    assert [(t["label"], t["sheet"]) for t in r["tables"]] == [("items.csv", "Products"), ("lines.csv", "Orders")]
    assert r["summary"]["products"] == 3 and any("1003" in n for n in r["notes"])
    # a shop's export: only orders, the customer on the first line of each, times with a zone
    shop = "Name,Email,Created at,Lineitem quantity,Lineitem name,Lineitem sku,Shipping Name\n#1,a@x.com,2026-12-28 09:12:00 -0500,2,Mug,M1,Ann\n#1,a@x.com,,1,Towel,T1,\n"
    r = ok(client.post("/api/data/check?filename=orders_export.csv", content=shop))
    assert r["ok"] and r["summary"]["orders"] == 1 and r["summary"]["products"] == 2, r["errors"]
    # headings nobody could guess: the person says what they are
    odd = "Bon,Klant,Artikel,Aantal\n1,Ann,X1,3\n2,Bob,X1,4\n"
    assert not ok(client.post("/api/data/check?filename=bonnen.csv", content=odd))["ok"]
    match = {"bonnen.csv": {"sheet": "Orders", "at": {"number": 0, "customer": 1, "sku": 2, "qty": 3}}}
    r = ok(client.post("/api/data/upload", params={"filename": "bonnen.csv", "match": json.dumps(match)}, content=odd))
    assert r["loaded"] and r["summary"]["lines"] == 2, r["errors"]
    assert client.post("/api/data/check?parts=[1]", content=odd).status_code == 400


def test_orders_wait_for_the_truck_of_their_day(client):
    rows = "Order,Customer,SKU,Qty,Ship date\n" + "".join(f"{n},Shop {n},X1,2,12/{28 + n}/2026\n" for n in range(4))
    r = ok(client.post("/api/data/upload?filename=week.csv", content=rows))
    assert r["loaded"], r["errors"]
    assert [o["due"][:10] for o in sorted(ok(client.get("/api/orders?status=all"))["orders"], key=lambda o: o["number"])] == ["2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31"]
    for day in range(1, 4):
        step(client, 720)
        step(client, 720)
        assert ok(client.get("/api/orders?status=all"))["counts"].get("shipped") == day


def test_customers_and_addresses(client):
    c = ok(client.post("/api/customers", json={"name": "Quay Deli", "street": " 5  Pier Road ", "city": "Salem", "state": "Massachusetts", "zip": "1970", "min_shelf_days": 9}))
    assert (c["street"], c["state"], c["zip"], c["complete"]) == ("5 Pier Road", "MA", "01970", True)
    assert c["route"] == "Boston stores"  # like the other stores in its state
    assert client.post("/api/customers", json={"name": "Nowhere", "route": "Moon"}).status_code == 400
    assert ok(client.patch(f"/api/customers/{c['id']}", json={"priority": 3}))["priority"] == 3
    k = pick_products(client, 1)[0]
    o = ok(client.post("/api/orders", json={"customer_id": c["id"], "lines": [{"sku_id": k["id"], "qty": 2}]}))
    assert ok(client.get(f"/api/orders/{o['id']}"))["address"] == ["5 Pier Road", "Salem, MA 01970"]
    o = ok(client.post("/api/orders", json={"customer_id": c["id"], "ship_to": "Quay Kiosk", "address": {"street": "9 Dock Street", "city": "Lynn", "state": "ma", "zip": "01901-1234"}, "lines": [{"sku_id": k["id"], "qty": 2}]}))
    slip = ok(client.get(f"/api/print/slips?ids={o['id']}"))["items"][0]
    assert (slip["ship_to"], slip["address"]) == ("Quay Kiosk", ["9 Dock Street", "Lynn, MA 01901-1234"])
    # a shop's file: buyers nobody has seen before, each with an address
    text = f"Name,Lineitem sku,Lineitem quantity,Shipping Name,Shipping Street,Shipping City,Shipping Province,Shipping Zip\n#77,{k['code']},1,Ann Example,1 Elm Street,Salem,MA,'01970\n"
    r = ok(client.post("/api/data/orders?save=true", content=text))
    assert r["saved"] and "Ann Example" in r["notes"][0]
    o = ok(client.get(f"/api/orders/{r['summary']['rows'][0]['id']}"))
    assert o["channel"] == "online" and o["address"] == ["1 Elm Street", "Salem, MA 01970"]


def test_new_products(client):
    k = ok(client.post("/api/skus", json={"code": "NEW-1", "name": "Tea tins", "kind": "piece", "per_case": 6, "per_pallet": 600}))
    assert k["loc"]
    assert client.post("/api/skus", json={"code": "new-1", "name": "Again"}).status_code == 400
    ok(client.patch(f"/api/skus/{k['id']}", json={"name": "Tea tins 100 g", "lb": 0.5}))
    assert ok(client.get(f"/api/skus/{k['id']}"))["lb"] == 0.5
    text = "SKU,Description,Case pack,Weight\nNEW-1,Tea tins 100 g,12,0.5\nNEW-2,Coffee tins,6,0.9\n"
    look = ok(client.post("/api/data/records?what=products", content=text))
    assert (look["summary"]["new"], look["summary"]["changed"], look["saved"]) == (1, 1, False)
    assert not ok(client.get("/api/skus?q=NEW-2"))
    assert ok(client.post("/api/data/records?what=products&save=true", content=text))["saved"]
    new = ok(client.get("/api/skus?q=NEW-2"))[0]
    # the first delivery comes in, is put away and can be sold
    ok(client.post("/api/inbound", json={"supplier": "Tea House", "lines": [{"sku_id": new["id"], "qty": 300}]}))
    ok(client.post("/api/sim/step", json={"minutes": 300}))
    assert ok(client.get("/api/skus?q=NEW-2"))[0]["on_hand"] > 0
    bad = ok(client.post("/api/data/records?what=customers&save=true", content="Customer code,Name,Truck route\nX1,Shop one,Moon\n"))
    assert not bad["ok"] and "Moon" in bad["errors"][0]["message"]
    assert ok(client.post("/api/data/records?what=customers&save=true", content="Customer code,Name,City\nX1,Shop one,Salem\n"))["summary"]["new"] == 1


def test_kits(client):
    a, b = pick_products(client, 2)
    case = pick_products(client, 1, "case")[0]
    k = ok(client.post("/api/kits", json={"code": "BOX-1", "name": "Test box", "parts": [{"sku_id": a["id"], "qty": 2}, {"sku_id": b["id"], "qty": 1}]}))
    assert client.post("/api/kits", json={"code": "BOX-2", "name": "Wrong", "parts": [{"sku_id": case["id"], "qty": 2}]}).status_code == 400
    assert client.post("/api/kits", json={"code": a["code"], "name": "Clash", "parts": [{"sku_id": b["id"], "qty": 2}]}).status_code == 400
    row = next(r for r in ok(client.get("/api/kits")) if r["code"] == "BOX-1")
    assert row["can_make"] > 0 and any(p["limit"] for p in row["parts"])
    assert ok(client.get("/api/skus?q=box-1&sets=true"))[0]["kind"] == "kit"
    web = next(c for c in ok(client.get("/api/meta"))["customers"] if c["code"] == "WEB")
    o = ok(client.post("/api/orders", json={"customer_id": web["id"], "priority": 3, "lines": [{"sku": "box-1", "qty": 3}, {"sku_id": a["id"], "qty": 1}]}))
    got = ok(client.get(f"/api/orders/{o['id']}"))
    assert {i["sku_id"]: i["qty"] for i in got["items"]} == {a["id"]: 7, b["id"]: 3} and got["kits"][0]["qty"] == 3
    # a later change of the kit leaves the order as it was
    ok(client.patch(f"/api/kits/{k['id']}", json={"parts": [{"sku_id": b["id"], "qty": 5}]}))
    assert len(ok(client.get(f"/api/print/slips?ids={o['id']}"))["items"][0]["kits"][0]["parts"]) == 2
    ok(client.post("/api/sim/step", json={"minutes": 420}))
    assert ok(client.get(f"/api/orders/{o['id']}"))["status"] in ("packed", "loaded", "shipped")
    r = ok(client.post("/api/data/orders", content="Order,Customer,SKU,Qty\nK-1,WEB,BOX-1,2\n"))
    assert r["ok"] and r["summary"]["units"] == 10
    ok(client.request("DELETE", f"/api/kits/{k['id']}"))
    assert not ok(client.post("/api/data/orders", content="Order,Customer,SKU,Qty\nK-1,WEB,BOX-1,2\n"))["ok"]


def test_a_kit_list_in_an_upload():
    from io import BytesIO

    from app import workbook as X
    from openpyxl import Workbook

    wb = Workbook()
    for name, rows in (("Orders", [("Order number", "Customer", "Product code", "Quantity", "City"), ("1", "Ann", "SET-1", 2, "Salem"), ("1", "Ann", "P1", 1, None)]),
                       ("Items", [("SKU", "Description", "Case pack"), ("P1", "Mug", 6), ("P2", "Tea", 12)]), ("Bundles", [("Bundle SKU", "Component SKU", "Qty"), ("SET-1", "P1", 1), ("SET-1", "P2", 2)])):
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    del wb["Sheet"]
    f = BytesIO()
    wb.save(f)
    ds, rep = X.read_workbook(f.getvalue(), "kits.xlsx")
    assert rep["ok"], rep["errors"]
    assert dict(map(tuple, ds["orders"][0]["lines"])) == {"P1": 3, "P2": 4} and ds["orders"][0]["kits"][0]["qty"] == 2
    assert {s["code"] for s in ds["skus"]} == {"P1", "P2"}


def test_a_report_from_the_floor(client):
    wid = ok(client.get("/api/meta"))["workers"][0]["id"]
    loc = ok(client.get("/api/stock?limit=1"))["rows"][0]["loc"]
    ok(client.post(f"/api/floor/report?worker_id={wid}", json={"loc": loc.lower(), "what": "count"}))
    assert client.post(f"/api/floor/report?worker_id={wid}", json={"loc": loc, "what": "count"}).status_code == 409
    ok(client.post(f"/api/floor/report?worker_id={wid}", json={"loc": loc, "what": "other", "note": "Bent beam"}))
    assert any("Bent beam" in a["message"] for a in ok(client.get("/api/tower"))["alerts"])
    assert client.post(f"/api/floor/report?worker_id={wid}", json={"loc": "ZZ", "what": "count"}).status_code == 400


def cents(x):
    from decimal import ROUND_HALF_UP, Decimal

    return float(Decimal(str(x)).quantize(Decimal("0.01"), ROUND_HALF_UP))


def test_billing_a_month(client):
    """From work on the floor to a paid invoice: nothing is billed twice, nothing is left out."""
    b = ok(client.get("/api/billing"))
    assert len(b["clients"]) == 3 and b["ready"]["n"] == 3 and b["ready"]["start"] == "2026-12-01" and b["ready"]["end"] == "2026-12-31" and b["sums"]["overdue"] > 0
    assert client.post("/api/invoices", json={"start": "2027-01-01", "end": "2027-01-11"}).status_code == 400  # today is not over
    made = ok(client.post("/api/invoices", json={"start": b["ready"]["start"], "end": b["ready"]["end"]}))["invoices"]
    assert len(made) == 3
    assert client.post("/api/invoices", json={"start": "2026-12-01", "end": "2026-12-31"}).status_code == 409  # not twice
    assert ok(client.get("/api/billing"))["ready"] is None
    v = ok(client.get(f"/api/invoices/{made[0]['id']}"))
    assert v["status"] == "draft" and all(l["amount"] == cents(round(l["qty"] * l["price"], 6)) for l in v["lines"])
    assert v["total"] == cents(sum(l["amount"] for l in v["lines"]))
    assert next(l for l in v["lines"] if l["key"] == "account")["qty"] == 1  # a whole month
    cid = v["client_id"]
    # a draft follows its charges and prices, a sent invoice does not
    x = ok(client.post(f"/api/clients/{cid}/charges", json={"text": "Relabeling", "qty": 3, "price": 55, "unit": "hour", "invoice_id": v["id"]}))
    ok(client.post(f"/api/clients/{cid}/charges", json={"text": "Credit for a late truck", "price": -40, "invoice_id": v["id"]}))
    w = ok(client.get(f"/api/invoices/{v['id']}"))
    assert w["total"] == cents(v["total"] + 125) and len(w["charges"]) == 2
    rates = {**ok(client.get(f"/api/billing/{cid}"))["rates"], "account": 300}
    assert ok(client.patch(f"/api/clients/{cid}", json={"rates": rates, "prices_from": "2026-12-01"}))["days"] > 31
    assert ok(client.get(f"/api/invoices/{v['id']}"))["total"] == cents(w["total"] + 50)
    ok(client.post(f"/api/invoices/{v['id']}/send"))
    ok(client.patch(f"/api/clients/{cid}", json={"rates": {**rates, "account": 900}, "prices_from": "2026-12-01"}))
    assert ok(client.get(f"/api/invoices/{v['id']}"))["total"] == cents(w["total"] + 50)
    assert client.delete(f"/api/charges/{x['id']}").status_code == 409
    assert client.post(f"/api/clients/{cid}/charges", json={"text": "Late", "price": 5, "invoice_id": v["id"]}).status_code == 409
    ok(client.post(f"/api/invoices/{v['id']}/pay", json={}))
    assert client.post(f"/api/invoices/{v['id']}/void").status_code == 409  # paid
    # a voided invoice gives its days back
    gone = made[1]
    ok(client.post(f"/api/invoices/{gone['id']}/void"))
    again = ok(client.post("/api/invoices", json={"start": "2026-12-01", "end": "2026-12-31"}))["invoices"]
    assert [i["client_id"] for i in again] == [gone["client_id"]] and again[0]["total"] == gone["total"] and again[0]["number"] != gone["number"]
    # on paper and as files
    p = ok(client.get(f"/api/print/invoices?ids={v['id']},{again[0]['id']}"))
    assert len(p["items"]) == 2 and p["items"][0]["bill_to"]["name"]
    assert b"Account fee" in client.get("/api/data/export/invoices.csv").content
    assert client.get(f"/api/invoices/{v['id']}/days.csv").content.count(b"2026-12-") > 31


def test_billing_counts_what_happened(client):
    """A closed day against the stock history, and prices that change along the way."""
    from sqlalchemy import select

    from app import db as dbm
    from app import models as M

    step(client, 1090)  # past midnight
    a, z = datetime(2027, 1, 11), datetime(2027, 1, 12)
    with dbm.session_scope() as db:
        c = db.scalars(select(M.Client).where(M.Client.code == "LAKE")).one()
        mine = {k.id for k in db.scalars(select(M.Sku).where(M.Sku.client_id == c.id))}
        d = db.scalars(select(M.ClientDay).where(M.ClientDay.client_id == c.id, M.ClientDay.day == a.date())).one()
        tx = [t for t in db.scalars(select(M.Txn).where(M.Txn.ts >= a, M.Txn.ts < z)) if t.sku_id in mine]
        assert d.qty["case"] == -sum(t.qty for t in tx if t.kind == "pick" and t.to == "Pallet")
        assert d.qty["pallet_out"] == sum(t.kind == "pick" and t.to == "Stage" for t in tx)
        assert d.qty.get("in_pallet", 0) == sum(t.kind == "receive" for t in tx)
        lines = {l.order_id for l in db.scalars(select(M.OrderLine).join(M.Order, M.Order.id == M.OrderLine.order_id).where(M.Order.status == "shipped", M.Order.shipped_at < z, M.OrderLine.picked > 0)) if l.sku_id in mine}
        assert d.qty["order"] == len(lines) and 0 < d.labor < 1000 and 50 < d.qty["store_chilled"] < 200
        # labor given to clients is never more than all labor
        from app.reports import day_numbers

        every = list(db.scalars(select(M.ClientDay).where(M.ClientDay.day == a.date())))
        assert len(every) == 3 and sum(x.labor for x in every) < day_numbers(db, a, z)["labor_cost"]
    page = ok(client.get(f"/api/billing/{c.id}"))
    assert page["month"]["total"] > 0 and page["days"][-1]["day"] == "2027-01-11"


def test_clients_and_their_products(client):
    new = ok(client.post("/api/clients", json={"name": "Bright Beauty", "rates": {"store_shelf": 6, "minimum": 310}, "tax_pct": 10, "state": "Massachusetts"}))
    assert client.post("/api/clients", json={"name": "bright beauty"}).status_code == 400
    assert client.post("/api/clients", json={"name": "Other", "rates": {"store_shelf": -1}}).status_code == 400
    found = ok(client.get(f"/api/clients/{new['id']}/products?q=health"))
    assert found["ids"] and ok(client.post(f"/api/clients/{new['id']}/products", json={"sku_ids": found["ids"]}))["changed"] == len(found["ids"])
    assert ok(client.get(f"/api/stock?client={new['id']}"))["total"] == len(found["ids"])
    sid = found["ids"][0]
    assert ok(client.get(f"/api/skus/{sid}"))["client"] == "Bright Beauty"
    ok(client.patch(f"/api/skus/{sid}", json={"client": ""}))
    assert ok(client.get(f"/api/skus/{sid}"))["client"] == ""
    assert client.patch(f"/api/skus/{sid}", json={"client": "Nobody"}).status_code == 400
    page = ok(client.get(f"/api/billing/{new['id']}"))["month"]  # the first day: a 31st of the minimum, raised from less, plus tax
    assert page["subtotal"] == 10 and page["tax"] == 1 and page["lines"][-1]["key"] == "minimum"
    assert client.patch(f"/api/clients/{new['id']}", json={"active": False}).status_code == 409  # goods are still here
    ok(client.post(f"/api/clients/{new['id']}/products", json={"sku_ids": found["ids"], "remove": True}))
    ok(client.patch(f"/api/clients/{new['id']}", json={"active": False}))
    assert new["id"] not in [c["id"] for c in ok(client.get("/api/clients"))]
    r = ok(client.post("/api/data/records?what=products&save=true&filename=p.csv", content=b"Product code,Name,Client\nN-1,New thing,Pawprint Pet Foods\n"))
    assert r["saved"], r
    r = ok(client.post("/api/data/records?what=products&save=true&filename=p.csv", content=b"Product code,Name,Client\nN-2,New thing,Nobody\n"))
    assert not r["ok"] and "Nobody" in r["errors"][0]["message"]


def test_clients_in_an_upload(client):
    from openpyxl import Workbook

    wb = Workbook()
    p, o, c = wb.active, wb.create_sheet("Orders"), wb.create_sheet("Storage clients")
    p.title = "Products"
    for r in (["Product code", "Name", "Picked by", "Units on a pallet", "Client"], ["A", "Soap", "case", 40, "BB"], ["B", "Rope", "case", 40, "Cord Co"], ["C", "Tape", "case", 40, None]):
        p.append(r)
    for r in (["Order number", "Customer", "Product code", "Quantity", "Ordered at"], ["1", "Ann", "A", 4, "2027-01-11"], ["1", "Ann", "B", 2, "2027-01-11"], ["2", "Bob", "C", 3, "2027-01-11"]):
        o.append(r)
    for r in (["Client code", "Name", "Pallet storage", "Order shipped", "Case picked"], ["BB", "Bright Beauty", 31, 5, 1]):
        c.append(r)
    f = io.BytesIO()
    wb.save(f)
    r = ok(client.post("/api/data/upload?filename=x.xlsx", content=f.getvalue()))
    assert r["loaded"] and any("no prices" in n for n in r["notes"]), r
    ok(client.post("/api/sim/step", json={"minutes": 1090}))
    b = {x["name"]: x for x in ok(client.get("/api/billing"))["clients"]}
    assert set(b) == {"Bright Beauty", "Cord Co"} and not b["Cord Co"]["priced"]
    v = ok(client.post("/api/invoices", json={"start": "2027-01-11", "end": "2027-01-11"}))["invoices"]
    assert len(v) == 1  # no prices, no invoice
    got = {l["key"]: l for l in ok(client.get(f"/api/invoices/{v[0]['id']}"))["lines"]}
    assert got["order"]["qty"] == 1 and got["case"]["qty"] == 4 and got["store_pallet"]["amount"] in (1, 2, 3)  # a dollar a day for each pallet location
    ok(client.post("/api/clients", json={"name": "Added later", "rates": {"order": 1}}))
    ok(client.post("/api/sim/reset", json={}))
    assert {x["name"] for x in ok(client.get("/api/clients"))} == {"Bright Beauty", "Cord Co", "Added later"}


def test_billing_minimum_is_per_month():
    """A busy month does not make up for a quiet one, even when both go on one invoice."""
    from datetime import date
    from types import SimpleNamespace as N

    from app.billing import month_days, total

    prices = {"order": 1.0, "minimum": 100.0}
    days = [N(day=date(2026, m, d), qty={"order": 10 if m == 11 else 1}, prices=prices) for m in (11, 12) for d in range(1, month_days(date(2026, m, 1)) + 1)]
    assert total(days, [])["total"] == 300 + 100
    assert total(days[30:], [])["total"] == 100
    assert total(days[:30], [])["total"] == 300
