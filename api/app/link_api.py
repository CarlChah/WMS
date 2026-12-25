"""Connections to other systems.

Two directions:

* ``/api/link/*``   another system calls us with an access key: send orders and deliveries, read stock, orders and trucks,
                    tell us a truck is late. Every change makes the plan again, the same as on the screens.
* ``/api/tms/*``    we call the GehirnTruckOp TMS, as one of its customers, through a customer portal link that the TMS
                    office hands out. That needs no change in the TMS: we price and book a truck for what is going out,
                    and read where it is.
"""
from __future__ import annotations

import ipaddress
import math
import os
import secrets
import socket
from datetime import datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import address as A
from . import auth, config, floor, kits, orders, planner, seed, tenant
from . import db as dbm
from . import models as M
from . import services as S
from .core import bad, iso, who, write
from .ops import ops
from .services import LOCK, utcnow
from .work_api import add_inbound
from .world import World

router = APIRouter(tags=["connections"])
open_router = APIRouter(prefix="/api/link", tags=["link"])


# ----------------------------------------------------------------------------- access keys
@router.get("/api/keys")
def keys(db: Session = Depends(dbm.get_db)):
    return [{"id": k.id, "label": k.label, "hint": k.hint, "created": iso(k.created), "last_used": iso(k.last_used)} for k in db.scalars(select(M.ApiKey).order_by(M.ApiKey.id.desc()))]


@router.post("/api/keys")
def new_key(body: dict = Body(default={})):
    """The key is shown once; only its hash is kept."""
    if auth.principal().role != "owner":
        bad("Only the account owner can make access keys.", 403)
    key = "wms_" + secrets.token_urlsafe(30)
    with write() as db:
        if (db.scalar(select(func.count()).select_from(M.ApiKey)) or 0) >= 20:
            bad("There are already 20 keys. Remove one that is not used.")
        k = M.ApiKey(key_hash=auth.digest(key), label=str(body.get("label") or "Connection")[:80], hint=key[-4:], created=utcnow())
        db.add(k)
        db.flush()
        return {"id": k.id, "key": key, "label": k.label}


@router.delete("/api/keys/{kid}")
def drop_key(kid: int):
    if auth.principal().role != "owner":
        bad("Only the account owner can remove access keys.", 403)
    with write() as db:
        k = db.get(M.ApiKey, kid)
        if k is None:
            bad("No such key.", 404)
        db.delete(k)
    return {"ok": True}


async def by_key(request: Request) -> int:
    """The company an access key belongs to."""
    from starlette.concurrency import run_in_threadpool

    h = request.headers.get("authorization", "")
    key = (h[7:].strip() if h[:7].lower() == "bearer " else "") or request.headers.get("x-api-key", "")

    def find() -> int | None:
        with tenant.system(), dbm.session_scope() as db:
            k = db.scalars(select(M.ApiKey).where(M.ApiKey.key_hash == auth.digest(key))).first() if key else None
            if k is None:
                return None
            stale = k.last_used is None or (utcnow() - k.last_used).total_seconds() > 300
            cid, kid = k.company_id, k.id
        if stale:
            with LOCK, tenant.system(), tenant.writing(), dbm.session_scope() as db:
                k = db.get(M.ApiKey, kid)
                if k:
                    k.last_used = utcnow()
        return cid

    auth.throttle("link:" + (request.client.host if request.client else ""), limit=1200, per_seconds=60)
    cid = await run_in_threadpool(find)
    if cid is None:
        raise HTTPException(401, "This access key is not valid.")
    tenant.set_for_request(cid)
    tenant.set_writing_for_request(request.method != "GET")
    return cid


def _customer(w: World, body: dict) -> M.Customer:
    want = str(body.get("customer") or "").strip().lower()
    for c in w.customers.values():
        if want in (c.code.lower(), c.name.lower()):
            return c
    bad(f"There is no customer {body.get('customer')!r}.")


@open_router.get("/status")
def link_status(cid: int = Depends(by_key), db: Session = Depends(dbm.get_db)):
    return {"warehouse": S.company(db).name, "now": iso(S.sim(db).now)}


@open_router.post("/orders")
def link_order(body: dict = Body(...), cid: int = Depends(by_key)):
    """``{ref, customer, lines: [{sku, qty}], ship_by?, priority?, ship_to?, address?: {street, city, state, zip}}``. Sending the same ``ref`` again gives back the first order."""
    ref = str(body.get("ref") or "")[:60]
    with LOCK, dbm.session_scope() as db:
        if ref:
            o = db.scalars(select(M.Order).where(M.Order.ref == ref)).first()
            if o:
                return {"number": o.number, "ref": ref, "status": o.status, "ship_at": iso(o.due), "ready_at": iso(o.eta), "repeated": True}
        floor.catch_up(db)
        w = World(db)
        o = orders.place(w, {**body, "customer_id": _customer(w, body).id}, source="link", ref=ref)
        w.log("order", f"{o.number} came in from a connected system.", "order", o.id, "Connection")
        planner.replan(w, f"{o.number} came in", auto=False, focus=o.id)
        ops.watch(w)
        floor.settle_now(db, w)
        return {"number": o.number, "ref": ref, "status": o.status, "ship_at": iso(o.due), "ready_at": iso(o.eta), "on_time": bool(o.eta and o.eta <= o.due), "short": [{"sku": w.skus[l.sku_id].code, "units": l.short} for l in w.lines[o.id] if l.short]}


@open_router.get("/orders/{ref}")
def link_order_state(ref: str, cid: int = Depends(by_key), db: Session = Depends(dbm.get_db)):
    o = db.scalars(select(M.Order).where((M.Order.ref == ref) | (M.Order.number == ref), M.Order.status != "future")).first()
    if o is None:
        bad("No such order.", 404)
    ls = db.execute(select(M.Sku.code, M.OrderLine.qty, M.OrderLine.picked, M.OrderLine.short).join(M.Sku, M.Sku.id == M.OrderLine.sku_id).where(M.OrderLine.order_id == o.id)).all()
    return {"number": o.number, "ref": o.ref, "status": o.status, "ship_at": iso(o.due), "ready_at": iso(o.eta), "shipped_at": iso(o.shipped_at), "pallets": o.pallets, "cartons": len(o.cartons or []), "lines": [{"sku": c, "ordered": q, "picked": p, "short": s} for c, q, p, s in ls]}


@open_router.get("/stock")
def link_stock(cid: int = Depends(by_key), db: Session = Depends(dbm.get_db)):
    have = dict(db.execute(select(M.Stock.sku_id, func.sum(M.Stock.qty)).where(M.Stock.status == "available").group_by(M.Stock.sku_id)).all())
    want = dict(db.execute(select(M.OrderLine.sku_id, func.sum(M.OrderLine.qty - M.OrderLine.picked)).join(M.Order, M.Order.id == M.OrderLine.order_id).where(M.Order.status.in_(("open", "working", "hold"))).group_by(M.OrderLine.sku_id)).all())
    left, whose = kits.free(db), dict(db.execute(select(M.Client.id, M.Client.code)).all())
    return [{"sku": k.code, "client": whose.get(k.client_id, ""), "name": k.name, "on_hand": have.get(k.id, 0), "promised": want.get(k.id, 0), "free": max(0, have.get(k.id, 0) - want.get(k.id, 0))} for k in db.scalars(select(M.Sku).where(M.Sku.active.is_(True)).order_by(M.Sku.code))] + [
        {"sku": k.code, "name": k.name, "on_hand": 0, "promised": 0, "free": kits.can_make(k, left), "kit": True} for k in kits.by_code(db).values()]


@open_router.get("/departures")
def link_departures(cid: int = Depends(by_key), db: Session = Depends(dbm.get_db)):
    """What leaves next: a TMS reads this to send the right truck at the right time."""
    now = S.sim(db).now
    out = []
    for d in db.scalars(select(M.Departure).where(M.Departure.status == "open", M.Departure.leaves < now + timedelta(days=2)).order_by(M.Departure.leaves)):
        os = db.execute(select(M.Order.number, M.Order.status, M.Order.pallets, M.Order.eta, M.Customer.name, M.Customer.city, M.Customer.state).join(M.Customer, M.Customer.id == M.Order.customer_id).where(M.Order.departure_id == d.id, M.Order.status.in_(("open", "working", "packed", "loaded")))).all()
        if os:
            etas = [o.eta for o in os if o.eta]
            out.append({"id": d.id, "route": d.route, "carrier": d.carrier, "kind": d.kind, "leaves": iso(d.leaves), "ready_at": iso(max(etas)) if etas else None, "orders": [{"number": o.number, "customer": o.name, "city": o.city, "state": o.state, "status": o.status, "pallets": o.pallets} for o in os]})
    return out


@open_router.post("/departures/{did}/time")
def link_departure_time(did: int, body: dict = Body(...), cid: int = Depends(by_key)):
    """The truck comes earlier or later: ``{leaves}``. The plan follows."""
    from .work_api import departure_action

    return departure_action(did, "time", {"leaves": body.get("leaves")})


@open_router.post("/inbound")
def link_inbound(body: dict = Body(...), cid: int = Depends(by_key)):
    """An advance shipping notice: ``{number, supplier, appt, lines: [{sku, qty, lot?, expiry?}]}``."""
    from .core import change

    with change("A delivery was announced") as w:
        i = add_inbound(w, body, source="link")
        out = {"number": i.number, "pallets": i.pallets, "appt": iso(i.appt)}
    return out


# ----------------------------------------------------------------------------- the TMS
def _public(url: str) -> None:
    """Only call real, public web addresses, so the link box cannot be used to reach things inside the hosting network."""
    u = urlparse(url)
    if os.environ.get("WMS_LINK_PRIVATE") == "1":  # for a TMS on the same machine while developing
        return
    if u.scheme != "https" or not u.hostname:
        bad("The TMS address must start with https://.")
    try:
        ips = {i[4][0] for i in socket.getaddrinfo(u.hostname, u.port or 443)}
    except OSError:
        bad("That address cannot be found. Check the link.")
    if any(not ipaddress.ip_address(i.split("%")[0]).is_global for i in ips):
        bad("That address is not a public website.")


def _guesses(link: str) -> list[str]:
    """Where the TMS service may be, from the address of its website."""
    u = urlparse(link)
    host, port = u.hostname or "", u.port
    out = []
    if port == 3000:
        out.append(f"{u.scheme}://{host}:8000")
    if "-web." in host:
        out.append(f"{u.scheme}://{host.replace('-web.', '-api.')}")
    out.append(f"{u.scheme}://{host}" + (f":{port}" if port else ""))
    return out


def _tms(db: Session) -> dict:
    t = (S.company(db).settings or {}).get("tms")
    if not t:
        bad("The TMS is not connected yet.", 409)
    return t


def _call(t: dict, path: str, body: dict | None = None):
    _public(t["url"])
    try:
        with httpx.Client(timeout=60, follow_redirects=False) as c:
            r = c.request("POST" if body is not None else "GET", t["url"] + path, json=body, headers={"Authorization": "Bearer " + t["key"], "User-Agent": "gehirn-wms"})
    except httpx.HTTPError:
        bad("The TMS does not answer. On free hosting it sleeps when nobody uses it; try again in a minute.", 502)
    if r.status_code in (401, 403):
        bad("The TMS does not accept the link any more. Ask for a new one and connect again.", 409)
    try:
        d = r.json()
    except ValueError:
        bad("The TMS gave an answer that cannot be read.", 502)
    if r.status_code >= 400:
        bad(f"The TMS says: {str(d.get('detail') if isinstance(d, dict) else d)[:200]}", 409)
    return d


@router.get("/api/tms")
def tms_state(db: Session = Depends(dbm.get_db)):
    t = (S.company(db).settings or {}).get("tms")
    return {"connected": False} if not t else {"connected": True, "url": t["url"], "customer": t.get("customer"), "carrier": t.get("carrier"), "origin": t.get("origin"), "auto": bool(t.get("auto")), "since": t.get("since")}


@router.post("/api/tms/connect")
def tms_connect(body: dict = Body(...)):
    """``{link}``: a customer portal link from the TMS (Customers, Portal link). ``{zip, city}``: where this warehouse is."""
    link = str(body.get("link") or "").strip()
    key = (parse_qs(urlparse(link).query).get("key") or [""])[0]
    if not key:
        bad("Paste the whole customer portal link from the TMS. It has ?key= in it.")
    tries = [str(body["api"]).rstrip("/")] if body.get("api") else _guesses(link)
    found, me = "", None
    for u in tries:
        try:
            me = _call({"url": u, "key": key}, "/api/portal/me")
            found = u
            break
        except HTTPException as e:
            last = e
    if not me or "customer" not in me:
        raise last if not me else HTTPException(409, "That link is not a customer portal link.")
    z = str(body.get("zip") or "").strip()
    with write() as db:
        co = S.company(db)
        co.settings = {**co.settings, "tms": {"url": found, "key": key, "customer": me["customer"]["name"], "carrier": me["carrier"], "origin": {"zip": z, "name": co.name} if z else None, "since": iso(utcnow())}}
        S.log(db, S.sim(db).now, "tms", f"Connected to {me['carrier']} as {me['customer']['name']}.", actor=who())
    with dbm.session_scope() as db:
        return tms_state(db)


@router.delete("/api/tms")
def tms_disconnect():
    with write() as db:
        co = S.company(db)
        co.settings = {k: v for k, v in co.settings.items() if k != "tms"}
    return {"connected": False}


@router.get("/api/tms/shipments")
def tms_shipments(db: Session = Depends(dbm.get_db)):
    """The shipments we booked, with where the TMS says they are."""
    t = _tms(db)
    mine: dict[int, list] = {}
    for o in db.scalars(select(M.Order).where(M.Order.tms_id.is_not(None)).order_by(M.Order.id)):
        mine.setdefault(o.tms_id, []).append(o)
    if not mine:
        return []
    names = dict(db.execute(select(M.Customer.id, M.Customer.name)).all())
    got = {s["id"]: s for show in ("active", "delivered") for s in _call(t, f"/api/portal/shipments?show={show}&limit=300")["shipments"]}
    keep = ("number", "phase", "phase_label", "pickup_open", "delivery_open", "delivery_close", "delivered_at", "price", "miles", "mode")
    return [{"id": k, "orders": [{"id": o.id, "number": o.number} for o in os], "customer": names.get(os[0].customer_id, ""), "tms_ref": os[0].tms_ref, "shipment": {f: s[f] for f in keep} if (s := got.get(k)) else None} for k, os in sorted(mine.items(), reverse=True)]


def _load_of(db: Session, o: M.Order) -> tuple[float, float]:
    """Pounds and pallets of one order. The pallets keep their fraction, so small orders for one address share a pallet."""
    lb = cube = 0.0
    n = 0
    for q, k in db.execute(select(M.OrderLine.qty, M.Sku).join(M.Sku, M.Sku.id == M.OrderLine.sku_id).where(M.OrderLine.order_id == o.id)):
        lb += q * k.lb
        whole = q // k.per_pallet if k.kind == "case" else 0
        n += whole
        cube += (q - whole * k.per_pallet) * k.l_in * k.w_in * k.h_in / 1728
    return lb, max(n + cube / 62, 0.02)


def _stop(db: Session, ids: list) -> tuple[M.Customer, list[M.Order]]:
    """The orders of one booking: one customer, none booked before."""
    os = list(db.scalars(select(M.Order).where(M.Order.id.in_([int(i) for i in ids or []])).order_by(M.Order.id)))
    if not os:
        bad("No such order.", 404)
    if len({o.customer_id for o in os}) > 1:
        bad("One booking goes to one customer.")
    if len({tuple(A.lines(o.address or {})) for o in os}) > 1:
        bad("One booking goes to one address.")
    for o in os:
        if o.tms_id:
            bad(f"{o.number} is already booked as {o.tms_ref}.")
        if o.status in ("shipped", "cancelled", "future"):
            bad(f"{o.number} is {o.status} and cannot be booked.")
    return db.get(M.Customer, os[0].customer_id), os


@router.get("/api/tms/stops")
def tms_stops(db: Session = Depends(dbm.get_db)):
    """What still needs a truck, by departure and customer: all orders for one address on one truck are one booking."""
    rows = db.execute(select(M.Order, M.Customer, M.Departure).join(M.Customer, M.Customer.id == M.Order.customer_id).join(M.Departure, M.Departure.id == M.Order.departure_id)
                      .where(M.Order.status.in_(("open", "working", "packed", "loaded")), M.Order.tms_id.is_(None), M.Departure.kind == "truck", M.Departure.status == "open").order_by(M.Departure.leaves, M.Customer.name, M.Order.id)).all()
    out: dict[int, dict] = {}
    for o, c, d in rows:
        t = out.setdefault(d.id, {"id": d.id, "route": d.route, "leaves": iso(d.leaves), "stops": {}})
        a = A.of(o, c)
        own = bool(o.address)  # goes somewhere else than this customer's usual place
        s = t["stops"].setdefault((c.id, *A.lines(a)) if own else c.id, {"id": f"{c.id}-{o.id}" if own else str(c.id), "customer_id": c.id, "customer": o.ship_to if own and o.ship_to else c.name, "city": a.get("city", ""), "state": a.get("state", ""), "zip": a.get("zip", "")[:5], "orders": []})
        s["orders"].append({"id": o.id, "number": o.number})
    return [{**t, "stops": list(t["stops"].values())} for t in out.values()]


@router.post("/api/tms/quote")
def tms_quote(body: dict = Body(...)):
    """Prices for one stop: ``{order_ids, zip?}``. A ``zip`` typed here is remembered for the customer."""
    z = str(body.get("zip") or "").strip()
    if z and not (len(z) == 5 and z.isdigit()):
        bad("A ZIP code has five digits.")
    with dbm.session_scope() as db:
        t = _tms(db)
        c, os = _stop(db, body.get("order_ids"))
        loads = [_load_of(db, o) for o in os]
        pallets = max(1, math.ceil(sum(p for _, p in loads) - 0.05))
        lb = round(sum(w for w, _ in loads) + 40 * pallets)
        origin = t.get("origin")
        if not origin:
            bad("Set the ZIP code of this warehouse first, on the Connections screen.")
        own = (os[0].address or {}).get("zip", "")[:5]
        z, cid, name = z or own or c.zip, c.id, (os[0].ship_to if os[0].address else "") or c.name
        if not z:
            bad(f"Enter the delivery ZIP code of {name}.")
        due = min(o.due for o in os)
        remember = z != c.zip and not os[0].address
    if remember:
        with write() as db:
            db.get(M.Customer, cid).zip = z
    now = datetime.fromisoformat(_call(t, "/api/portal/me")["now"])
    pick = max(due - timedelta(minutes=30), now + timedelta(hours=2)).replace(second=0, microsecond=0)
    q = _call(t, "/api/portal/quotes", {"weight": lb, "pallets": pallets, "pickup_open": iso(pick), "origin_new": {"name": origin["name"], "zip": origin["zip"]}, "dest_new": {"name": name, "zip": z}, "commodity": "Packaged goods"})
    return {"customer": name, "weight": lb, "pallets": pallets, "pickup": iso(pick), "moved": pick > due, "quote_id": q["id"], "options": [{k: x.get(k) for k in ("key", "mode", "service", "total", "delivery_open", "delivery_close", "transit_days", "co2_kg")} for x in q["options"]]}


@router.post("/api/tms/book")
def tms_book(body: dict = Body(...)):
    """``{order_ids, quote_id, option}``: turn a price into a booked truck."""
    with dbm.session_scope() as db:
        t = _tms(db)
        _, os = _stop(db, body.get("order_ids"))
        ids, numbers = [o.id for o in os], [o.number for o in os]
    ref = numbers[0] + (f" and {len(numbers) - 1} more" if len(numbers) > 1 else "")
    r = _call(t, f"/api/portal/quotes/{int(body['quote_id'])}/book", {"option": body.get("option"), "reference": ref})
    s = r["shipment"]
    with write() as db:
        for i in ids:
            o = db.get(M.Order, i)
            o.tms_id, o.tms_ref = s["id"], s["number"]
        S.log(db, S.sim(db).now, "tms", f"{ref} booked with the TMS as {s['number']}, ${s['price']:,.0f}.", "order", ids[0], who())
        return {"tms_ref": s["number"], "price": s["price"], "delivery_close": s["delivery_close"]}


# ----------------------------------------------------------------------------- the sample as a file
def sample_dataset() -> tuple[dict, list[dict]]:
    """The sample warehouse and its first day of orders, in the upload format."""
    ds = seed.generate()
    sk = [SimpleNamespace(id=n, **{k: v for k, v in s.items()}) for n, s in enumerate(ds["skus"], 1)]
    cu = [SimpleNamespace(**c) for c in ds["customers"]]
    rows = []
    for n, o in enumerate(seed.day_orders(ds["seed"], config.SIM_START.date(), sk, {s.id: s.pop for s in sk}, cu), 1):
        for s, q in o["lines"]:
            rows.append({"number": f"S-{10000 + n}", "customer": o["customer"].code, "sku": s.code, "qty": q, "created": o["created"], "ship_to": o.get("ship_to", ""), **(o.get("address") or {})})
    return ds, rows
