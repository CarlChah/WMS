"""Customers and products of the warehouse that is running: look them up, add them, change them, one at a time or from a file."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session, object_session
from sqlalchemy.orm.attributes import flag_modified

from . import address as A
from . import billing
from . import db as dbm
from . import models as M
from . import services as S
from . import workbook as X
from .core import bad, change, iso, who, write
from .services import LOCK
from .world import World, forget

router = APIRouter(tags=["records"])
CHANNELS = ("store", "wholesale", "online")
CUSTOMER = ("name", "channel", "priority", "route", "min_shelf_days", "street", "city", "state", "zip")
SKU_NUMBERS = {"per_case": (1, 1e5), "per_pallet": (1, 1e6), "l_in": (0.1, 200), "w_in": (0.1, 200), "h_in": (0.1, 200), "lb": (0.01, 5000), "value": (0, 1e6), "shelf_days": (0, 5000), "lead_days": (0.1, 365),
               "face_min": (0, 1e6), "face_max": (1, 1e6), "units_day": (0, 1e7)}
WHOLE = ("per_case", "per_pallet", "shelf_days", "face_min", "face_max")


def routes(db: Session) -> list[dict]:
    return (S.company(db).settings or {}).get("routes") or []


def usual_route(db: Session, rs: list[dict], channel: str, state: str) -> str:
    """The route most customers like this one are on: same type and state, else the first route of the right kind."""
    if state:
        r = db.execute(select(M.Customer.route).where(M.Customer.channel == channel, M.Customer.state == state, M.Customer.route != "").group_by(M.Customer.route).order_by(func.count().desc(), M.Customer.route).limit(1)).scalar()
        if r in {x["route"] for x in rs}:
            return r
    want = "parcel" if channel == "online" else "truck"
    return next((r["route"] for r in rs if r["kind"] == want), rs[0]["route"] if rs else "")


def remember(db: Session, part: str, rows: list[dict]) -> None:
    """Put new and changed records into the saved upload too, so they are still there after a restart or going live."""
    if (S.company(db).settings or {}).get("source") != "upload":
        return
    d = db.scalars(select(M.StoredDataset)).first()
    if d is None:
        return
    have = {str(r["code"]).lower(): r for r in d.payload.get(part) or []}
    for r in rows:
        k = str(r["code"]).lower()
        have[k] = {**have.get(k, {}), **r}
    d.payload = {**d.payload, part: list(have.values())}
    d.summary = {**(d.summary or {}), {"skus": "products"}.get(part, part): len(have)}
    flag_modified(d, "payload")


# ----------------------------------------------------------------------------- customers
def _customer(c: M.Customer, d: dict, rs: list[dict]) -> None:
    """Put the values of ``d`` on a customer, or refuse with a reason."""
    if "name" in d:
        c.name = " ".join(str(d["name"] or "").split())[:120]
    if not c.name:
        bad("Enter a name.")
    if d.get("channel"):
        if d["channel"] not in CHANNELS:
            bad("A customer is a store, wholesale or online.")
        c.channel = d["channel"]
    for f, lo, hi in (("priority", 1, 3), ("min_shelf_days", 0, 3650)):
        if d.get(f) not in (None, ""):
            try:
                setattr(c, f, max(lo, min(hi, int(d[f]))))
            except (TypeError, ValueError):
                bad(f"{d[f]} is not a whole number.")
    if d.get("route"):
        r = next((r["route"] for r in rs if r["route"].lower() == str(d["route"]).lower()), None)
        if r is None:
            bad(f"No truck runs a route called {d['route']}. The routes are: {', '.join(x['route'] for x in rs)}.")
        c.route = r
    a = A.clean(d)
    for f, n in (("street", 160), ("city", 80), ("state", 4), ("zip", 10)):
        if f in d:
            v = a.get(f, "")
            if f == "state" and len(v) > 4:
                bad("Use the short form of the state, like MA.")
            setattr(c, f, v[:n])


def new_customer(db: Session, d: dict, rs: list[dict], taken: set[str]) -> M.Customer:
    code = " ".join(str(d.get("code") or "").split())[:20]
    if not code:
        n = len(taken) + 1
        while f"c{n:04d}" in taken:
            n += 1
        code = f"C{n:04d}"
    if code.lower() in taken:
        bad(f"There is a customer with the code {code} already.")
    ch = d.get("channel") or "store"
    c = M.Customer(code=code, name="", channel=ch if ch in CHANNELS else "store", priority=1, min_shelf_days=0, route=usual_route(db, rs, ch, A.clean(d).get("state", "")), street="", city="", state="", zip="")
    _customer(c, d, rs)
    db.add(c)
    taken.add(code.lower())
    return c


def customer_row(c: M.Customer) -> dict:
    return {"id": c.id, "code": c.code, **{f: getattr(c, f) for f in CUSTOMER}, "complete": A.complete(A.clean({f: getattr(c, f) for f in A.FIELDS}))}


def _saved(c: M.Customer) -> dict:
    return {"code": c.code, **{f: getattr(c, f) for f in CUSTOMER}}


@router.get("/api/customers")
def customers(db: Session = Depends(dbm.get_db), q: str = "", limit: int = Query(200, le=5000)):
    now = S.sim(db).now
    n = {i: (a, t) for i, a, t in db.execute(select(M.Order.customer_id, func.count(), func.max(M.Order.created)).where(M.Order.status.not_in(("future", "cancelled")), M.Order.created >= now - timedelta(days=30)).group_by(M.Order.customer_id))}
    rows = [{**customer_row(c), "orders": n.get(c.id, (0, None))[0], "last": iso(n.get(c.id, (0, None))[1])} for c in db.scalars(select(M.Customer).order_by(M.Customer.name))]
    out = [r for r in rows if all(w in f"{r['code']} {r['name']} {r['city']} {r['route']}".lower() for w in q.lower().split())]
    return {"total": len(out), "all": len(rows), "no_address": sum(not r["complete"] and r["channel"] != "online" for r in rows), "routes": routes(db), "rows": out[:limit]}


@router.post("/api/customers")
def add_customer(body: dict = Body(...)):
    with write() as db:
        c = new_customer(db, body, routes(db), {x.lower() for x in db.scalars(select(M.Customer.code))})
        db.flush()
        S.log(db, S.sim(db).now, "customer", f"{c.name} was added as a customer.", "", None, who())
        remember(db, "customers", [_saved(c)])
        return customer_row(c)


@router.patch("/api/customers/{cid}")
def edit_customer(cid: int, body: dict = Body(...)):
    with change("A customer's rules changed") as w:
        c = w.customers.get(cid)
        if c is None:
            bad("No such customer.", 404)
        _customer(c, body, routes(w.db))
        w.db.flush()
        remember(w.db, "customers", [_saved(c)])
        out = customer_row(c)
    return out


# ----------------------------------------------------------------------------- products
def free_face(w: World, k: M.Sku) -> int | None:
    """A free pick location for a new product: halfway down the list by distance, so the best ones stay free for fast sellers."""
    used = {x.face_id for x in w.skus.values()}
    used |= set(w.db.scalars(select(M.Sku.face_id).where(M.Sku.face_id.is_not(None))))
    home = w.places["case_start" if k.kind == "case" else "each_start"]
    opts = [l for l in w.locs.values() if l.kind == k.kind and l.zone == k.zone and l.hazmat == k.hazmat and not l.blocked and l.id not in used and not any(s.qty for s in w.by_loc[l.id].values())]
    opts.sort(key=lambda l: (abs(l.x - home.x) + l.y + (0 if 28 <= l.height_in <= 62 else 14), l.id))
    return opts[len(opts) // 3].id if opts else None


def check_sku(k) -> None:
    if not k.name:
        bad("Enter a name.")
    if k.kind == "case":
        k.per_case = 1
    if k.per_case > k.per_pallet:
        bad("A pallet holds at least one full case.")
    if k.face_min >= k.face_max:
        bad("The refill level must be below what the pick location holds.")


def edit_sku_fields(k: M.Sku, d: dict) -> None:
    """Values that may change at any time. How a product is picked and where it may stand is fixed when it is made."""
    for f in ("name", "family", "supplier"):
        if f in d:
            setattr(k, f, " ".join(str(d[f] or "").split())[: {"name": 120, "family": 60, "supplier": 80}[f]])
    if "client" in d:
        k.client_id = billing.owner(object_session(k), d["client"])
    for f, (lo, hi) in SKU_NUMBERS.items():
        if d.get(f) in (None, ""):
            continue
        try:
            v = float(d[f])
        except (TypeError, ValueError):
            bad(f"{d[f]} is not a number.")
        if not lo <= v <= hi:
            bad("That number is out of range.")
        setattr(k, f, int(v) if f in WHOLE else v)
    check_sku(k)


def new_sku(w: World, p: dict) -> M.Sku:
    """``p``: a row of the Products sheet, complete."""
    rep = X.Report()
    row = X.product(p, float(p.get("units_day") or 0), 0.0, rep)
    if rep.n:
        bad(rep.errors[0]["message"])
    k = M.Sku(**row, abc="C", active=True, client_id=billing.owner(w.db, p.get("client")))
    check_sku(k)
    want = str(p.get("loc") or "").strip().lower()
    if want:
        l = next((l for l in w.locs.values() if l.code.lower() == want), None)
        if l is None or l.kind != k.kind or l.zone != k.zone or l.hazmat != k.hazmat:
            bad(f"{p['loc']} is not a pick location for this kind of product.")
        if w.db.scalar(select(M.Sku.id).where(M.Sku.face_id == l.id)):
            bad(f"{l.code} already belongs to another product.")
        k.face_id = l.id
    else:
        k.face_id = free_face(w, k)
    w.db.add(k)
    w.db.flush()
    return k


def _saved_sku(w: World, k: M.Sku) -> dict:
    fields = ("code", "name", "family", "kind", "zone", "hazmat", "abc", "supplier", "lines_day", "history", "pallet_in", *SKU_NUMBERS)
    return {**{f: getattr(k, f) for f in fields}, "face": w.locs[k.face_id].code if k.face_id else None, "client": w.clients.get(k.client_id)}


@router.post("/api/skus")
def add_sku(body: dict = Body(...)):
    """One product, with the fields of the Products sheet. Only a code and a name are needed."""
    cols = {c.key: c for c in X.SHEETS["Products"][1]}
    p: dict = {}
    for f, v in body.items():
        if f in cols and v not in (None, ""):
            try:
                p[f] = X._value(cols[f], v)
            except ValueError as e:
                bad(f"{cols[f].name}: {e}")
    if not p.get("code") or not p.get("name"):
        bad("Enter a code and a name.")
    X._complete([p], lambda _: None)
    with change("A product was added", plan=False) as w:
        if w.db.scalar(select(M.Sku.id).where(func.lower(M.Sku.code) == str(p["code"]).lower())):
            bad(f"There is a product with the code {p['code']} already.")
        if w.db.scalar(select(M.Kit.id).where(func.lower(M.Kit.code) == str(p["code"]).lower(), M.Kit.active.is_(True))):
            bad(f"{p['code']} is already the code of a kit.")
        k = new_sku(w, p)
        w.log("product", f"{k.name} ({k.code}) was added as a product.", "sku", k.id, who())
        remember(w.db, "skus", [_saved_sku(w, k)])
        out = {"id": k.id, "code": k.code, "name": k.name, "loc": w.locs[k.face_id].code if k.face_id else ""}
        w.db.flush()
        forget(w.st.company_id)
    return out


# ----------------------------------------------------------------------------- many at once
@router.post("/api/data/records")
async def import_records(request: Request, what: str = Query(..., pattern="^(products|customers)$"), filename: str = Query("", max_length=200), save: bool = Query(False)):
    """New and changed products or customers from a file. Without ``save``: what it would do."""
    from starlette.concurrency import run_in_threadpool

    from .data_api import _body

    return await run_in_threadpool(bring_in, await _body(request), filename, what, save)


def bring_in(data: bytes, filename: str, what: str, save: bool) -> dict:
    with LOCK:
        db = dbm.SessionLocal()
        try:
            rep = _apply(World(db), data, filename, what)
        finally:
            db.rollback()
            db.close()
    if rep.n or not save:
        return {**rep.out(), "saved": False}
    with change("", plan=False) as w:
        rep = _apply(w, data, filename, what)
        if rep.n:
            bad("The warehouse changed in the meantime. Check the file again.", 409)
        n = rep.summary
        w.log("product" if what == "products" else "customer", f"A file added {n['new']} {what} and changed {n['changed']}.", "", None, who())
        w.db.flush()
        forget(w.st.company_id)
        w.dirty(f"{what.capitalize()} came in from a file")
    return {**rep.out(), "saved": True}


def _apply(w: World, data: bytes, filename: str, what: str) -> X.Report:
    sheet, db = what.capitalize(), w.db
    got, rep = X.read_records(data, filename, sheet)
    rows = got.get(sheet) or []
    X._codes([r for r in rows if "code" in r], "code", sheet, "Product code" if what == "products" else "Customer code", rep)
    if rep.n:
        return rep
    out: list[dict] = []
    done: list = []
    if what == "customers":
        have = {c.code.lower(): c for c in w.customers.values()}
        taken, rs = set(have), routes(db)
        add, edit, saved = (lambda r: new_customer(db, r, rs, taken)), (lambda c, r: _customer(c, r, rs)), _saved
    else:
        have = {k.code.lower(): k for k in db.scalars(select(M.Sku))}
        X._complete([r for r in rows if str(r["code"]).lower() not in have], rep.notes.append)
        add, edit, saved = (lambda r: new_sku(w, r)), edit_sku_fields, (lambda k: _saved_sku(w, k))
        if any("on_hand" in r for r in rows):
            rep.notes.append("The quantities on hand in this file are not used. Stock changes by deliveries, picking, counts and corrections.")
    for r in rows:
        x = have.get(str(r["code"]).lower())
        try:
            if x is None:
                x, state = add(r), "new"
            else:
                was = saved(x)
                edit(x, r)
                state = "changed" if saved(x) != was else "same"
            out.append({"code": x.code, "name": x.name, "what": state})
            done.append(x)
        except HTTPException as e:
            rep.err(sheet, r["_row"], None, str(e.detail))
    order = ("new", "changed", "same")
    rep.summary = {**{k: sum(o["what"] == k for o in out) for k in order}, "rows": sorted(out, key=lambda o: order.index(o["what"]))[:500]}
    if not rep.n:
        remember(db, "skus" if what == "products" else "customers", [saved(x) for x in done])
    return rep
