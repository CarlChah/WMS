"""Tasks, how and when to pick, receiving and shipping."""
from __future__ import annotations

import time
from collections import defaultdict
from datetime import datetime, timedelta

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from wms_engine import batching as B
from wms_engine.standards import pack_s, pallet_move_s, pick_case_s, pick_each_s

from . import db as dbm
from . import floor, planner
from . import models as M
from . import services as S
from .core import bad, change, iso, order_row, task_row, who
from .ops import ops
from .world import World, derived

router = APIRouter(tags=["work"])


# ----------------------------------------------------------------------------- tasks
@router.get("/api/tasks")
def tasks(db: Session = Depends(dbm.get_db), status: str = "open", kind: str | None = None, worker_id: int | None = None, q: str | None = None, limit: int = Query(200, le=1000)):
    names = dict(db.execute(select(M.Worker.id, M.Worker.name)).all())
    sq = select(M.Task)
    live = ("planned", "released", "active")
    sq = sq.where(M.Task.status.in_(live)) if status == "open" else sq.where(M.Task.status == status) if status != "all" else sq
    if kind:
        sq = sq.where(M.Task.kind == kind)
    if worker_id:
        sq = sq.where(M.Task.worker_id == worker_id)
    if q:
        sq = sq.where(or_(M.Task.number.ilike(f"%{q}%"), M.Task.why.ilike(f"%{q}%")))
    total = db.scalar(select(func.count()).select_from(sq.with_only_columns(M.Task.id).subquery())) or 0
    sq = sq.order_by(M.Task.end.desc(), M.Task.id.desc()) if status in ("done", "cancelled") else sq.order_by(M.Task.status, M.Task.boost.desc(), M.Task.plan_start.is_(None), M.Task.plan_start, M.Task.id)
    counts: dict[str, dict] = defaultdict(dict)
    for k, s, n in db.execute(select(M.Task.kind, M.Task.status, func.count()).where(M.Task.status.in_(live)).group_by(M.Task.kind, M.Task.status)):
        counts[k][s] = n
    return {"total": total, "counts": counts, "tasks": [task_row(t, names) for t in db.scalars(sq.limit(limit))]}


@router.get("/api/tasks/{tid}")
def one_task(tid: int, db: Session = Depends(dbm.get_db)):
    t = db.get(M.Task, tid)
    if t is None:
        bad("This task was replaced by a newer plan.", 404)
    names = dict(db.execute(select(M.Worker.id, M.Worker.name)).all())
    out = task_row(t, names, full=True)
    ids = (t.data or {}).get("orders") or []
    out["order_list"] = [{"id": o.id, "number": o.number, "due": iso(o.due), "status": o.status, "customer": c} for o, c in db.execute(select(M.Order, M.Customer.name).join(M.Customer, M.Customer.id == M.Order.customer_id).where(M.Order.id.in_(ids)).order_by(M.Order.due))]
    out["waits"] = [{"id": a.id, "number": a.number, "status": a.status, "kind": a.kind} for a in db.scalars(select(M.Task).where(M.Task.id.in_(t.after or [])))]
    out["able"] = [{"id": x.id, "name": x.name} for x in db.scalars(select(M.Worker).where(M.Worker.active.is_(True)).order_by(M.Worker.id)) if t.skill in x.skills]
    return out


def floor_done(w: World, t: M.Task, body: dict) -> None:
    """The office confirms work done from a printed list, by somebody without a phone."""
    if not w.live:
        bad("Work confirms itself here. In live mode the office can do it too.")
    if any(k in w.tasks for k in t.after):
        bad("Another task has to be finished first.")
    x = w.workers.get(int(body.get("worker_id") or t.worker_id or 0)) or next((x for x in w.workers.values() if t.skill in x.skills), None)
    if x is None:
        bad("Choose who did it.")
    if t.kind == "count":
        bad("Enter a count on the floor screen, where the quantities can be typed.")
    busy = (x.task_id, x.free_at) if x.task_id and x.task_id != t.id else None
    timed = t.status == "active"
    if not timed:
        floor.start_task(w, x, t)
        t.start = None  # nobody timed it, so the standard time stands in and the person's pace is left alone
    t.end = w.now
    floor.finish_task(w, t, x.name, {})
    t.start = t.start or w.now
    if busy:
        x.task_id, x.free_at = busy
    w.log("confirmed", f"{t.number} by {x.name} was confirmed by the office.", "task", t.id, who())


@router.post("/api/tasks/{tid}/{action}")
def task_action(tid: int, action: str, body: dict = Body(default={})):
    """assign | boost | cancel | location | back (off the person who has it) | done (the office confirms it, when running for real)"""
    with change() as w:
        t = w.tasks.get(tid)
        if t is None:
            bad("This task is finished, or a newer plan replaced it.", 404)
        if action == "assign":
            wid = body.get("worker_id")
            if t.status == "active":
                bad("Somebody is already doing this task.")
            if wid:
                x = w.workers.get(int(wid))
                if x is None:
                    bad("No such person.")
                if t.skill not in x.skills:
                    bad(f"{x.name} is not trained for this work.")
                planner.make_firm(w, t)
                t.worker_id, t.fixed = x.id, True
                w.log("assign", f"{t.number} was given to {x.name}.", "task", t.id, who())
            else:
                t.fixed = False
            w.dirty("Work was reassigned")
        elif action == "boost":
            t.boost = max(-1, min(1, int(body.get("boost", 1))))
            planner.make_firm(w, t)
            w.log("boost", f"{t.number} was moved {'up' if t.boost > 0 else 'down' if t.boost < 0 else 'back to its normal place'}.", "task", t.id, who())
            w.dirty("A task changed place")
        elif action == "back":
            if t.status != "active":
                bad("Nobody is doing this task.")
            ops.put_back(w, t)
            t.fixed = False
            w.log("skip", f"{t.number} was put back on the list.", "task", t.id, who())
            w.dirty("A task was put back")
        elif action == "done":
            floor_done(w, t, body)
        elif action == "cancel":
            if t.kind not in ("count", "move", "replen") or t.status == "active":
                bad("Only counts, moves and refills that have not started can be cancelled. For picking, hold or cancel the order.")
            t.status, t.end = "cancelled", w.now
            w.tasks.pop(t.id)
            w.dirty("A task was cancelled")
        elif action == "location":
            if t.kind != "putaway" or t.status == "active":
                bad("Only a pallet that is not on its way yet can go somewhere else.")
            l = w.locs.get(int(body.get("loc_id") or 0)) or w.locs.get(w.loc_id.get(str(body.get("loc") or "").strip().upper(), 0))
            if l is None or l.kind != "reserve":
                bad("Choose a reserve location.")
            if w.by_loc.get(l.id):
                bad(f"{l.code} is taken.")
            k = w.skus[t.data["sku_id"]]
            if l.zone != k.zone or l.hazmat != k.hazmat:
                bad(f"{k.name} may not be stored in {l.code}.")
            t.data = {**t.data, "to": l.code, "to_id": l.id, "chosen": True}
            flag_modified(t, "data")
            t.why = f"{who()} chose this location."
        else:
            bad("Unknown action.", 404)
        return {"ok": True}


# ----------------------------------------------------------------------------- how to pick, when to pick
def day_jobs(w: World, day) -> tuple[dict[str, list[B.Job]], int]:
    """The picking of all orders of one day, whatever has happened to them, as the comparison's test set."""
    a = datetime(day.year, day.month, day.day)
    os = {o.id: o for o in w.db.scalars(select(M.Order).where(M.Order.due >= a, M.Order.due < a + timedelta(days=1), M.Order.status.not_in(("future", "cancelled"))))}
    out: dict[str, list[B.Job]] = {"case": [], "each": []}
    lines: dict[int, list] = defaultdict(list)
    if os:
        for ln in w.db.scalars(select(M.OrderLine).join(M.Order, M.Order.id == M.OrderLine.order_id).where(M.Order.due >= a, M.Order.due < a + timedelta(days=1), M.Order.status.not_in(("future", "cancelled")))):
            lines[ln.order_id].append(ln)
    for o in os.values():
        st: dict[str, list] = {"case": [], "each": []}
        for ln in lines[o.id]:
            k = w.skus[ln.sku_id]
            q = ln.qty % k.per_pallet if k.kind == "case" else ln.qty
            if not k.face_id or q <= 0:
                continue
            l = w.locs[k.face_id]
            sec = pick_case_s(w.std, q, k.lb, l.height_in) if k.kind == "case" else pick_each_s(w.std, q, l.height_in)
            st[k.kind].append(B.Stop(l.pt, ln.id, l.id, sec, k.l_in * k.w_in * k.h_in / 1728 * q, k.lb * q))
        for kind, s in st.items():
            if s:
                out[kind].append(B.Job(o.id, s, (o.due - a).total_seconds(), o.priority))
    return out, len(os)


@router.get("/api/picking")
def picking(db: Session = Depends(dbm.get_db)):
    """The same day of orders picked in different ways: how far people walk and what it costs."""
    w = World(db)
    day = w.now.date()
    key = (w.st.company_id, "picking", day, w.cfg.each_orders, w.cfg.case_orders, w.cfg.jack_pallets, w.cfg.zones, w.cfg.spread_min, w.cfg.wage, hash(str((w.st.settings or {}).get("standards"))))
    at, rows = derived.get(key, (None, None))
    if at is None or w.now - at > timedelta(hours=1):  # it takes a second or two, and an hour of orders hardly changes it
        rows = None
    if rows:
        pass
    else:
        js, n = day_jobs(w, day)
        rows = {"orders": n, "kinds": {}}
        for kind in ("case", "each"):
            c = planner.cart(w, kind)
            start, end = w.places["case_start" if kind == "case" else "each_start"], w.places["wrap" if kind == "case" else "pack"]
            res, trips, was = [], [], None
            for m, pol, label, note in (("single", "sshape", "One order a trip, S-shape", "What a paper pick list does"), ("single", "best", "One order a trip, shortest path", "Better path, same number of trips"),
                                        ("batch", "sshape", "Batches, S-shape", "Orders share trips, simple path"), ("batch", "best", "Batches, shortest path", "Orders share trips, best path"),
                                        ("zone", "best", f"{w.cfg.zones} zones", "Each picker keeps to a few aisles and hands totes on")):
                trips = B.reroute(w.lay, trips, c, pol, start, end) if m == was else B.build(w.lay, js[kind], c, 0.0, m, pol, w.cfg.zones, start, end, w.cfg.spread_min * 60)
                was = m
                sec = sum(t.seconds for t in trips)
                res.append({"method": m, "route": pol, "label": label, "note": note, "trips": len(trips), "feet": round(sum(t.feet for t in trips)), "hours": round(sec / 3600, 1), "cost": round(sec / 3600 / (w.cfg.utilization / 100) * w.cfg.wage)})
            rows["kinds"][kind] = {"orders": len(js[kind]), "lines": sum(len(j.stops) for j in js[kind]), "rows": res}
        for k in [k for k in derived if k[:2] == key[:2]]:
            derived.pop(k)
        derived[key] = (w.now, rows)
    return {**rows, "now": {"case": w.cfg.pick_case, "each": w.cfg.pick_each, "route": w.cfg.route, "release": w.cfg.release, "ahead_min": w.cfg.ahead_min, "wave_min": w.cfg.wave_min, "each_orders": w.cfg.each_orders, "case_orders": w.cfg.case_orders}}


@router.get("/api/release")
def release_board(db: Session = Depends(dbm.get_db)):
    """When to pick: for every truck, how its picking is spread over what is done, on the floor and still flexible."""
    w = World(db)
    out = []
    for d in sorted(w.departures.values(), key=lambda d: d.leaves):
        os = [o for o in w.orders.values() if o.departure_id == d.id and o.status != "hold"]
        if not os or d.leaves > w.now + timedelta(hours=30):
            continue
        ids = {o.id for o in os}
        ts = [t for t in w.tasks.values() if t.kind in ("case", "each", "pallet") and ids & set(t.data.get("orders", ()))]
        ln = [l for o in os for l in w.lines[o.id]]
        need = sum(l.qty for l in ln) or 1
        starts = [t.plan_start or t.start for t in ts if t.plan_start or t.start]
        ends_ = [t.end or t.plan_end for t in ts if t.end or t.plan_end]
        out.append({"id": d.id, "route": d.route, "carrier": d.carrier, "kind": d.kind, "leaves": iso(d.leaves), "cutoff": iso(d.leaves - timedelta(minutes=35 if d.kind == "parcel" else w.cfg.load_min)), "orders": len(os), "lines": len(ln),
                    "picked": round(100 * sum(l.picked for l in ln) / need), "firm": round(100 * sum(max(0, l.firm - l.picked) for l in ln) / need), "short": round(100 * sum(l.short for l in ln) / need, 1),
                    "ready": sum(o.status in ("packed", "loaded") for o in os), "late": sum(1 for o in os if o.eta and o.eta > o.due and o.status in ("open", "working")), "waiting": sum(t.status == "planned" for t in ts), "trips": sum(t.kind != "pallet" for t in ts), "pallets": sum(t.kind == "pallet" for t in ts),
                    "start": iso(min(starts)) if starts else None, "finish": iso(max(ends_)) if ends_ else None, "slack_min": round((d.leaves - max(o.eta for o in os if o.eta)).total_seconds() / 60) if any(o.eta for o in os) else None})
    nxt = [task_row(t, {x.id: x.name for x in w.workers.values()}) for t in sorted((t for t in w.tasks.values() if t.status == "planned" and t.kind != "pack" and t.plan_start), key=lambda t: (t.plan_start, t.id))[:40]]
    return {"now": iso(w.now), "trucks": out, "next": nxt, "release": w.cfg.release, "ahead_min": w.cfg.ahead_min}


@router.post("/api/release")
def release_now(body: dict = Body(...)):
    """Hand picking to the floor now instead of at the planner's time: ``{departure_id}`` or ``{order_ids}``. Trips stay as planned."""
    with change() as w:
        ids = {int(i) for i in body.get("order_ids") or [] if str(i).isdigit()}
        if did := body.get("departure_id"):
            ids |= {o.id for o in w.orders.values() if o.departure_id == int(did)}
        if not ids:
            bad("Choose orders or a truck.")
        mine = [t for t in w.tasks.values() if t.kind in ("case", "each", "pallet") and ids & set(t.data.get("orders", ()))]
        todo = sorted((t for t in mine if t.status == "planned"), key=lambda t: (t.plan_start or w.now, t.id))
        if not todo:
            bad("Their picking is on the floor already." if mine else "There is nothing to pick for these orders right now. They are picked, wait for stock, or leave too far ahead to be planned.", 409)
        for t in todo:
            planner.make_firm(w, t)
        n = len({i for t in todo for i in t.data["orders"]})
        w.log("release", f"{len(todo)} trip{'s' if len(todo) != 1 else ''} with {n} order{'s' if n != 1 else ''} released by hand.", "", None, who())
        return {"trips": len(todo), "orders": n, "extra": n - len(ids & {i for t in todo for i in t.data["orders"]})}


# ----------------------------------------------------------------------------- receiving
def inbound_row(i: M.Inbound, now: datetime) -> dict:
    return {"id": i.id, "number": i.number, "supplier": i.supplier, "kind": i.kind, "status": i.status, "appt": iso(i.appt), "arrived": iso(i.arrived), "docked": iso(i.docked), "done": iso(i.done), "door_id": i.door_id, "pallets": i.pallets, "left": i.left, "lines": len(i.lines), "chilled": i.chilled,
            "wait_min": round(((i.docked or now) - i.arrived).total_seconds() / 60) if i.arrived else None, "late_min": max(0, round(((i.arrived or now) - i.appt).total_seconds() / 60)) if (i.arrived or i.appt < now) else 0}


@router.get("/api/inbound")
def inbound(db: Session = Depends(dbm.get_db)):
    """Trucks of today and the coming days with the door each should get, and the pallets waiting to be put away."""
    w = World(db)
    mid = datetime(w.now.year, w.now.month, w.now.day)
    berths = {b.truck: b for b in floor.dock_plan(w)}
    short: dict[int, int] = defaultdict(int)
    for l in w.line.values():
        if l.short:
            short[l.sku_id] += l.short
    rows = []
    for i in list(w.inbound.values()) + list(db.scalars(select(M.Inbound).where(M.Inbound.status == "received", M.Inbound.done >= mid))):
        r = inbound_row(i, w.now)
        b = berths.get(i.id)
        if b:
            r |= {"plan_door": b.door, "plan_start": iso(w.at(b.start)), "plan_end": iso(w.at(b.end))}
        r["helps"] = [{"sku": w.skus[l["sku_id"]].code, "name": w.skus[l["sku_id"]].name, "short": short[l["sku_id"]]} for l in i.lines if l["sku_id"] in short and i.status != "received"]
        rows.append(r)
    names = {x.id: x.name for x in w.workers.values()}
    put = []
    for t in sorted((t for t in w.tasks.values() if t.kind == "putaway"), key=lambda t: (t.status != "active", t.due or t.created)):
        put.append({**task_row(t, names), "sku_name": t.data.get("name"), "lpn": t.data.get("lpn"), "to": t.data.get("to"), "options": t.data.get("options") or []})
    done = db.execute(select(func.count(), func.avg(M.Task.actual_s)).where(M.Task.kind == "putaway", M.Task.status == "done", M.Task.end >= mid)).one()
    cross = db.scalar(select(func.count()).select_from(M.Task).where(M.Task.kind == "pallet", M.Task.status == "done", M.Task.end >= mid, M.Task.why.like("Just arrived%"))) or 0
    ontime = [i for i in rows if i["arrived"]]
    return {"trucks": sorted(rows, key=lambda r: r["appt"]), "putaway": put, "done_today": done[0], "cross_today": cross, "wait_avg": round(sum(r["wait_min"] or 0 for r in ontime) / len(ontime)) if ontime else None, "now": iso(w.now),
            "short": [{"sku": w.skus[k].code, "name": w.skus[k].name, "short": v} for k, v in sorted(short.items(), key=lambda t: -t[1])[:20]]}


@router.get("/api/inbound/{iid}")
def one_inbound(iid: int, db: Session = Depends(dbm.get_db)):
    i = db.get(M.Inbound, iid)
    if i is None:
        bad("No such delivery.", 404)
    skus = {s.id: s for s in db.scalars(select(M.Sku).where(M.Sku.id.in_([l["sku_id"] for l in i.lines])))}
    return {**inbound_row(i, S.sim(db).now), "items": [{**l, "sku": skus[l["sku_id"]].code, "name": skus[l["sku_id"]].name} for l in i.lines if l["sku_id"] in skus],
            "events": [{"ts": iso(e.ts), "message": e.message} for e in db.scalars(select(M.Event).where(M.Event.entity == "inbound", M.Event.entity_id == iid).order_by(M.Event.id))]}


def add_inbound(w: World, body: dict, source: str = "manual") -> M.Inbound:
    by_code = {s.code.lower(): s for s in w.skus.values()}
    lines = []
    for l in body.get("lines") or []:
        s = w.skus.get(int(l["sku_id"])) if l.get("sku_id") else by_code.get(str(l.get("sku") or "").strip().lower())
        if s is None:
            bad(f"There is no product {l.get('sku') or l.get('sku_id')}.")
        qty = int(l.get("qty") or int(l.get("pallets") or 0) * s.per_pallet)
        if not 0 < qty <= 200000:
            bad(f"Enter how many of {s.name} are coming.")
        n = -(-qty // s.per_pallet)
        full = qty // s.per_pallet
        if full:
            lines.append({"sku_id": s.id, "qty": full * s.per_pallet, "pallets": full, "lot": str(l.get("lot") or "")[:24], "expiry": l.get("expiry") or None})
        if n > full:
            lines.append({"sku_id": s.id, "qty": qty - full * s.per_pallet, "pallets": 1, "lot": str(l.get("lot") or "")[:24], "expiry": l.get("expiry") or None})
    if not lines:
        bad("Add at least one product.")
    kind = "return" if body.get("kind") == "return" else "po"
    if kind == "return":  # returned goods are looked at before they can be sold again
        lines = [{**l, "status": "hold"} for l in lines]
    appt = datetime.fromisoformat(body["appt"]) if body.get("appt") else w.now + timedelta(minutes=30)
    if appt < w.now - timedelta(minutes=1):
        bad("The appointment is in the past.")
    n = sum(l["pallets"] for l in lines)
    i = M.Inbound(number=str(body.get("number") or "")[:40] or S.next_number(w.st, "po", "RT" if kind == "return" else "PO", 40000), supplier=str(body.get("supplier") or w.skus[lines[0]["sku_id"]].supplier or "Supplier")[:80], kind=kind, appt=appt, arrives=appt, lines=lines, pallets=n,
                  left=n, chilled=any(w.skus[l["sku_id"]].zone == "chilled" for l in lines), source=source, status="due")
    w.db.add(i)
    w.db.flush()
    w.inbound[i.id] = i
    w.log("inbound", f"{i.number} from {i.supplier} is expected {appt.strftime('%a %H:%M')}: {n} pallets.", "inbound", i.id, who())
    return i


@router.post("/api/inbound")
def create_inbound(body: dict = Body(...)):
    with change("A delivery was added") as w:
        i = add_inbound(w, body)
        out = inbound_row(i, w.now)
    return out


@router.post("/api/inbound/{iid}/{action}")
def inbound_action(iid: int, action: str, body: dict = Body(default={})):
    """move (new appointment) | cancel | arrive"""
    with change("A delivery changed") as w:
        i = w.inbound.get(iid)
        if i is None or i.status not in ("due", "waiting"):
            bad("This delivery is already at a door.", 409)
        if action == "move":
            t = datetime.fromisoformat(str(body.get("appt")))
            if t < w.now:
                bad("The appointment is in the past.")
            i.appt, i.arrives = t, t
            w.log("inbound", f"{i.number} from {i.supplier} moved to {t.strftime('%a %H:%M')}.", "inbound", iid, who())
        elif action == "cancel":
            i.status = "cancelled"
            w.inbound.pop(iid)
            w.log("inbound", f"{i.number} from {i.supplier} was cancelled.", "inbound", iid, who())
        elif action == "arrive":
            if i.status == "waiting":
                bad("This truck is already at the gate.")
            i.arrives = w.now
            floor.arrive(w, i, who())
            floor.dock_trucks(w)
        else:
            bad("Unknown action.", 404)
    return {"ok": True}


# ----------------------------------------------------------------------------- shipping
@router.get("/api/shipping")
def shipping(db: Session = Depends(dbm.get_db)):
    now = S.sim(db).now
    mid = datetime(now.year, now.month, now.day)
    doors = {d.id: d.name for d in db.scalars(select(M.Door))}
    ds = list(db.scalars(select(M.Departure).where(M.Departure.leaves >= mid, M.Departure.leaves < mid + timedelta(days=2)).order_by(M.Departure.leaves)))
    stat: dict[int, dict] = defaultdict(lambda: defaultdict(int))
    late: dict[int, int] = defaultdict(int)
    pal: dict[int, int] = defaultdict(int)
    boxes = {"n": 0, "cost": 0.0, "fill": 0.0, "lb": 0.0, "billed": 0.0, "by": defaultdict(int)}
    for did, s, eta, due, missed, p, cartons, packed in db.execute(select(M.Order.departure_id, M.Order.status, M.Order.eta, M.Order.due, M.Order.missed, M.Order.pallets, M.Order.cartons, M.Order.packed_at).where(M.Order.departure_id.in_([d.id for d in ds]), M.Order.status != "future")):
        stat[did][s] += 1
        pal[did] += p
        if s in ("open", "working") and eta and eta > due:
            late[did] += 1
        if packed and packed >= mid:
            for c in cartons or []:
                boxes["n"] += 1
                boxes["cost"] += c["cost"]
                boxes["fill"] += c["fill"]
                boxes["lb"] += c["lb"]
                boxes["billed"] += c.get("billed_lb", c["lb"])
                boxes["by"][c["box"]] += 1
    out = []
    for d in ds:
        s = stat[d.id]
        n = sum(v for k, v in s.items() if k not in ("cancelled",))
        if d.leaves.date() > mid.date() and not n:
            continue
        out.append({"id": d.id, "route": d.route, "carrier": d.carrier, "kind": d.kind, "leaves": iso(d.leaves), "left_at": iso(d.left_at), "status": d.status, "door": doors.get(d.door_id, ""), "orders": n, "by": dict(s), "ready": s["packed"] + s["loaded"] + s["shipped"], "loaded": s["loaded"] + s["shipped"], "late": late[d.id],
                    "pallets": d.pallets or pal[d.id], "held_min": d.held_min, "tms_ref": d.tms_ref})
    b = boxes["n"] or 1
    return {"now": iso(now), "departures": out, "cartons": {"n": boxes["n"], "cost": round(boxes["cost"], 2), "fill": round(100 * boxes["fill"] / b), "lb": round(boxes["lb"]), "billed_lb": round(boxes["billed"]), "by": [{"box": k, "n": v} for k, v in sorted(boxes["by"].items(), key=lambda t: -t[1])]}}


@router.get("/api/departures/{did}")
def one_departure(did: int, db: Session = Depends(dbm.get_db)):
    d = db.get(M.Departure, did)
    if d is None:
        bad("No such truck.", 404)
    now = S.sim(db).now
    rows = db.execute(select(M.Order, M.Customer).join(M.Customer, M.Customer.id == M.Order.customer_id).where(M.Order.departure_id == did, M.Order.status.not_in(("future", "cancelled"))).order_by(M.Order.priority.desc(), M.Order.id)).all()
    agg = {i: (n, u, s) for i, n, u, s in db.execute(select(M.OrderLine.order_id, func.count(), func.sum(M.OrderLine.qty), func.sum(M.OrderLine.short)).join(M.Order, M.Order.id == M.OrderLine.order_id).where(M.Order.departure_id == did).group_by(M.OrderLine.order_id))}
    return {"id": d.id, "route": d.route, "carrier": d.carrier, "kind": d.kind, "leaves": iso(d.leaves), "status": d.status, "held_min": d.held_min, "tms_ref": d.tms_ref, "orders": [order_row(o, c, now, *agg.get(o.id, (0, 0, 0)), route=d.route) for o, c in rows]}


@router.post("/api/departures/{did}/{action}")
def departure_action(did: int, action: str, body: dict = Body(default={})):
    """hold (minutes) | time (a new departure time) | leave"""
    why = {"hold": "A truck was held", "time": "A truck's time changed", "leave": "A truck left"}.get(action)
    if why is None:
        bad("Unknown action.", 404)
    with change(why) as w:
        d = w.departures.get(did)
        if d is None:
            bad("This truck has left.", 404)
        if action in ("hold", "time"):
            if action == "hold":
                m = int(body.get("minutes") or 15)
                if not 1 <= m <= 240:
                    bad("Hold a truck for 1 to 240 minutes.")
                t = d.leaves + timedelta(minutes=m)
            else:
                t = datetime.fromisoformat(str(body.get("leaves")))
                if t <= w.now:
                    bad("The new time is in the past.")
            shift = t - d.leaves
            d.leaves = t
            for o in w.orders.values():
                if o.departure_id == did:
                    o.due = t
                    o.promised = o.promised if action == "hold" else o.promised + shift
            for x in w.tasks.values():
                if x.kind == "load" and x.due and x.data["orders"][0] in w.orders and w.orders[x.data["orders"][0]].departure_id == did:
                    x.due = t - timedelta(minutes=4)
            w.log("truck", f"The {d.route} truck now leaves at {t.strftime('%a %H:%M')}.", "departure", did, who())
        else:
            floor.depart(w, d)
    return {"ok": True}


# ----------------------------------------------------------------------------- how much work a unit is, for forecasts
def unit_hours(w: World) -> dict[int, dict[str, float]]:
    """Person-hours that one unit of each product causes, by kind of work, from the standards."""
    out = {}
    ft = 0.45 * (w.lay.back - w.lay.front) + 60
    for k in w.skus.values():
        per_line = max(1.0, k.units_day / k.lines_day) if k.lines_day else 3.0
        if k.kind == "case":
            h = {"case": (pick_case_s(w.std, per_line, k.lb, 40) + 0.35 * ft / w.std["jack_fps"]) / per_line, "lift": 2.0 * pallet_move_s(w.std, ft, 90, 0) / k.per_pallet, "dock": 100.0 / k.per_pallet}
        else:
            h = {"each": (pick_each_s(w.std, per_line, 40) + 0.3 * ft / w.std["walk_fps"]) / per_line, "pack": (pack_s(w.std, per_line * 1.9, 1) / 1.9) / per_line, "lift": pallet_move_s(w.std, 2 * ft, 90, 60) / max(k.per_case, k.face_max * 0.7), "dock": 80.0 / k.per_pallet}
        out[k.id] = {a: v / 3600 for a, v in h.items()}
    return out


__all__ = ["router", "add_inbound", "unit_hours", "time", "ops"]
