"""Client billing, for a warehouse that stores goods for other companies.

A client owns products. Every midnight ``close_day`` writes down what the warehouse did for each client that day and what it had
in storage, with the prices of that moment (``ClientDay``). An invoice adds up days that no invoice has yet, so a day can never be
billed twice or forgotten, and a later price change does not touch what was sent.

What counts, and when:

* storage: every place a client's goods are in at midnight, at a monthly price divided by the days of that month
* receiving: when a pallet is taken off a truck
* picking: when it is picked
* orders, boxes and pallets out: when the order ships. An order with goods of two clients counts once for each of them
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import address as A
from . import db as dbm
from . import models as M
from . import services as S
from .core import bad, change, iso, who, write
from .rates import BY_KEY, RATES, clean, spec
from .world import forget

router = APIRouter(tags=["billing"])
CLIENT = ("name", "contact", "email", "street", "city", "state", "zip", "terms_days", "tax_pct")


def cents(v) -> float:
    return float(Decimal(str(v)).quantize(Decimal("0.01"), ROUND_HALF_UP))


def times(qty: float, price: float) -> float:
    return cents(Decimal(str(qty)) * Decimal(str(price)))


def month_days(d: date) -> int:
    return calendar.monthrange(d.year, d.month)[1]


# ----------------------------------------------------------------------------- what happened
def share(n: int, weights: dict) -> dict:
    """Split ``n`` whole things by weight; the parts add up to ``n``."""
    tot = sum(weights.values())
    if not n or tot <= 0:
        return {}
    raw = {k: n * v / tot for k, v in weights.items()}
    out = {k: int(v) for k, v in raw.items()}
    for k in sorted(raw, key=lambda k: (out[k] - raw[k], str(k)))[: n - sum(out.values())]:
        out[k] += 1
    return out


def measure(db: Session, a: datetime, b: datetime) -> dict[int, dict]:
    """By client: ``{qty: {rate: amount}, labor, boxes}`` for the time from ``a`` to ``b``. Storage is what is there right now."""
    own = {k.id: k for k in db.execute(select(M.Sku.id, M.Sku.client_id, M.Sku.kind, M.Sku.zone, M.Sku.l_in, M.Sku.w_in, M.Sku.h_in))}
    of = {i: k.client_id for i, k in own.items()}
    cube = {i: k.l_in * k.w_in * k.h_in / 1728 for i, k in own.items()}
    qty: dict[int | None, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    # -- in storage: one place counts once, however many lots stand in it. On the dock every pallet is a place of its own
    places = set()
    for s in db.execute(select(M.Stock.id, M.Stock.sku_id, M.Stock.location_id, M.Stock.qty, M.Location.kind).join(M.Location, M.Location.id == M.Stock.location_id).where(M.Stock.qty > 0)):
        c = of.get(s.sku_id)
        if c is None:
            continue
        what = "store_shelf" if s.kind == "each" else "store_chilled" if own[s.sku_id].zone == "chilled" else "store_pallet"
        places.add((c, what, (s.location_id, s.id) if s.kind == "dock" else s.location_id))
        qty[c]["store_cuft"] += s.qty * cube[s.sku_id]
    for c, what, _ in places:
        qty[c][what] += 1
    # -- received and picked
    back = set(db.scalars(select(M.Inbound.number).where(M.Inbound.kind == "return")))
    trucks = set()
    for t in db.execute(select(M.Txn.kind, M.Txn.sku_id, M.Txn.qty, M.Txn.frm, M.Txn.to).where(M.Txn.kind.in_(("receive", "pick")), M.Txn.ts >= a, M.Txn.ts < b)):
        c = of.get(t.sku_id)
        if c is None:
            continue
        if t.kind == "pick":
            if t.to == "Stage":
                qty[c]["pallet_out"] += 1
            else:
                qty[c]["case" if own[t.sku_id].kind == "case" else "piece"] -= t.qty
        elif t.frm in back:
            qty[c]["return_unit"] += t.qty
        else:
            qty[c]["in_pallet"] += 1
            trucks.add((c, t.frm))
    for c, _ in trucks:
        qty[c]["in_truck"] += 1
    # -- shipped
    boxes_cost: dict[int | None, float] = defaultdict(float)
    gone = {o.id: o for o in db.execute(select(M.Order.id, M.Order.pallets, M.Order.cartons, M.Order.kits).where(M.Order.status == "shipped", M.Order.shipped_at >= a, M.Order.shipped_at < b))}
    size: dict[int, dict] = defaultdict(lambda: defaultdict(float))
    for l in db.execute(select(M.OrderLine.order_id, M.OrderLine.sku_id, M.OrderLine.picked).join(M.Order, M.Order.id == M.OrderLine.order_id).where(M.Order.status == "shipped", M.Order.shipped_at >= a, M.Order.shipped_at < b, M.OrderLine.picked > 0)):
        c = of.get(l.sku_id)
        size[l.order_id][c] += l.picked * cube[l.sku_id]
        if c is not None:
            qty[c]["line"] += 1
    for i, o in gone.items():
        for c in size[i]:
            if c is not None:
                qty[c]["order"] += 1
        for c, n in share(o.pallets, size[i]).items():
            if c is not None and n:
                qty[c]["ship_pallet"] += n
        for x in o.cartons or []:  # a box belongs to the client with most of the pieces in it
            units: dict[int | None, int] = defaultdict(int)
            for sid, n in (x.get("items") or {}).items():
                units[of.get(int(sid))] += n
            if units and (c := max(units, key=lambda c: (units[c], str(c)))) is not None:
                qty[c]["box"] += 1
                boxes_cost[c] += x.get("cost") or 0
        for k in o.kits or []:
            c = of.get(k["parts"][0]["sku_id"]) if k.get("parts") else None
            if c is not None:
                qty[c]["kit"] += k["qty"]
    labor = _labor(db, a, b, of, cube)
    out = {}
    for c in {*qty, *labor} - {None}:
        out[c] = {"qty": {k: round(v, 2) for k, v in qty[c].items() if v}, "labor": round(labor.get(c, 0.0), 2), "boxes": round(boxes_cost.get(c, 0.0), 2)}
    return out


def _labor(db: Session, a: datetime, b: datetime, of: dict, cube: dict) -> dict:
    """What the finished work cost, by whose goods it was for. A shared trip is split by the time at each stop."""
    cfg = S.cfg(db)
    rate = cfg.wage / 3600 / max(0.01, cfg.utilization / 100)
    tasks = db.execute(select(M.Task.kind, M.Task.actual_s, M.Task.data).where(M.Task.status == "done", M.Task.end >= a, M.Task.end < b, M.Task.kind != "count")).all()
    ids = {i for t in tasks if t.kind in ("pack", "load") for i in t.data.get("orders", ())}
    lines: dict[int, list] = defaultdict(list)
    if ids:
        for l in db.execute(select(M.OrderLine.order_id, M.OrderLine.sku_id, M.OrderLine.picked, M.Sku.kind).join(M.Sku, M.Sku.id == M.OrderLine.sku_id).join(M.Order, M.Order.id == M.OrderLine.order_id).where(
                M.OrderLine.picked > 0, M.OrderLine.order_id >= min(ids), M.OrderLine.order_id <= max(ids))):
            if l.order_id in ids:
                lines[l.order_id].append(l)
    out: dict[int | None, float] = defaultdict(float)
    for t in tasks:
        d, w = t.data or {}, defaultdict(float)
        if t.kind in ("case", "each"):
            for s in d.get("stops", ()):
                w[of.get(s["sku_id"])] += s.get("sec") or 1
        elif t.kind == "receive":
            for p in d.get("pallets", ()):
                w[of.get(p["sku_id"])] += 1
        elif t.kind in ("pack", "load"):
            for i in d.get("orders", ()):
                for l in lines[i]:
                    if t.kind == "load":
                        w[of.get(l.sku_id)] += l.picked * cube[l.sku_id]
                    elif l.kind == "each":
                        w[of.get(l.sku_id)] += l.picked
        elif t.kind == "move" and d.get("swap_id"):
            w[of.get(d["sku_id"])] += 1
            w[of.get(d["swap_id"])] += 1
        elif d.get("sku_id"):
            w[of.get(d["sku_id"])] += 1
        tot = sum(w.values())
        for c, v in w.items():
            out[c] += t.actual_s * rate * v / tot if tot else 0
    return out


def close_day(db: Session, day: date) -> None:
    """Write down one finished day for every client. Called at midnight, before anything of that day is cleared."""
    clients = list(db.scalars(select(M.Client).where(M.Client.active.is_(True))))
    if not clients:
        return
    db.flush()
    have = set(db.scalars(select(M.ClientDay.client_id).where(M.ClientDay.day == day)))
    a = datetime(day.year, day.month, day.day)
    got = measure(db, a, a + timedelta(days=1))
    for c in clients:
        if c.id not in have:
            g = got.get(c.id) or {"qty": {}, "labor": 0.0, "boxes": 0.0}
            db.add(M.ClientDay(client_id=c.id, day=day, qty={**g["qty"], "account": 1}, prices=dict(c.rates or {}), labor=g["labor"], boxes=g["boxes"]))


# ----------------------------------------------------------------------------- from days to money
def total(days: list, charges: list, tax_pct: float = 0.0) -> dict:
    """The lines of a bill. Days are anything with ``day, qty, prices``. The amount of every line is its quantity, as shown, times its price."""
    by: dict[tuple, list] = {}
    floor: dict[tuple, float] = defaultdict(float)  # the minimum is agreed per month, so a good month does not make up for a quiet one
    done: dict[tuple, float] = defaultdict(float)
    for d in sorted(days, key=lambda d: d.day):
        part = 1 / month_days(d.day)
        m = (d.day.year, d.day.month)
        floor[m] += float(d.prices.get("minimum") or 0) * part
        for k, q in d.qty.items():
            r = BY_KEY.get(k)
            price = float(d.prices.get(k) or 0)
            if k == "store_chilled" and not price:  # no price of its own: a pallet like any other
                k, price = "store_pallet", float(d.prices.get("store_pallet") or 0)
                r = BY_KEY[k]
            if r is None or not price or not q:
                continue
            row = by.setdefault((k, price), [0.0, 0.0, set()])
            row[0] += q * part if r.monthly else q
            row[1] += q
            row[2].add(d.day)
            done[m] += (q * part if r.monthly else q) * price
    lines = []
    for k, price in sorted(by, key=lambda x: (list(BY_KEY).index(x[0]), x[1])):
        r, (q, raw, on) = BY_KEY[k], by[k, price]
        q = round(q, 4 if r.monthly else 2)
        n = len(on)
        note = f"{raw / n:,.0f} on average over {n} day{'s' if n != 1 else ''}" if r.monthly and k != "account" else f"{n} day{'s' if n != 1 else ''}" if r.monthly else ""
        lines.append({"key": k, "label": r.label, "unit": r.unit, "qty": q, "price": price, "amount": times(q, price), "note": note})
    for c in sorted(charges, key=lambda c: (c.day, c.id or 0)):
        lines.append({"key": "extra", "label": c.text, "unit": c.unit, "qty": c.qty, "price": c.price, "amount": times(c.qty, c.price), "note": c.day.isoformat()})
    for c in charges:
        done[c.day.year, c.day.month] += max(0.0, times(c.qty, c.price))
    if len(floor) == 1:  # to the cent, as the lines show it
        done = {m: sum(l["amount"] for l in lines if l["amount"] > 0) for m in floor}
    up = cents(sum(max(0.0, v - done.get(m, 0.0)) for m, v in floor.items()))
    if up >= 0.01:
        lines.append({"key": "minimum", "label": "To reach the agreed minimum", "unit": "", "qty": 1, "price": up, "amount": up, "note": f"The minimum for this period is ${cents(sum(floor.values())):,.2f}"})
    sub = cents(sum(l["amount"] for l in lines))
    tax = cents(max(0.0, sub) * tax_pct / 100)
    return {"lines": lines, "subtotal": sub, "tax": tax, "total": cents(sub + tax)}


def build(db: Session, v: M.Invoice) -> None:
    """Work a draft out again from its days and charges."""
    c = db.get(M.Client, v.client_id)
    t = total(list(db.scalars(select(M.ClientDay).where(M.ClientDay.invoice_id == v.id))), list(db.scalars(select(M.Charge).where(M.Charge.invoice_id == v.id))), c.tax_pct)
    v.lines, v.subtotal, v.tax, v.total = t["lines"], t["subtotal"], t["tax"], t["total"]
    v.bill_to = {"name": c.name, "contact": c.contact, "email": c.email, "address": A.lines({f: getattr(c, f) for f in A.FIELDS}), "tax_pct": c.tax_pct, "terms_days": c.terms_days}
    v.due = v.made + timedelta(days=c.terms_days)


def make_invoice(db: Session, c: M.Client, start: date, end: date, made: date) -> M.Invoice | None:
    """Everything of one client in this period that no invoice has yet. None when there is nothing to bill."""
    days = list(db.scalars(select(M.ClientDay).where(M.ClientDay.client_id == c.id, M.ClientDay.invoice_id.is_(None), M.ClientDay.day >= start, M.ClientDay.day <= end)))
    extra = list(db.scalars(select(M.Charge).where(M.Charge.client_id == c.id, M.Charge.invoice_id.is_(None), M.Charge.day >= start, M.Charge.day <= end)))
    if not total(days, extra)["lines"]:
        return None
    on = [x.day for x in (*days, *extra)]
    v = M.Invoice(number=S.next_number(S.sim(db), "invoice", "INV-", 1000), client_id=c.id, start=min(on), end=max(on), made=made, due=made, status="draft", lines=[], bill_to={})
    db.add(v)
    db.flush()
    for x in (*days, *extra):
        x.invoice_id = v.id
    db.flush()
    build(db, v)
    return v


def load_history(db: Session, clients: dict[str, int], days: list[dict]) -> None:
    """The sample's months before its first morning: days to bill, and invoices for the oldest month."""
    if not days:
        return
    for d in days:
        db.add(M.ClientDay(client_id=clients[d["client"]], **{k: v for k, v in d.items() if k != "client"}))
    db.flush()
    first = min(d["day"] for d in days)
    end = first.replace(day=month_days(first))
    for n, cid in enumerate(sorted(clients.values())):
        v = make_invoice(db, db.get(M.Client, cid), first, end, end + timedelta(days=1))
        if v:
            v.status, v.sent_on = "sent", v.made
            if n != 1:  # one is still waiting for its money
                v.status, v.paid_on = "paid", v.due - timedelta(days=3 + n)
    db.flush()


# ----------------------------------------------------------------------------- clients
def find(db: Session, text) -> M.Client | None:
    """A client by code or name."""
    t = " ".join(str(text or "").split()).lower()
    return db.scalars(select(M.Client).where(or_(func.lower(M.Client.code) == t, func.lower(M.Client.name) == t)).order_by(M.Client.active.desc(), M.Client.id)).first() if t else None


def owner(db: Session, text) -> int | None:
    """The client a product is filed under: nothing means the warehouse's own goods."""
    if text in (None, "") or not str(text).strip():
        return None
    c = find(db, text)
    if c is None or not c.active:
        bad(f"There is no client {text}. Add the client on the Client billing screen first.")
    return c.id


def saved(c: M.Client) -> dict:
    return {"code": c.code, **{f: getattr(c, f) for f in CLIENT}, "rates": c.rates, "active": c.active}


def _fill(c: M.Client, d: dict) -> None:
    for f, n in (("name", 120), ("contact", 120), ("email", 254)):
        if f in d:
            setattr(c, f, " ".join(str(d[f] or "").split())[:n])
    if not c.name:
        bad("Enter a name.")
    a = A.clean(d)
    for f, n in (("street", 160), ("city", 80), ("state", 4), ("zip", 10)):
        if f in d:
            v = a.get(f, "")
            if f == "state" and len(v) > 4:
                bad("Use the short form of the state, like MA.")
            setattr(c, f, v[:n])
    for f, hi, label in (("terms_days", 180, "Days to pay"), ("tax_pct", 30, "Sales tax")):
        if d.get(f) not in (None, ""):
            try:
                v = float(d[f])
            except (TypeError, ValueError):
                bad(f"{label} is a number.")
            if not 0 <= v <= hi:
                bad(f"{label} is between 0 and {hi}.")
            setattr(c, f, int(v) if f == "terms_days" else v)
    if "rates" in d:
        c.rates = clean(d["rates"])


def _day(v, label: str) -> date:
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        bad(f"{label} is not a date.")


def _client(db: Session, cid: int) -> M.Client:
    c = db.get(M.Client, cid)
    if c is None:
        bad("No such client.", 404)
    return c


@router.get("/api/clients")
def client_names(db: Session = Depends(dbm.get_db)):
    """For lists to choose from."""
    return [{"id": c.id, "code": c.code, "name": c.name} for c in db.scalars(select(M.Client).where(M.Client.active.is_(True)).order_by(M.Client.name))]


@router.post("/api/clients")
def add_client(body: dict = Body(...)):
    from .records import remember

    with write() as db:
        codes = {x.lower() for x in db.scalars(select(M.Client.code))}
        code = " ".join(str(body.get("code") or "").split())[:20]
        n = len(codes) + 1
        while not code or (not body.get("code") and code.lower() in codes):
            code, n = f"CL{n:02d}", n + 1
        if code.lower() in codes:
            bad(f"There is a client with the code {code} already.")
        c = M.Client(code=code, name="", contact="", email="", street="", city="", state="", zip="", terms_days=30, tax_pct=0.0, rates={}, active=True, since=S.sim(db).now.date())
        _fill(c, body)
        if find(db, c.name):
            bad(f"There is a client called {c.name} already.")
        db.add(c)
        db.flush()
        S.log(db, S.sim(db).now, "client", f"{c.name} was added as a client.", "", None, who())
        remember(db, "clients", [saved(c)])
        return {"id": c.id, "code": c.code, "name": c.name}


@router.patch("/api/clients/{cid}")
def edit_client(cid: int, body: dict = Body(...)):
    """New prices count from today. With ``prices_from`` they also count for earlier days that are not on a sent invoice."""
    from .records import remember

    with write() as db:
        c = _client(db, cid)
        today = S.sim(db).now.date()
        before = dict(c.rates or {})
        name = " ".join(str(body.get("name") or c.name).split())
        twin = find(db, name)
        if twin is not None and twin.id != c.id:
            bad(f"There is a client called {name} already.")
        _fill(c, body)
        if body.get("active") is False and c.active:
            if db.scalar(select(func.count()).select_from(M.Stock).join(M.Sku, M.Sku.id == M.Stock.sku_id).where(M.Sku.client_id == cid, M.Stock.qty > 0)):
                bad(f"{c.name} still has goods here. Ship them, or give the products to somebody else first.", 409)
            c.active = False
        elif body.get("active") is True:
            c.active = True
        again = 0
        if c.rates != before:
            if body.get("prices_from"):
                since = _day(body["prices_from"], "The date the prices count from")
                fixed = select(M.Invoice.id).where(M.Invoice.status.in_(("sent", "paid")))
                for d in db.scalars(select(M.ClientDay).where(M.ClientDay.client_id == cid, M.ClientDay.day >= since, or_(M.ClientDay.invoice_id.is_(None), M.ClientDay.invoice_id.not_in(fixed)))):
                    d.prices = dict(c.rates)
                    again += 1
            what = ", ".join(BY_KEY[k].label.lower() for k in BY_KEY if c.rates.get(k) != before.get(k))
            S.log(db, S.sim(db).now, "client", f"Prices of {c.name} changed ({what}){f', from {since:%b} {since.day} on' if again else ''}.", "", None, who())
        db.flush()
        for v in db.scalars(select(M.Invoice).where(M.Invoice.client_id == cid, M.Invoice.status == "draft")):
            build(db, v)
        remember(db, "clients", [saved(c)])
        return {"ok": True, "days": again, "today": today.isoformat()}


@router.get("/api/clients/{cid}/products")
def client_products(cid: int, db: Session = Depends(dbm.get_db), q: str = "", mine: bool = False, limit: int = Query(200, le=5000)):
    """Products by code, name, family or supplier, with the client each belongs to."""
    _client(db, cid)
    names = dict(db.execute(select(M.Client.id, M.Client.name)).all())
    words = q.lower().split()
    rows = [k for k in db.execute(select(M.Sku.id, M.Sku.code, M.Sku.name, M.Sku.family, M.Sku.supplier, M.Sku.client_id).where(M.Sku.active.is_(True)).order_by(M.Sku.code)) if all(w in f"{k.code} {k.name} {k.family} {k.supplier}".lower() for w in words)
            and (not mine or k.client_id == cid)]
    return {"total": len(rows), "ids": [k.id for k in rows if (k.client_id == cid) == mine], "rows": [{"id": k.id, "code": k.code, "name": k.name, "family": k.family, "supplier": k.supplier, "client": names.get(k.client_id, ""), "mine": k.client_id == cid} for k in rows[:limit]]}


@router.post("/api/clients/{cid}/products")
def give_products(cid: int, body: dict = Body(...)):
    """``{sku_ids, remove?}``: these products belong to this client from today on, or no longer do."""
    from .records import _saved_sku, remember

    ids = {int(i) for i in body.get("sku_ids") or []}
    if not ids:
        bad("Choose the products.")
    with change("", plan=False) as w:
        c = _client(w.db, cid)
        if not c.active and not body.get("remove"):
            bad(f"{c.name} is not a client any more.")
        ks = [k for k in w.db.scalars(select(M.Sku)) if k.id in ids and (k.client_id == cid) == bool(body.get("remove"))]
        for k in ks:
            k.client_id = None if body.get("remove") else cid
        w.db.flush()
        remember(w.db, "skus", [_saved_sku(w, k) for k in ks])
        n = len(ks)
        w.log("client", f"{n} product{'s' if n != 1 else ''} {'no longer belong' if body.get('remove') else 'now belong'}{'s' if n == 1 and not body.get('remove') else ''} to {c.name}.", "", None, who())
        forget(w.st.company_id)
    return {"changed": n}


# ----------------------------------------------------------------------------- extra work and credits
@router.post("/api/clients/{cid}/charges")
def add_charge(cid: int, body: dict = Body(...)):
    """Work no price list covers, or a credit (a negative price): ``{text, qty, price, unit?, day?}``."""
    with write() as db:
        c = _client(db, cid)
        today = S.sim(db).now.date()
        text = " ".join(str(body.get("text") or "").split())[:200]
        if not text:
            bad("Say what it is for. The client reads this on the invoice.")
        try:
            q, p = round(float(body.get("qty") or 1), 2), round(float(body.get("price")), 4)
        except (TypeError, ValueError):
            bad("Enter a quantity and a price.")
        if not 0 < q <= 1e6 or not 0 < abs(p) <= 1e6:
            bad("Enter a quantity above 0 and a price.")
        day = _day(body["day"], "The day") if body.get("day") else today
        if day > today:
            bad("The day is in the future.")
        x = M.Charge(client_id=cid, day=day, text=text, qty=q, price=p, unit=str(body.get("unit") or "")[:20], actor=who())
        if body.get("invoice_id"):
            v = _invoice(db, int(body["invoice_id"]))
            if v.client_id != cid or v.status != "draft":
                bad("Only a draft can still get another line.", 409)
            x.invoice_id = v.id
        db.add(x)
        db.flush()
        if x.invoice_id:
            build(db, v)
        S.log(db, S.sim(db).now, "client", f"{'Credit' if p < 0 else 'Charge'} for {c.name}: {text}, ${abs(times(q, p)):,.2f}.", "", None, who())
        return {"id": x.id, "amount": times(q, p)}


@router.delete("/api/charges/{xid}")
def drop_charge(xid: int):
    with write() as db:
        x = db.get(M.Charge, xid)
        if x is None:
            bad("This charge is already gone.", 404)
        v = db.get(M.Invoice, x.invoice_id) if x.invoice_id else None
        if v is not None and v.status != "draft":
            bad(f"This is on {v.number}, which has been sent. Add a credit instead.", 409)
        db.delete(x)
        db.flush()
        if v is not None:
            build(db, v)
    return {"ok": True}


# ----------------------------------------------------------------------------- the screens
def _today(db: Session) -> tuple[date, dict[int, M.ClientDay]]:
    """Today so far, in the shape of a closed day. It is not saved."""
    now = S.sim(db).now
    got = measure(db, datetime(now.year, now.month, now.day), now + timedelta(seconds=1))
    out = {}
    for c in db.scalars(select(M.Client).where(M.Client.active.is_(True))):
        g = got.get(c.id) or {"qty": {}, "labor": 0.0, "boxes": 0.0}
        out[c.id] = M.ClientDay(client_id=c.id, day=now.date(), qty={**g["qty"], "account": 1}, prices=dict(c.rates or {}), labor=g["labor"], boxes=g["boxes"])
    return now.date(), out


def charge_row(x: M.Charge) -> dict:
    return {"id": x.id, "day": x.day.isoformat(), "text": x.text, "qty": x.qty, "unit": x.unit, "price": x.price, "amount": times(x.qty, x.price), "by": x.actor}


def invoice_row(v: M.Invoice, name: str, today: date) -> dict:
    late = v.status == "sent" and v.due < today
    return {"id": v.id, "number": v.number, "client_id": v.client_id, "client": name, "start": v.start.isoformat(), "end": v.end.isoformat(), "made": v.made.isoformat(), "due": v.due.isoformat(), "status": "overdue" if late else v.status,
            "days_late": (today - v.due).days if late else 0, "total": v.total, "sent_on": v.sent_on.isoformat() if v.sent_on else None, "paid_on": v.paid_on.isoformat() if v.paid_on else None}


@router.get("/api/billing")
def billing(db: Session = Depends(dbm.get_db)):
    """Every client: this month so far, what waits for an invoice, what is owed, and what the work cost."""
    today, now_ = _today(db)
    first = today.replace(day=1)
    ago = today - timedelta(days=30)
    clients = list(db.scalars(select(M.Client).order_by(M.Client.active.desc(), M.Client.name)))
    days: dict[int, list] = defaultdict(list)
    for d in db.scalars(select(M.ClientDay).where(or_(M.ClientDay.day >= min(first, ago), M.ClientDay.invoice_id.is_(None)))):
        days[d.client_id].append(d)
    extra: dict[int, list] = defaultdict(list)
    for x in db.scalars(select(M.Charge).where(or_(M.Charge.day >= min(first, ago), M.Charge.invoice_id.is_(None)))):
        extra[x.client_id].append(x)
    owed: dict[int, list] = defaultdict(list)
    for v in db.scalars(select(M.Invoice).where(M.Invoice.status == "sent")):
        owed[v.client_id].append(v)
    n = dict(db.execute(select(M.Sku.client_id, func.count()).where(M.Sku.active.is_(True), M.Sku.client_id.is_not(None)).group_by(M.Sku.client_id)).all())
    rows = []
    ready_to = first - timedelta(days=1)  # the end of last month
    ready = []
    for c in clients:
        t = [now_[c.id]] if c.id in now_ else []
        month = total([d for d in days[c.id] if d.day >= first] + t, [x for x in extra[c.id] if x.day >= first])
        old = [d for d in days[c.id] if d.invoice_id is None and d.day <= ready_to], [x for x in extra[c.id] if x.invoice_id is None and x.day <= ready_to]
        due = total(*old)["subtotal"]
        last = [d for d in days[c.id] if d.day >= ago]
        earned = total(last, [x for x in extra[c.id] if x.day >= ago and x.day < today])["subtotal"]
        cost = sum(d.labor + d.boxes for d in last)
        q = now_[c.id].qty if c.id in now_ else {}
        if due:
            ready.append((min(x.day for part in old for x in part), due))
        rows.append({"id": c.id, "code": c.code, "name": c.name, "active": c.active, "products": n.get(c.id, 0), "priced": any((c.rates or {}).values()), "pallets": int(q.get("store_pallet", 0) + q.get("store_chilled", 0)), "shelves": int(q.get("store_shelf", 0)),
                     "month": month["subtotal"], "to_bill": due, "owed": cents(sum(v.total for v in owed[c.id])), "overdue": cents(sum(v.total for v in owed[c.id] if v.due < today)),
                     "earned": earned, "cost": cents(cost), "left": cents(earned - cost), "left_pct": round(100 * (earned - cost) / earned) if earned > 0 else None})
    return {"today": today.isoformat(), "month_start": first.isoformat(), "rates": spec(), "clients": rows, "ready": {"n": len(ready), "total": cents(sum(v for _, v in ready)), "start": min(d for d, _ in ready).isoformat(), "end": ready_to.isoformat()} if ready else None,
            "own": db.scalar(select(func.count()).select_from(M.Sku).where(M.Sku.active.is_(True), M.Sku.client_id.is_(None))) or 0,
            "sums": {k: cents(sum(r[k] for r in rows)) for k in ("month", "to_bill", "owed", "overdue", "earned", "cost")}}


@router.get("/api/billing/{cid}")
def client_page(cid: int, db: Session = Depends(dbm.get_db)):
    c = _client(db, cid)
    today, now_ = _today(db)
    first = today.replace(day=1)
    ds = list(db.scalars(select(M.ClientDay).where(M.ClientDay.client_id == cid, M.ClientDay.day >= min(first, today - timedelta(days=30))).order_by(M.ClientDay.day)))
    xs = list(db.scalars(select(M.Charge).where(M.Charge.client_id == cid, or_(M.Charge.invoice_id.is_(None), M.Charge.day >= first)).order_by(M.Charge.day)))
    month = [d for d in ds if d.day >= first] + ([now_[cid]] if cid in now_ else [])
    # a single day shows its own work and storage, without lifting it to the minimum
    chart = [{"day": d.day.isoformat(), "billed": sum(l["amount"] for l in total([d], [])["lines"] if l["key"] != "minimum"), "cost": cents(d.labor + d.boxes)} for d in ds[-30:]]
    return {"id": c.id, "since": c.since.isoformat(), "address": A.lines({f: getattr(c, f) for f in A.FIELDS}), **saved(c), "today": today.isoformat(), "month_start": first.isoformat(), "spec": spec(),
            "month": total(month, [x for x in xs if x.day >= first], c.tax_pct), "days": chart, "charges": [charge_row(x) for x in xs if x.invoice_id is None],
            "products": db.scalar(select(func.count()).select_from(M.Sku).where(M.Sku.client_id == cid, M.Sku.active.is_(True))) or 0,
            "invoices": [invoice_row(v, c.name, today) for v in db.scalars(select(M.Invoice).where(M.Invoice.client_id == cid).order_by(M.Invoice.id.desc()).limit(36))]}


# ----------------------------------------------------------------------------- invoices
def _invoice(db: Session, vid: int) -> M.Invoice:
    v = db.get(M.Invoice, vid)
    if v is None:
        bad("No such invoice.", 404)
    return v


@router.get("/api/invoices")
def invoices(db: Session = Depends(dbm.get_db), status: str = "", client_id: int | None = None, limit: int = Query(200, le=2000)):
    today = S.sim(db).now.date()
    names = dict(db.execute(select(M.Client.id, M.Client.name)).all())
    sq = select(M.Invoice).order_by(M.Invoice.id.desc())
    if client_id:
        sq = sq.where(M.Invoice.client_id == client_id)
    if status == "overdue":
        sq = sq.where(M.Invoice.status == "sent", M.Invoice.due < today)
    elif status:
        sq = sq.where(M.Invoice.status == status)
    rows = [invoice_row(v, names.get(v.client_id, ""), today) for v in db.scalars(sq.limit(limit))]
    return {"today": today.isoformat(), "rows": rows, "total": db.scalar(select(func.count()).select_from(sq.order_by(None).subquery())) or 0}


@router.post("/api/invoices")
def make_invoices(body: dict = Body(...)):
    """``{start, end, client_ids?}``: a draft for every client with something in this period that is not on an invoice yet."""
    a, b = _day(body.get("start"), "The first day"), _day(body.get("end"), "The last day")
    with write() as db:
        today = S.sim(db).now.date()
        if a > b:
            bad("The first day is after the last day.")
        if b >= today:
            bad("Today is not over yet. An invoice can go up to yesterday.")
        only = {int(i) for i in body.get("client_ids") or []}
        out = []
        for c in db.scalars(select(M.Client).order_by(M.Client.name)):
            if not only or c.id in only:
                v = make_invoice(db, c, a, b, today)
                if v:
                    out.append(invoice_row(v, c.name, today))
        if not out:
            bad("There is nothing to bill in this period. Every day is on an invoice already, or no price is set.", 409)
        S.log(db, S.sim(db).now, "invoice", f"{len(out)} invoice{'s were' if len(out) != 1 else ' was'} made for {a:%b} {a.day} to {b:%b} {b.day}: ${sum(v['total'] for v in out):,.2f}.", "", None, who())
        return {"invoices": out}


def invoice_page(db: Session, v: M.Invoice) -> dict:
    today = S.sim(db).now.date()
    return {**invoice_row(v, v.bill_to.get("name", ""), today), "bill_to": v.bill_to, "lines": v.lines, "subtotal": v.subtotal, "tax": v.tax,
            "charges": [charge_row(x) for x in db.scalars(select(M.Charge).where(M.Charge.invoice_id == v.id).order_by(M.Charge.day))]}


@router.get("/api/invoices/{vid}")
def invoice(vid: int, db: Session = Depends(dbm.get_db)):
    return invoice_page(db, _invoice(db, vid))


@router.get("/api/invoices/{vid}/days.csv")
def invoice_days(vid: int, db: Session = Depends(dbm.get_db)):
    """Day by day what the invoice is made of, for a client who asks."""
    from .data_api import _csv

    v = _invoice(db, vid)
    rows = []
    for d in db.scalars(select(M.ClientDay).where(M.ClientDay.invoice_id == vid).order_by(M.ClientDay.day)):
        for r in RATES:
            q, price = d.qty.get(r.key), float(d.prices.get(r.key) or 0)
            if r.key == "store_chilled" and not price:
                price = float(d.prices.get("store_pallet") or 0)
            if q and price:
                rows.append({"day": d.day.isoformat(), "what": r.label, "quantity": q, "price": price, "per": f"{r.unit} a month" if r.monthly else r.unit, "amount": round(q * price / (month_days(d.day) if r.monthly else 1), 4)})
    rows += [{"day": x.day.isoformat(), "what": x.text, "quantity": x.qty, "price": x.price, "per": x.unit, "amount": times(x.qty, x.price)} for x in db.scalars(select(M.Charge).where(M.Charge.invoice_id == vid).order_by(M.Charge.day))]
    return _csv(rows, f"{v.number}-days.csv")


@router.post("/api/invoices/{vid}/{action}")
def invoice_action(vid: int, action: str, body: dict = Body(default={})):
    """send | pay ``{day?}`` | unpay | void. Nothing is mailed: ``send`` records that it went out and fixes its amounts."""
    with write() as db:
        v = _invoice(db, vid)
        today = S.sim(db).now.date()
        need = {"send": ("draft",), "pay": ("sent",), "unpay": ("paid",), "void": ("draft", "sent")}.get(action)
        if need is None:
            bad("Unknown action.", 404)
        if v.status not in need:
            bad(f"{v.number} is {v.status}, so this cannot be done.", 409)
        if action == "send":
            v.made = today
            build(db, v)
            v.status, v.sent_on, said = "sent", today, "was sent"
        elif action == "pay":
            day = _day(body["day"], "The day") if body.get("day") else today
            if day > today:
                bad("The day is in the future.")
            v.status, v.paid_on, said = "paid", day, "was paid"
        elif action == "unpay":
            v.status, v.paid_on, said = "sent", None, "is open again"
        else:
            for m in (M.ClientDay, M.Charge):
                for x in db.scalars(select(m).where(m.invoice_id == vid)):
                    x.invoice_id = None
            v.status, said = "void", "was voided. Its days can be billed again"
        S.log(db, S.sim(db).now, "invoice", f"{v.number} for {v.bill_to.get('name', '')}, ${v.total:,.2f}, {said}.", "", None, who())
        return {"ok": True, "status": v.status}
