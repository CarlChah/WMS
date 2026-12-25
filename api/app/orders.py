"""Orders: list, look at one, and change them. A new order is shown with what it does to the plan before it is booked."""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from wms_engine import batching as B
from wms_engine.layout import Pt

from . import address as A
from . import floor, kits, planner, records
from . import db as dbm
from . import models as M
from . import services as S
from .core import bad, change, iso, order_row, task_row, who
from .ops import ops
from .services import LOCK
from .workbook import own_address
from .world import World

router = APIRouter(tags=["orders"])
ACTIVE = ("open", "working", "packed", "loaded", "hold")


@router.get("/api/orders")
def list_orders(db: Session = Depends(dbm.get_db), status: str | None = None, q: str | None = None, channel: str | None = None, route: str | None = None, risk: str | None = None, limit: int = Query(100, le=1000),
                offset: int = 0, sort: str = "due"):
    now = S.sim(db).now
    sq = select(M.Order, M.Customer, M.Departure.route).join(M.Customer, M.Customer.id == M.Order.customer_id).outerjoin(M.Departure, M.Departure.id == M.Order.departure_id).where(M.Order.status != "future")
    if status == "active" or (not status and not q):
        sq = sq.where(M.Order.status.in_(ACTIVE))
    elif status and status != "all":
        sq = sq.where(M.Order.status == status)
    if channel:
        sq = sq.where(M.Customer.channel == channel)
    if route:
        sq = sq.where(M.Departure.route == route)
    if q:
        like = f"%{q.strip()}%"
        sq = sq.where(or_(M.Order.number.ilike(like), M.Customer.name.ilike(like), M.Order.ship_to.ilike(like), M.Order.ref.ilike(like)))
    if risk == "late":
        sq = sq.where(or_(M.Order.missed.is_(True), (M.Order.eta > M.Order.due) & M.Order.status.in_(("open", "working"))))
    elif risk == "short":
        sq = sq.where(or_(M.Order.short.is_(True), M.Order.id.in_(select(M.OrderLine.order_id).where(M.OrderLine.short > 0))))
    total = db.scalar(select(func.count()).select_from(sq.with_only_columns(M.Order.id).order_by(None).subquery())) or 0
    sq = sq.order_by(*{"newest": (M.Order.created.desc(), M.Order.id.desc()), "priority": (M.Order.priority.desc(), M.Order.due, M.Order.id)}.get(sort, (M.Order.due, M.Order.priority.desc(), M.Order.id)))
    rows = db.execute(sq.limit(limit).offset(offset)).all()
    ids = [o.id for o, _, _ in rows]
    agg = {i: (n, u, s) for i, n, u, s in db.execute(select(M.OrderLine.order_id, func.count(), func.sum(M.OrderLine.qty), func.sum(M.OrderLine.short)).where(M.OrderLine.order_id.in_(ids)).group_by(M.OrderLine.order_id))} if ids else {}
    counts = dict(db.execute(select(M.Order.status, func.count()).where(M.Order.status != "future").group_by(M.Order.status)).all())
    return {"total": total, "counts": counts, "orders": [order_row(o, c, now, *agg.get(o.id, (0, 0, 0)), route=r or "") for o, c, r in rows]}


@router.get("/api/orders/{oid}")
def get_order(oid: int, db: Session = Depends(dbm.get_db)):
    o = db.get(M.Order, oid)
    if o is None or o.status == "future":
        bad("No such order.", 404)
    now = S.sim(db).now
    cust, dep = db.get(M.Customer, o.customer_id), db.get(M.Departure, o.departure_id) if o.departure_id else None
    lines = list(db.scalars(select(M.OrderLine).where(M.OrderLine.order_id == oid).order_by(M.OrderLine.id)))
    skus = {s.id: s for s in db.scalars(select(M.Sku).where(M.Sku.id.in_([l.sku_id for l in lines])))}
    locs = {l.id: l.code for l in db.scalars(select(M.Location).where(M.Location.id.in_([s.face_id for s in skus.values() if s.face_id])))}
    whose = dict(db.execute(select(M.Client.id, M.Client.name)).all())
    names = dict(db.execute(select(M.Worker.id, M.Worker.name)).all())
    since = o.released_at or o.created
    ts = [t for t in db.scalars(select(M.Task).where(or_(M.Task.status.in_(("planned", "released", "active")), M.Task.end >= since)).order_by(M.Task.id)) if oid in (t.data or {}).get("orders", ()) and t.status != "cancelled"]
    return {**order_row(o, cust, now, len(lines), sum(l.qty for l in lines), sum(l.short for l in lines), dep.route if dep else ""), "promised": iso(o.promised), "released_at": iso(o.released_at), "picked_at": iso(o.picked_at),
            "packed_at": iso(o.packed_at), "address": A.lines(A.of(o, cust)), "place": A.of(o, cust), "kits": kits.shown(o, {s.id: s for s in db.scalars(select(M.Sku).where(M.Sku.id.in_({p["sku_id"] for k in o.kits or [] for p in k["parts"]})))}), "note": o.note, "ref": o.ref, "min_shelf_days": cust.min_shelf_days, "carrier": dep.carrier if dep else "", "boxes": o.cartons or [],
            "items": [{"id": l.id, "sku_id": l.sku_id, "sku": skus[l.sku_id].code, "name": skus[l.sku_id].name, "client": whose.get(skus[l.sku_id].client_id, ""), "kind": skus[l.sku_id].kind, "loc": locs.get(skus[l.sku_id].face_id, ""), "qty": l.qty, "picked": l.picked, "short": l.short, "pallet_qty": l.pallet_qty,
                       "face_qty": l.face_qty} for l in lines],
            "tasks": [task_row(t, names) for t in ts],
            "trucks": [{"id": d.id, "route": d.route, "leaves": iso(d.leaves)} for d in db.scalars(select(M.Departure).where(M.Departure.status == "open", M.Departure.route == (dep.route if dep else cust.route)).order_by(M.Departure.leaves).limit(6))],
            "events": [{"ts": iso(e.ts), "kind": e.kind, "message": e.message, "actor": e.actor} for e in db.scalars(select(M.Event).where(M.Event.entity == "order", M.Event.entity_id == oid).order_by(M.Event.id.desc()).limit(30))]}


# ----------------------------------------------------------------------------- a new order
def _read(w: World, body: dict) -> tuple[M.Customer, list[tuple], datetime | None, int | None, list[dict]]:
    cust = w.customers.get(int(body.get("customer_id") or 0))
    if cust is None:
        bad("Choose a customer.")
    lines: dict[int, int] = {}
    by_code = {s.code.lower(): s for s in w.skus.values()}
    sets, asked = kits.by_code(w.db), {}
    for l in body.get("lines") or []:
        kit = None if l.get("sku_id") else sets.get(str(l.get("sku") or "").strip().lower())
        if kit is not None:
            n = int(l.get("qty") or 0)
            if not 0 < n <= 10000:
                bad(f"Enter how many of {kit.name}.")
            kits.add(lines, asked, kit, n)
            continue
        s = w.skus.get(int(l["sku_id"])) if l.get("sku_id") else by_code.get(str(l.get("sku") or "").strip().lower())
        if s is None:
            bad(f"There is no product {l.get('sku') or l.get('sku_id')}.")
        q = int(l.get("qty") or 0)
        if not 0 < q <= 100000:
            bad(f"Enter how many of {s.name}.")
        lines[s.id] = lines.get(s.id, 0) + q
    if not lines:
        bad("Add at least one product.")
    if len(lines) > 300:
        bad("One order can have at most 300 lines.")
    due = datetime.fromisoformat(body["ship_by"]) if body.get("ship_by") else None
    if due and due <= w.now + timedelta(minutes=5):
        bad("The ship-by time is in the past.")
    pr = body.get("priority")
    return cust, [(w.skus[k], q) for k, q in lines.items()], due, max(1, min(3, int(pr))) if pr else None, list(asked.values())


def place(w: World, body: dict, source: str = "manual", ref: str = "") -> M.Order:
    cust, lines, due, pr, sets = _read(w, body)
    o = ops.add_order(w.db, cust, lines, created=w.now, due=due, priority=pr, ship_to=str(body.get("ship_to") or "")[:120], address=body.get("address"), kits=sets, source=source, status="open", ref=(ref or str(body.get("ref") or ""))[:60], note=str(body.get("note") or "")[:300])
    for d in w.db.scalars(select(M.Departure).where(M.Departure.status == "open")):
        w.departures.setdefault(d.id, d)
    ops.open_order(w, o)
    return o


def effect(w: World, o: M.Order, p: M.Plan, before: dict) -> dict:
    """What the plan does with one order, and what that costs compared with a trip of its own."""
    trips, extra, alone, alone_s = [], 0.0, 0.0, 0.0
    names = {x.id: x.name for x in w.workers.values()}
    for t in w.tasks.values():
        if o.id not in t.data.get("orders", ()):
            continue
        if t.kind in ("case", "each"):
            a, b = planner.ends(w, t)
            mine = [Pt(s["x"], s["y"], s["aisle"]) for s in t.data["stops"] if s["order_id"] == o.id]
            rest = [Pt(s["x"], s["y"], s["aisle"]) for s in t.data["stops"] if s["order_id"] != o.id]
            solo = B.feet(w.lay, mine, a, b)
            c = planner.cart(w, t.kind)
            plus = B.feet(w.lay, mine + rest, a, b) - (B.feet(w.lay, rest, a, b) if rest else 0.0)
            extra, alone = extra + plus, alone + solo
            alone_s += (solo - plus) / c.fps + (c.start_s + c.end_s if rest else 0.0)
            trips.append({**task_row(t, names), "others": len(t.data["orders"]) - 1, "under_way": t.status == "active", "stops": [{"loc": s["loc"], "sku": s["sku"], "name": s["name"], "qty": s["qty"]} for s in t.data["stops"] if s["order_id"] == o.id]})
        else:
            trips.append({**task_row(t, names), "others": 0, "under_way": t.status == "active", "stops": []})
    k = p.kpis
    dep = w.departures.get(o.departure_id)
    ls = w.lines[o.id]
    return {"number": o.number, "due": iso(o.due), "eta": iso(o.eta), "route": dep.route if dep else "", "on_time": bool(o.eta and o.eta <= o.due), "slack_min": round((o.due - o.eta).total_seconds() / 60) if o.eta else None, "tasks": trips,
            "extra_ft": round(extra), "alone_ft": round(alone), "saved_min": round(alone_s / 60, 1), "saved_usd": round(alone_s / 3600 * w.cfg.wage, 2),
            "short": [{"sku": w.skus[l.sku_id].code, "name": w.skus[l.sku_id].name, "short": l.short, "qty": l.qty} for l in ls if l.short],
            "late_before": before.get("late", 0), "late_after": k["late"], "finish_before": before.get("finish"), "finish_after": k["finish"], "changes": [c for c in p.changes if c.get("entity_id") == o.id and c.get("entity") == "order" or c["kind"] in ("late", "short", "stock")], "seconds": p.seconds, "orders": k["orders"]}


@router.post("/api/orders/preview")
def preview_order(body: dict = Body(...)):
    """Plan with the order in it, report what happens, and put everything back."""
    with LOCK:
        db = dbm.SessionLocal()
        try:
            w = World(db)
            before = planner.replan(w, "before", auto=True, baseline=False).kpis
            # the order is judged against a fresh plan, so only its own effect shows
            o = place(w, body)
            p = planner.replan(w, "preview", auto=False, baseline=False, focus=o.id)
            return effect(w, o, p, before)
        finally:
            db.rollback()
            db.close()


@router.post("/api/orders")
def create_order(body: dict = Body(...)):
    with LOCK, dbm.session_scope() as db:
        floor.catch_up(db)
        w = World(db)
        last = db.scalars(select(M.Plan).order_by(M.Plan.id.desc())).first()
        o = place(w, body)
        cust = w.customers[o.customer_id]
        w.log("order", f"{o.number} for {cust.name} was added: {len(w.lines[o.id])} line{'s' if len(w.lines[o.id]) != 1 else ''}, ships {o.due.strftime('%a %H:%M')}.", "order", o.id, who())
        p = planner.replan(w, f"{o.number} was added", auto=False, focus=o.id)
        ops.watch(w)
        out = effect(w, o, p, last.kpis if last else {})
        floor.settle_now(db, w)
        return {"id": o.id, **out}


MOST = 500  # orders in one file


def bring_in(rows: list[dict], rep, save: bool) -> dict:
    """Orders from a file, all planned together. Without ``save`` it reports what would happen and puts everything back."""
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(str(r["number"]), []).append(r)
    if len(groups) > MOST:
        rep.err("Orders", None, None, f"One file can bring in {MOST} orders at a time. This one has {len(groups):,}.")
        return rep.out()
    with LOCK:
        db = dbm.SessionLocal()
        try:
            floor.catch_up(db)
            w = World(db)
            names = {k.lower(): c for c in w.customers.values() for k in (c.name, c.code)}
            codes, sets = {s.code.lower(): s for s in w.skus.values()}, kits.by_code(db)
            nums = list(groups)
            known = {v for n in range(0, len(nums), 400) for a in db.execute(select(M.Order.number, M.Order.ref).where(or_(M.Order.number.in_(nums[n:n + 400]), M.Order.ref.in_(nums[n:n + 400])))) for v in a}
            routes_, taken, added = records.routes(db), {c.code.lower() for c in w.customers.values()}, []
            new, skipped = [], []
            for num, rs in groups.items():
                if num in known:
                    skipped.append(num)
                    continue
                first = rs[0]
                c = names.get(str(first["customer"]).strip().lower())
                if c is None:
                    c = records.new_customer(db, {"name": first["customer"], "channel": "online" if rep.shop else "store", **own_address(first)}, routes_, taken)
                    db.flush()
                    w.customers[c.id] = names[c.name.lower()] = c
                    added.append(c)
                lines: dict[int, int] = {}
                asked: dict[str, dict] = {}
                for r in rs:
                    k = codes.get(str(r["sku"]).strip().lower())
                    if kit := sets.get(str(r["sku"]).strip().lower()):
                        kits.add(lines, asked, kit, r["qty"])
                    elif k is None or not k.active:
                        rep.err("Orders", r["_row"], "Product code", f"There is no product {r['sku']}.")
                    else:
                        lines[k.id] = lines.get(k.id, 0) + r["qty"]
                    if str(r["customer"]).strip().lower() != str(first["customer"]).strip().lower():
                        rep.err("Orders", r["_row"], "Customer", f"Order {num} has another customer on row {first['_row']}.")
                due = next((r["ship_by"] for r in rs if r.get("ship_by")), None)
                if due and due.hour == due.minute == 0:  # only a day was given
                    due = due.replace(hour=17)
                if due and due <= w.now + timedelta(minutes=5):
                    rep.err("Orders", first["_row"], "Ship by", f"{due:%Y-%m-%d %H:%M} has passed.")
                new.append((num, c, lines, due, first, list(asked.values())))
            if rep.n:
                return rep.out()
            if skipped:
                rep.notes.append(f"{len(skipped)} order{'s are' if len(skipped) > 1 else ' is'} already here and left alone: {', '.join(skipped[:5])}{' and others' if len(skipped) > 5 else ''}.")
            if added:
                rep.notes.append(f"{len(added)} new customer{'s' if len(added) != 1 else ''}: {', '.join(c.name for c in added[:5])}{' and others' if len(added) > 5 else ''}. If one of these is a customer you have under another name, change the name in the file.")
            if not new:
                rep.notes.append("There is nothing new in this file.")
                rep.summary = {"orders": 0, "lines": 0}
                return rep.out()
            before = planner.replan(w, "before", auto=True, baseline=False).kpis
            made = []
            for num, c, lines, due, first, sets_ in new:
                try:
                    o = ops.add_order(db, c, [(w.skus[k], q) for k, q in lines.items()], created=w.now, number=num, due=due, priority=first.get("priority"), ship_to=str(first.get("ship_to") or "")[:120], address=first, kits=sets_, source="file", status="open", ref=num[:60])
                except ValueError as e:
                    rep.err("Orders", first["_row"], None, str(e))
                    continue
                made.append(o)
            if rep.n:
                return rep.out()
            for d in db.scalars(select(M.Departure).where(M.Departure.status == "open")):
                w.departures.setdefault(d.id, d)
            for o in made:
                ops.open_order(w, o)
            p = planner.replan(w, f"{len(made)} orders came in from a file", auto=False, baseline=save)
            ids = {o.id for o in made}
            late = [o for o in made if o.eta and o.eta > o.due]
            short = [o for o in made if any(l.short for l in w.lines[o.id])]
            trips = [t for t in w.tasks.values() if t.kind in ("case", "each") and ids & set(t.data.get("orders", ()))]
            rep.summary = {"orders": len(made), "lines": sum(len(w.lines[o.id]) for o in made), "units": sum(l.qty for o in made for l in w.lines[o.id]), "trips": len(trips), "shared": sum(1 for t in trips if set(t.data["orders"]) - ids),
                           "late": len(late), "short": len(short), "late_before": before["late"], "late_after": p.kpis["late"], "seconds": p.seconds,
                           "rows": [{"number": o.number, "customer": w.customers[o.customer_id].name, "due": iso(o.due), "eta": iso(o.eta), "late": o in late, "short": sum(l.short for l in w.lines[o.id]), **({"id": o.id} if save else {})} for o in made]}
            if save:
                records.remember(db, "customers", [records._saved(c) for c in added])
                w.log("order", f"{len(made)} orders came in from a file.", "", None, who())
                ops.watch(w)
                floor.settle_now(db, w)
                db.commit()
            return {**rep.out(), "saved": save}
        finally:
            db.rollback()
            db.close()


# ----------------------------------------------------------------------------- changing one
def pull(w: World, o: M.Order) -> None:
    """Take an order's work back from the floor. Refuses once somebody is picking it."""
    mine = [t for t in w.tasks.values() if o.id in t.data.get("orders", ())]
    if any(t.status == "active" for t in mine) or any(l.picked for l in w.lines[o.id]):
        bad(f"{o.number} is already being picked. Let it finish, then hold it at packing.", 409)
    for t in mine:
        if t.status == "planned" and t.kind not in ("pack",):
            continue  # thrown away by the next plan
        if t.kind in ("case", "each", "pack") and len(t.data["orders"]) > 1:
            t.data["orders"] = [i for i in t.data["orders"] if i != o.id]
            if t.kind != "pack":
                t.data["stops"] = [s for s in t.data["stops"] if s["order_id"] != o.id]
                a, b = planner.ends(w, t)
                c = planner.cart(w, t.kind)
                ft = B.feet(w.lay, [Pt(s["x"], s["y"], s["aisle"]) for s in t.data["stops"]], a, b)
                t.feet, t.lines, t.units = round(ft), len(t.data["stops"]), sum(s["qty"] for s in t.data["stops"])
                t.std_s = round(ft / c.fps + c.start_s + c.end_s + sum(s["sec"] for s in t.data["stops"]), 1)
            flag_modified(t, "data")
        else:
            t.status, t.end, t.why = "cancelled", w.now, f"{o.number} was taken off the floor."
            w.tasks.pop(t.id)
    for l in w.lines[o.id]:
        l.firm = l.face_qty = l.pallet_qty = 0
    o.released_at, o.eta = None, None
    if o.status == "working":
        o.status = "open"


def rush(w: World, o: M.Order) -> None:
    """To the front of the line: key-account weight in the plan, and its released work first."""
    o.priority = 3
    for t in w.tasks.values():
        if o.id in t.data.get("orders", ()):
            t.boost, t.priority = 1, 3
    w.log("rush", f"{o.number} goes to the front.", "order", o.id, who())


def move_truck(w: World, o: M.Order, dep_id: int | None = None) -> None:
    d = w.departures.get(dep_id) if dep_id else floor.next_departure(w, w.departures[o.departure_id].route if o.departure_id in w.departures else w.customers[o.customer_id].route, o.due)
    if d is None:
        bad("There is no later truck on this route yet.")
    o.departure_id, o.due = d.id, d.leaves
    for t in w.tasks.values():
        if t.kind == "load" and o.id in t.data.get("orders", ()):
            t.due = o.due
    w.clear_alerts("late", o.id, "Moved to another truck")
    w.clear_alerts("short", o.id, "Moved to another truck")
    w.log("truck", f"{o.number} moves to the {d.leaves.strftime('%a %H:%M')} {d.route} truck.", "order", o.id, who())


@router.post("/api/orders/{oid}/{action}")
def act(oid: int, action: str, body: dict = Body(default={})):
    """rush | priority | hold | resume | cancel | ship_short | truck | address"""
    with LOCK, dbm.session_scope() as db:
        floor.catch_up(db)
        w = World(db)
        o = w.orders.get(oid)
        if o is None:
            bad("This order is not open any more.", 404)
        why = ""
        if action == "rush":
            rush(w, o)
            why = f"{o.number} was rushed"
        elif action == "priority":
            o.priority = max(1, min(3, int(body.get("priority") or 1)))
            why = f"Priority of {o.number} changed"
            w.log("priority", f"{o.number} is now {('standard', 'preferred', 'key account')[o.priority - 1]} priority.", "order", oid, who())
        elif action == "hold":
            if o.status not in ("open", "working"):
                bad("Only an order that is not packed yet can be put on hold.")
            pull(w, o)
            o.status = "hold"
            why = f"{o.number} was put on hold"
            w.log("hold", why + ".", "order", oid, who())
        elif action == "resume":
            if o.status != "hold":
                bad("This order is not on hold.")
            o.status = "open"
            if o.due < w.now + timedelta(minutes=45):
                move_truck(w, o)
            why = f"{o.number} is off hold"
            w.log("hold", why + ".", "order", oid, who())
        elif action == "cancel":
            if o.status not in ("open", "working", "hold"):
                bad("A packed order cannot be cancelled here.")
            if o.status != "hold":
                pull(w, o)
            o.status = "cancelled"
            for l in w.lines.pop(oid, []):
                w.line.pop(l.id, None)
                l.short = 0
            w.orders.pop(oid)
            w.clear_alerts("late", oid, "Cancelled")
            w.clear_alerts("short", oid, "Cancelled")
            why = f"{o.number} was cancelled"
            w.log("cancel", why + ".", "order", oid, who())
        elif action == "ship_short":
            if not floor.ship_short(w, o, who()):
                bad("Nothing is short on this order.")
            why = f"{o.number} ships short"
        elif action == "truck":
            move_truck(w, o, int(body["departure_id"]) if body.get("departure_id") else None)
            why = f"{o.number} moved to another truck"
        elif action == "address":
            if o.tms_id:
                bad(f"{o.number} is booked as {o.tms_ref} to its old address. Cancel that booking in the TMS first.")
            o.address = A.other(body, w.customers[o.customer_id])
            o.ship_to = str(body.get("ship_to") or "").strip()[:120] or w.customers[o.customer_id].name
            w.log("order", f"{o.number} now goes to {', '.join([o.ship_to, *A.lines(A.of(o, w.customers[o.customer_id]))])}.", "order", oid, who())
            return {"ok": True}
        else:
            bad("Unknown action.", 404)
        p = planner.replan(w, why, auto=False, focus=oid)
        ops.watch(w)
        floor.settle_now(db, w)
        return {"ok": True, "why": why, "changes": p.changes, "kpis": p.kpis}


__all__ = ["router", "change", "place", "effect"]
