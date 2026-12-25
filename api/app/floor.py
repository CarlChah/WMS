"""The floor: what happens when work is done, minute by minute.

The clock jumps from one event to the next: a task ends, an order comes in, a truck arrives or leaves, a shift starts.
Finished tasks change stock and orders in the database exactly as a scanner would, so every screen reads one truth
whether the work was simulated or confirmed by a person on the floor screen.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from wms_engine import dock as D
from wms_engine import putaway as P
from wms_engine.layout import Pt
from wms_engine.standards import pack_s, pallet_move_s, receive_s

from . import config
from . import models as M
from . import planner
from . import services as S
from .planner import clock, ends, make_firm, new_task
from .world import KIND, World

CHUNK = 6  # pallets one person unloads as one task
SILENT_MIN = 30  # past its planned end, somebody should ask about a task
REMIND_MIN = 10  # after a truck should have left, when running for real
TURN_MIN = 8  # minutes between two trucks at a door


def rng(w: World, *key) -> random.Random:
    return random.Random(f"{w.st.seed}|{'|'.join(map(str, key))}")


# ------------------------------------------------------------------------------- doing a task
def _path(w: World, t: M.Task, pace: float) -> float:
    """Work out where the person is at every moment of the task; sets ``path`` and each stop's ``at``. Returns seconds."""
    a, b = ends(w, t)
    frm = Pt(*t.data["origin"])
    path = [[0.0, frm.x, frm.y]]
    s, here = 0.0, frm

    def go(to: Pt, fps: float) -> None:
        nonlocal s, here
        F, B = w.lay.front, w.lay.back
        if here.aisle != to.aisle and abs(here.x - to.x) > 1:  # round the end of the aisle
            back = here.aisle and to.aisle and (B - here.y) + (B - to.y) < (here.y - F) + (to.y - F)
            y = B if back else F
            for x, yy in ((here.x, y), (to.x, y)):
                s += (abs(x - here.x) + abs(yy - here.y)) / fps / pace
                here = Pt(x, yy, 0)
                path.append([round(s, 1), round(x, 1), round(yy, 1)])
        s += (abs(to.x - here.x) + abs(to.y - here.y)) / fps / pace
        here = to
        path.append([round(s, 1), round(to.x, 1), round(to.y, 1)])

    def work(sec: float) -> None:
        nonlocal s
        s += sec / pace
        path.append([round(s, 1), round(here.x, 1), round(here.y, 1)])

    lift = t.skill == "lift"
    foot = w.std["truck_fps"] if lift else w.std["walk_fps"]
    go(a, foot)
    t.empty_ft = round(w.lay.dist(frm, a))
    if t.kind in ("case", "each"):
        c = planner.cart(w, t.kind)
        work(c.start_s)
        for st in t.data["stops"]:
            go(Pt(st["x"], st["y"], st["aisle"]), c.fps)
            work(st["sec"])
            st["at"] = round(s, 1)
        go(b, c.fps)
        work(c.end_s)
    elif a != b:
        handling = max(10.0, t.std_s - w.lay.dist(a, b) / foot)
        work(handling / 2)
        go(b, foot)
        work(handling / 2)
    else:
        work(t.std_s)
    t.data["path"] = path
    flag_modified(t, "data")
    return s


def retime(w: World, t: M.Task) -> None:
    """A trip under way got new stops: work out its times again."""
    x = w.workers[t.worker_id]
    sec = _path(w, t, t.data.get("speed", x.true_pace))
    t.end = max(w.now + timedelta(seconds=20), t.start + timedelta(seconds=round(sec)))
    x.free_at = t.end


def start_task(w: World, x: M.Worker, t: M.Task) -> None:
    make_firm(w, t)
    t.status, t.worker_id, t.start = "active", x.id, w.now
    if t.kind == "putaway":  # the best place is chosen now, with what is known now
        choose_spot(w, t)
    r = rng(w, t.number)
    t.data["origin"] = [x.x, x.y, x.aisle]
    pace = max(0.5, x.true_pace * min(1.3, max(0.7, r.gauss(1.0, 0.07))))
    t.data["speed"] = round(pace, 3)
    sec = _path(w, t, 1.0 if x.manual else pace)
    if x.manual:
        t.end = None
        t.plan_end = w.now + timedelta(seconds=round(sec))
    else:
        t.end = w.now + timedelta(seconds=max(15, round(sec)))
        a, b = w.break_of(x)
        if w.now < a < t.end and (t.end - a).total_seconds() > 600:
            t.end += b - a
    x.task_id, x.free_at = t.id, t.end
    for i in t.data.get("orders", ()):
        if t.kind in ("case", "each") and i in w.orders and w.orders[i].status == "open":
            w.orders[i].status = "working"


def finish_task(w: World, t: M.Task, actor: str = "", got: dict | None = None) -> None:
    """``got``: what a person confirmed on the floor screen, by line id; left out, the simulation decides."""
    x = w.workers.get(t.worker_id)
    who = actor or (x.name if x else "system")
    t.status, t.end = "done", t.end or w.now
    t.actual_s = (t.end - t.start).total_seconds() if t.start else t.std_s
    if x is not None:
        x.task_id, x.free_at = None, None
        e = ends(w, t)[1]
        x.x, x.y, x.aisle = e.x, e.y, e.aisle
        std = t.std_s + t.empty_ft / (w.std["truck_fps"] if t.skill == "lift" else w.std["walk_fps"])
        if t.actual_s > 60 and t.start and (w.live or not x.manual):
            brk = w.break_of(x)
            real = t.actual_s - (1800 if t.start < brk[0] < t.end and t.actual_s > 2400 else 0)
            x.pace = round(min(1.5, max(0.5, 0.94 * x.pace + 0.06 * std / max(30.0, real))), 3)
    t.data.pop("path", None)
    flag_modified(t, "data")
    w.tasks.pop(t.id, None)
    if w.live:
        w.clear_alerts("silent", t.id, "Done")
    DO[t.kind](w, t, who, got)


def _take(w: World, sku_id: int, loc_id: int, want: int, ref: str, who: str, to: str, got: int | None) -> int:
    """Take stock from a location, oldest first. Returns what was really there."""
    rows = sorted((s for s in w.by_loc[loc_id].values() if s.sku_id == sku_id and s.status == "available"), key=lambda s: (s.expiry or planner.A.FAR, s.received, s.id))
    have = sum(s.qty for s in rows)
    real = sum(s.real_qty if s.real_qty is not None else s.qty for s in rows) if got is None else got
    take = min(want, real, have)
    left = take
    for s in rows:
        k = min(left, s.qty)
        if k > 0:
            s.qty -= k
            if s.real_qty is not None:
                s.real_qty = max(0, s.real_qty - k)
            left -= k
            w.txn("pick", sku_id, -k, w.locs[loc_id].code, to, ref, who, s.lot)
            if s.qty <= 0 and not s.real_qty:
                w.drop(s)
    return take


def done_pick(w: World, t: M.Task, who: str, got: dict | None) -> None:
    touched: dict[int, int] = {}
    for st in t.data["stops"]:
        ln = w.line.get(st["line_id"])
        n = _take(w, st["sku_id"], st["loc_id"], st["qty"], st["order"], who, "Tote" if t.kind == "each" else "Pallet", None if got is None else int(got.get(str(ln.id if ln else 0), st["qty"])))
        st["picked"] = n
        touched[st["loc_id"]] = touched.get(st["loc_id"], 0) + 1
        if ln is None:
            continue
        ln.picked += n
        if n < st["qty"]:
            ln.firm -= st["qty"] - n
            found_short(w, st, n, who)
            w.dirty(f"Stock missing at {st['loc']}")
    flag_modified(t, "data")
    for l, n in touched.items():
        w.db.query(M.Location).filter(M.Location.id == l).update({M.Location.touches: M.Location.touches + n}, synchronize_session=False)
    if t.kind == "case":
        share = t.data["orders"]
        for i, oid in enumerate(share):
            if oid in w.orders:
                w.orders[oid].pallets += max(1, t.data.get("pallets", 1) // len(share)) if len(share) == 1 or i < t.data.get("pallets", 1) else 0
                settle(w, w.orders[oid])
    else:
        for p in w.tasks.values():
            if p.kind == "pack" and t.id in p.after and p.status == "planned":
                p.status, p.released_at = "released", w.now


def found_short(w: World, st: dict, n: int, who: str) -> None:
    w.log("short", f"{who} found {n} of {st['qty']} at {st['loc']} ({st['name']}). The location will be counted and the rest picked elsewhere.", "order", st["order_id"], who)
    w.db.query(M.Location).filter(M.Location.id == st["loc_id"]).update({M.Location.shorts: M.Location.shorts + 1}, synchronize_session=False)
    add_count(w, st["loc_id"], "A picker came up short here.", urgent=True)


def add_count(w: World, loc_id: int, why: str, urgent: bool = False) -> M.Task | None:
    if any(t.kind == "count" and t.data["loc_id"] == loc_id for t in w.tasks.values()):
        return None
    l = w.locs[loc_id]
    t = new_task(w, "count", status="released", released_at=w.now, due=w.now + timedelta(minutes=45) if urgent else None, std_s=w.std["count_loc"], lines=1, priority=2 if urgent else 1, why=why,
                 data={"loc_id": loc_id, "loc": l.code})
    w.db.flush()
    w.tasks[t.id] = t
    return t


def done_pallet(w: World, t: M.Task, who: str, got) -> None:
    s, ln = w.stock.get(t.data["stock_id"]), w.line.get(t.data["line_id"])
    n = min(s.qty, t.data["qty"]) if s and s.status == "available" else 0  # held in the meantime, for example in a recall: it stays
    if n:
        s.qty -= n
        w.txn("pick", s.sku_id, -n, t.data["from"], "Stage", w.orders[ln.order_id].number if ln else "", who, s.lot)
        if s.qty <= 0:
            w.drop(s)
    if ln:
        ln.picked += n
        ln.firm -= t.data["qty"] - n
        o = w.orders[ln.order_id]
        o.pallets += bool(n)
        settle(w, o)


def done_replen(w: World, t: M.Task, who: str, got) -> None:
    s = w.stock.get(t.data["stock_id"])
    if s is None or s.status != "available":
        return
    n = min(s.qty, t.data["qty"])
    old = next((k for k in w.by_loc[t.data["to_id"]].values() if k.sku_id == s.sku_id and k.lot == s.lot and k.status == "available"), None)
    if old:
        old.qty += n
        if old.real_qty is not None:
            old.real_qty += n
        s.qty -= n
    elif n == s.qty:
        w.shift(s, t.data["to_id"])
        n = 0
    else:
        k = M.Stock(lpn=S.next_number(w.st, "lpn", "P", 100000), sku_id=s.sku_id, location_id=t.data["to_id"], qty=n, lot=s.lot, expiry=s.expiry, received=s.received, status="available", note="")
        w.db.add(k)
        w.db.flush()
        w.track(k)
        s.qty -= n
    w.txn("replen", t.data["sku_id"], t.data["qty"], t.data["from"], t.data["to"], t.number, who)
    if s.qty <= 0:
        w.drop(s)


def done_putaway(w: World, t: M.Task, who: str, got) -> None:
    s = w.stock.get(t.data["stock_id"])
    if s:
        w.shift(s, t.data["to_id"])
        w.txn("putaway", s.sku_id, s.qty, t.data["from"], t.data["to"], s.lpn, who)


def done_receive(w: World, t: M.Task, who: str, got) -> None:
    i = w.inbound.get(t.data["inbound_id"])
    if i is None:
        return
    dockloc = dock_loc(w)
    off = []  # what differs from the paperwork
    for n, g in enumerate(t.data["pallets"]):
        k = w.skus[g["sku_id"]]
        real = (got or {}).get(str(n)) or {}
        qty, status = real.get("qty", g["qty"]), real.get("status") or g.get("status") or "available"
        if qty != g["qty"]:
            off.append(f"{qty} of {g['qty']} {k.name}")
        elif status == "damaged":
            off.append(f"{qty} {k.name} damaged")
        g |= {"qty": qty, "status": status}
        if qty <= 0:
            continue
        s = M.Stock(lpn=S.next_number(w.st, "lpn", "P", 100000), sku_id=k.id, location_id=dockloc.id, qty=g["qty"], lot=g.get("lot") or "", expiry=datetime.fromisoformat(g["expiry"]).date() if g.get("expiry") else None,
                    received=w.now, status=status, note="Damaged on arrival" if status == "damaged" else f"Returned: {i.number}, {i.supplier}"[:200] if i.kind == "return" else "")
        w.db.add(s)
        w.db.flush()
        w.track(s)
        w.txn("receive", k.id, g["qty"], i.number, "Dock", s.lpn, who)
        p = new_task(w, "putaway", status="released", released_at=w.now, due=w.now + timedelta(hours=2 if k.zone == "ambient" else 0.75), units=s.qty, lines=1, priority=2 if k.zone == "chilled" else 1,
                     data={"stock_id": s.id, "lpn": s.lpn, "sku_id": k.id, "sku": k.code, "name": k.name, "from": "Dock", "from_id": dockloc.id, "door_x": t.data.get("x")})
        w.db.flush()
        w.tasks[p.id] = p
        choose_spot(w, p)
    if off:
        w.alert("receipt", f"{i.number} from {i.supplier} is not as announced: {'; '.join(off[:4])}{' and more' if len(off) > 4 else ''}.", "inbound", i.id, "amber")
        w.log("receipt", f"{i.number}: {'; '.join(off)}.", "inbound", i.id, who)
    i.left -= len(t.data["pallets"])
    w.dirty(f"{len(t.data['pallets'])} pallet{'s' if len(t.data['pallets']) != 1 else ''} received from {i.supplier}")
    if i.left <= 0:
        i.status, i.done = "received", w.now
        w.inbound.pop(i.id)
        w.log("received", f"{i.number} from {i.supplier} is unloaded: {i.pallets} pallets, {round((w.now - i.arrived).total_seconds() / 60)} minutes after it arrived.", "inbound", i.id, who)
        dock_trucks(w)


def done_pack(w: World, t: M.Task, who: str, got) -> None:
    for oid in t.data["orders"]:
        if oid in w.orders:
            settle(w, w.orders[oid], packed_now=True)


def done_load(w: World, t: M.Task, who: str, got) -> None:
    o = w.orders.get(t.data["orders"][0])
    if o:
        o.status = "loaded"
        o.eta = w.now


def done_count(w: World, t: M.Task, who: str, got) -> None:
    loc = w.locs[t.data["loc_id"]]
    diff = 0
    for s in list(w.by_loc[loc.id].values()):
        real = s.real_qty if s.real_qty is not None else s.qty
        if got is not None and str(s.id) in got:
            real = int(got[str(s.id)])
        if real != s.qty:
            diff += real - s.qty
            w.txn("adjust", s.sku_id, real - s.qty, loc.code, loc.code, t.number, who)
            w.log("adjust", f"Count at {loc.code}: {real} {w.skus[s.sku_id].name} instead of {s.qty}.", "sku", s.sku_id, who)
            s.qty = real
            if real <= 0:
                w.drop(s)
        if s.id in w.stock:
            s.real_qty = None
    w.db.query(M.Location).filter(M.Location.id == loc.id).update({M.Location.last_count: w.now, M.Location.shorts: 0, M.Location.touches: 0}, synchronize_session=False)
    t.data = {**t.data, "diff": diff}
    if diff:
        w.dirty(f"Count corrected {loc.code}")


def done_move(w: World, t: M.Task, who: str, got) -> None:
    """Re-slot: the product and its stock go to the new pick location, and whatever was there comes back."""
    from .world import forget

    a, b, frm, to = t.data["sku_id"], t.data.get("swap_id"), t.data["from_id"], t.data["to_id"]
    for s in [s for s in w.by_loc[frm].values() if s.sku_id == a]:
        w.shift(s, to)
    if b:
        for s in [s for s in w.by_loc[to].values() if s.sku_id == b]:
            w.shift(s, frm)
    for k, l in ((a, to), (b, frm)):
        if k:
            w.db.query(M.Sku).filter(M.Sku.id == k).update({M.Sku.face_id: l}, synchronize_session=False)
            w.skus[k].face_id = l
    w.txn("move", a, t.units, t.data["from"], t.data["to"], t.number, who)
    forget(w.st.company_id)
    w.dirty("A product moved to a new pick location")


DO = {"case": done_pick, "each": done_pick, "pallet": done_pallet, "replen": done_replen, "putaway": done_putaway, "receive": done_receive, "pack": done_pack, "load": done_load, "count": done_count, "move": done_move}


# ------------------------------------------------------------------------------- orders
def settle(w: World, o: M.Order, packed_now: bool = False) -> None:
    """Move an order on when all its picking is done."""
    if o.status not in ("open", "working"):
        return
    lines = w.lines[o.id]
    if any(ln.picked < ln.qty - (ln.short if o.short else 0) for ln in lines) or not any(ln.picked for ln in lines):
        return
    o.picked_at = o.picked_at or w.now
    if any(t.kind == "pack" and o.id in t.data["orders"] for t in w.tasks.values()):
        return  # some of it is still at packing
    dep = w.departures.get(o.departure_id)
    from wms_engine.cartonize import cartonize

    pieces = [(ln.sku_id, ln.picked, (k.l_in, k.w_in, k.h_in), k.lb) for ln in lines if (k := w.skus[ln.sku_id]).kind == "each" and ln.picked]
    if pieces:
        o.cartons = [{"box": c.box.name, "cost": c.box.cost, "lb": round(c.weight, 1), "billed_lb": round(c.billed_lb, 1), "fill": round(c.fill, 2), "items": {str(k): v for k, v in c.items.items()}} for c in cartonize(pieces)]
        if dep is None or dep.kind != "parcel":
            o.pallets += -(-len(o.cartons) // 24)
    o.status, o.packed_at, o.eta = "packed", w.now, w.now
    if dep is not None and dep.kind == "parcel":
        return
    p = w.stage_pt(o)
    n = max(1, o.pallets)
    t = new_task(w, "load", status="released", released_at=w.now, due=o.due - timedelta(minutes=4), std_s=round(n * w.std["load"] + 2 * n * (p.y + 12) / w.std["truck_fps"], 1), feet=round(2 * n * (p.y + 12)), units=n, lines=1,
                 priority=o.priority, why=f"{n} pallet{'s' if n > 1 else ''} for {w.customers[o.customer_id].name} on the {clock(o.due)} truck.", data={"orders": [o.id], "order": o.number, "x": p.x})
    w.db.flush()
    w.tasks[t.id] = t


def next_departure(w: World, route: str, after: datetime) -> M.Departure | None:
    ds = [d for d in w.departures.values() if d.route == route and d.leaves > after]
    return min(ds, key=lambda d: d.leaves) if ds else None


def ship_short(w: World, o: M.Order, actor: str = "system") -> bool:
    """Stop waiting for stock that is not there and send what we have."""
    if not any(ln.short for ln in w.lines[o.id]):
        return False
    o.short = True
    n = sum(ln.short for ln in w.lines[o.id])
    w.log("ship_short", f"{o.number} ships without {n} unit{'s that are' if n != 1 else ' that is'} out of stock.", "order", o.id, actor)
    w.clear_alerts("short", o.id, "Shipped short")
    settle(w, o)
    return True


def depart(w: World, d: M.Departure) -> None:
    mine = [o for o in w.orders.values() if o.departure_id == d.id]
    late = []
    for o in mine:
        ready = o.status == "loaded" or (d.kind == "parcel" and o.status == "packed")
        if ready:
            o.status, o.shipped_at = "shipped", w.now
            o.short = any(ln.picked < ln.qty for ln in w.lines[o.id])
            d.pallets += 0 if d.kind == "parcel" else o.pallets
            w.orders.pop(o.id)
            w.clear_alerts("short", o.id)
            w.clear_alerts("late", o.id)
        elif o.status != "hold":
            late.append(o)
    d.status, d.left_at = "departed", w.now
    w.departures.pop(d.id)
    w.clear_alerts("left", d.id, "The truck left")
    gone = len(mine) - len(late)
    if mine:
        w.log("departed", f"The {d.route} truck left at {clock(w.now)} with {gone} order{'s' if gone != 1 else ''}{f', {len(late)} left behind' if late else ''}.", "departure", d.id)
    for o in late:
        nxt = next_departure(w, d.route, w.now)
        if nxt is None:
            continue
        first = not o.missed
        o.missed = True
        o.departure_id, o.due = nxt.id, nxt.leaves
        for t in w.tasks.values():
            if t.kind == "load" and o.id in t.data["orders"]:
                t.due = o.due
        if first:
            cust = w.customers[o.customer_id]
            why = "no stock" if any(ln.short for ln in w.lines[o.id]) else "not ready"
            w.log("missed", f"{o.number} for {cust.name} missed its {clock(w.now)} truck ({why}). It goes on the next one, {nxt.leaves.strftime('%a %H:%M')}.", "order", o.id)
    if late:
        w.dirty(f"{len(late)} order{'s' if len(late) != 1 else ''} moved to the next {d.route} truck")


# ------------------------------------------------------------------------------- receiving and storage
def dock_loc(w: World):
    return next(l for l in w.locs.values() if l.kind == "dock")


def dock_plan(w: World) -> list[D.Berth]:
    """Doors for every truck that is here or still due today."""
    reserve = [l.x for l in w.locs.values() if l.kind == "reserve"]
    mid = sum(reserve) / len(reserve) if reserve else 0
    cold = [l.x for l in w.locs.values() if l.kind == "reserve" and l.zone == "chilled"]
    short = {ln.sku_id for ln in w.line.values() if ln.short}
    trucks = []
    for i in w.inbound.values():
        if i.appt.date() != w.now.date() and i.status == "due":
            continue
        needed = sum(1 for l in i.lines if l["sku_id"] in short)
        trucks.append(D.Truck(i.id, w.sec(i.arrived or i.appt), receive_s(w.std, max(1, i.left), True) / 1.6, sum(cold) / len(cold) if i.chilled and cold else mid, i.pallets, 1.0 + 2.0 * min(3, needed) + (1.0 if i.chilled else 0), i.door_id, i.chilled))
    doors = [D.Door(d.id, d.x, 0.0, d.chilled) for d in w.doors.values() if d.kind == "in"]
    return D.assign(trucks, doors, 0.0, TURN_MIN * 60)


def dock_trucks(w: World) -> None:
    """Call waiting trucks to free doors, the most useful one first."""
    waiting = [i for i in w.inbound.values() if i.status == "waiting"]
    if not waiting:
        return
    taken = {i.door_id for i in w.inbound.values() if i.status == "unloading"}
    for b in sorted(dock_plan(w), key=lambda b: b.start):
        i = w.inbound.get(b.truck)
        if i is None or i.status != "waiting" or b.door in taken:
            continue
        taken.add(b.door)
        i.door_id, i.docked, i.status = b.door, w.now, "unloading"
        door = w.doors[b.door]
        pallets = [{"sku_id": l["sku_id"], "qty": l["qty"] // l["pallets"], "lot": l.get("lot"), "expiry": l.get("expiry"), "status": l.get("status")} for l in i.lines for _ in range(l["pallets"])]
        for n in range(0, len(pallets), CHUNK):
            part = pallets[n:n + CHUNK]
            t = new_task(w, "receive", status="released", released_at=w.now, due=w.now + timedelta(minutes=90), std_s=receive_s(w.std, len(part), n == 0), units=len(part), lines=len(part), priority=2 if i.chilled else 1,
                         why=f"{i.number} from {i.supplier} at door {door.name}: {len(part)} of {i.pallets} pallets.", data={"inbound_id": i.id, "number": i.number, "door_id": door.id, "door": door.name, "x": door.x, "pallets": part})
            w.db.flush()
            w.tasks[t.id] = t
        w.log("docked", f"{i.number} from {i.supplier} goes to door {door.name}.", "inbound", i.id)


def spots_for(w: World, s: M.Stock, keep: int = 5) -> tuple[list[P.Choice], P.Load, Pt | None]:
    k = w.skus[s.sku_id]
    taken = {l for l, rows in w.by_loc.items() if rows} | {t.data["to_id"] for t in w.tasks.values() if t.kind == "putaway" and t.status in ("released", "active") and t.data.get("to_id") and t.data["stock_id"] != s.id}
    ahead = sum(x.qty for x in w.by_sku[k.id].values() if x.id != s.id and w.usable(x) and (x.expiry or planner.A.FAR) <= (s.expiry or planner.A.FAR))
    load = P.Load(k.id, k.lb * s.qty, k.pallet_in, k.zone, k.hazmat, ahead / k.units_day if k.units_day > 0 else 60.0, {"A": 0.1, "B": 0.5}.get(k.abc, 0.9))
    spots = [P.Spot(l.id, l.pt, l.height_in if l.level > 1 else 0, l.zone, l.max_lb, l.clear_in, l.hazmat, l.level) for l in w.locs.values() if l.kind == "reserve" and not l.blocked and l.id not in taken]
    face = w.locs[k.face_id].pt if k.face_id else None
    return P.rank_spots(load, spots, dock_loc(w).pt, face, w.lay, w.std, w.cfg.wage, keep), load, face


def choose_spot(w: World, t: M.Task) -> None:
    """Decide where a pallet goes: the pick location when that is nearly empty, else the cheapest reserve location."""
    s = w.stock.get(t.data["stock_id"])
    if s is None:
        return
    k = w.skus[s.sku_id]
    dockloc = dock_loc(w)
    d = dict(t.data)
    face = w.locs.get(k.face_id) if k.face_id else None
    coming = any(x.kind == "replen" and x.data["sku_id"] == k.id for x in w.tasks.values())
    if face is not None and k.kind == "case" and not face.blocked and not coming and w.on_face(k.id) <= max(0, k.face_max - s.qty):
        older = any(x.id != s.id and w.locs[x.location_id].kind == "reserve" and w.usable(x) and (x.expiry or planner.A.FAR) < (s.expiry or planner.A.FAR) for x in w.by_sku[k.id].values())
        if not older:
            ft = w.lay.dist(dockloc.pt, face.pt)
            d |= {"to": face.code, "to_id": face.id, "options": []}
            t.data, t.feet, t.std_s = d, round(ft), round(pallet_move_s(w.std, ft, 0, 0), 1)
            t.why = "Its pick location has room, so it goes straight there and saves a trip to reserve and back."
            return
    best, _load, _face = spots_for(w, s, 4)
    if not best:
        d |= {"to": dockloc.code, "to_id": dockloc.id, "options": []}
        t.data, t.std_s = d, 60.0
        t.why = "No free reserve location fits this pallet. It stays on the dock."
        w.alert("full", f"No free reserve location for {k.name}. Free up space or use overflow storage.", "sku", k.id, "red")
        return
    c = best[0]
    l = w.locs[c.spot]
    d |= {"to": l.code, "to_id": l.id, "options": [{"loc": w.locs[o.spot].code, "loc_id": o.spot, "dollars": o.dollars, "why": o.reasons} for o in best]}
    t.data, t.feet = d, c.put_ft
    t.std_s = round(pallet_move_s(w.std, c.put_ft, 0, l.height_in if l.level > 1 else 0), 1)
    t.why = f"Cheapest place to store and fetch it again: {', '.join(c.reasons)}."


# ------------------------------------------------------------------------------- giving out work
def dispatch(w: World) -> bool:
    """Give everybody who is free their next task. Returns whether anybody started one."""
    any_ = False
    lifts = sum(1 for t in w.tasks.values() if t.status == "active" and t.skill == "lift")
    for x in w.workers.values():
        if x.task_id or not w.on_shift(x) or w.on_break(x):
            continue
        if w.live and not x.manual:  # for real, work goes only to people who have the floor screen open
            continue
        t = next_for(w, x, lifts < w.cfg.lift_trucks)
        if t is not None:
            start_task(w, x, t)
            lifts += t.skill == "lift"
            any_ = True
    return any_


def next_for(w: World, x: M.Worker, lift_ok: bool = True) -> M.Task | None:
    end = w.shift_of(x)[1]
    here = w.pt_of(x)
    skills = [s for s in x.skills if lift_ok or s != "lift"]

    def open_(t: M.Task) -> bool:
        if t.skill not in skills or (t.fixed and t.worker_id != x.id):
            return False
        if any(k in w.tasks for k in t.after):
            return False
        return w.now + timedelta(seconds=t.std_s) <= end + timedelta(minutes=12)

    ready = [t for t in w.tasks.values() if t.status == "released" and open_(t)]
    mine = [t for t in ready if t.worker_id == x.id]
    if mine:
        first = min(mine, key=lambda t: (not t.fixed, -t.boost, t.plan_start or w.now, t.id))
        if first.plan_start is None or first.plan_start <= w.now + timedelta(minutes=6):
            return first
    other = [t for t in ready if t.worker_id != x.id and (t.plan_start is None or t.worker_id is None or t.plan_start > w.now + timedelta(minutes=2) or w.workers.get(t.worker_id) is None or w.workers[t.worker_id].task_id)]
    pool = mine + other
    if pool:
        far = w.now + timedelta(days=9)
        return min(pool, key=lambda t: (-t.boost, skills.index(t.skill) > 1, (t.due or far) - timedelta(seconds=t.std_s) > w.now + timedelta(minutes=90), w.lay.dist(here, ends(w, t)[0]), t.id))
    # nothing on the floor: pull the next trip out of the plan rather than stand still
    if w.cfg.release == "stream":
        plan = [t for t in w.tasks.values() if t.status == "planned" and t.kind in ("case", "each", "pallet", "replen") and open_(t) and (t.due is None or t.due < w.now + timedelta(hours=10))]
        if plan:
            return min(plan, key=lambda t: (t.worker_id != x.id, t.due or datetime.max, t.id))
    return None


# ------------------------------------------------------------------------------- the clock
def _loop_event(w: World) -> datetime:
    """The next moment something happens."""
    now, day = w.now, w.now.date()
    mid = datetime(day.year, day.month, day.day)
    c = [mid + timedelta(days=1)]
    c += [t.end for t in w.tasks.values() if t.status == "active" and t.end]
    if w.future:
        c.append(w.future[0])
    if w.live:  # trucks come and go when somebody says so; the clock only reminds
        c += [v for t in w.tasks.values() if t.status == "active" and (v := overdue_at(t)) > now]
        c += [d.leaves + timedelta(minutes=REMIND_MIN) for d in w.departures.values() if d.leaves + timedelta(minutes=REMIND_MIN) > now]
    else:
        c += [i.arrives for i in w.inbound.values() if i.status == "due"]
        c += [d.leaves + timedelta(minutes=d.held_min) for d in w.departures.values()]
    if any(t.status in ("released", "planned") for t in w.tasks.values()):
        for x in w.workers.values():
            a, b = w.shift_of(x)
            c += [v for v in (a, *w.break_of(x)) if v > now]
    starts = [t.plan_start - timedelta(minutes=w.cfg.ahead_min) for t in w.tasks.values() if t.status == "planned" and t.kind != "pack" and t.plan_start]
    if starts:
        c.append(max(min(starts), now + timedelta(minutes=1)))
    if w.st.dirty and w.cfg.auto_replan:
        c.append(max(replan_at(w), now))
    elif w.cfg.auto_replan and starts:
        c.append(max(last_plan(w) + timedelta(minutes=max(30, pause(w))), now + timedelta(minutes=1)))
    return min(c)


def last_plan(w: World) -> datetime:
    v = w.st.counters.get("last_plan")
    return datetime.fromisoformat(v) if v else w.now - timedelta(days=1)


def quiet(w: World) -> bool:
    """Nobody is at work and nobody starts within the hour: the plan can wait."""
    soon = w.now + timedelta(minutes=60)
    return not any(x.off_on != w.now.date() and w.shift_of(x)[0] <= soon and w.shift_of(x)[1] > w.now for x in w.workers.values())


def pause(w: World) -> int:
    """Minutes between two plans."""
    return max(w.cfg.replan_min, 60) if quiet(w) else w.cfg.replan_min


def replan_at(w: World) -> datetime:
    return last_plan(w) + timedelta(minutes=pause(w))


def process(w: World) -> None:
    """Everything that happens at this moment."""
    from .ops import ops

    if w.st.counters.get("day") != w.now.date().isoformat():
        ops.new_day(w)
    if w.future and w.future[0] <= w.now:
        got = 0
        for o in w.db.scalars(select(M.Order).where(M.Order.status == "future", M.Order.created <= w.now).order_by(M.Order.created)):
            ops.open_order(w, o)
            got += 1
        w.future = [t for t in w.future if t > w.now]
        if got:
            w.dirty(f"{got} new order{'s' if got > 1 else ''}")
    for i in list(w.inbound.values()):
        if i.status == "due" and i.arrives <= w.now and not w.live:
            arrive(w, i)
    for t in sorted((t for t in w.tasks.values() if t.status == "active" and t.end and t.end <= w.now), key=lambda t: (t.end, t.id)):
        finish_task(w, t)
    dock_trucks(w)
    if w.live:
        ask_about(w)
    for d in sorted(w.departures.values(), key=lambda d: d.leaves):
        if w.live:
            remind(w, d)
        elif d.leaves + timedelta(minutes=d.held_min) <= w.now:
            if not hold_truck(w, d):
                depart(w, d)
    if w.cfg.auto_replan and ((w.st.dirty and replan_at(w) <= w.now) or last_plan(w) + timedelta(minutes=max(30, pause(w))) <= w.now):
        if w.orders or w.tasks:
            planner.replan(w, w.st.dirty or "Half-hourly check", auto=True, baseline=w.now.minute < 11)
            ops.watch(w)
    else:
        planner.release(w)
    dispatch(w)


def overdue_at(t: M.Task) -> datetime:
    """Running for real: when it is time to ask what happened to a task. A phone in a pocket is quiet too, so nothing is taken away by itself."""
    return (t.plan_end or t.start + timedelta(seconds=t.std_s)) + timedelta(minutes=SILENT_MIN)


def ask_about(w: World) -> None:
    for t in w.tasks.values():
        if t.status == "active" and overdue_at(t) <= w.now and t.worker_id in w.workers:
            x = w.workers[t.worker_id]
            w.alert("silent", f"{x.name} has not confirmed {t.number} ({KIND[t.kind].lower()}). It should have been done by {clock(t.plan_end or t.start)}.", "task", t.id, "amber", [
                {"key": "back", "label": "Put it back on the list", "effect": f"Somebody else can do it. {x.name} is signed off."}])


def sign_off(w: World, x: M.Worker) -> None:
    """Nobody confirms this person's work any more. The simulation carries on for them; for real, their task goes back on the list."""
    x.manual = False
    t = w.tasks.get(x.task_id) if x.task_id else None
    if t is None:
        return
    if w.live:
        from .ops import ops

        ops.put_back(w, t)
    else:
        if t.data.get("path"):
            retime(w, t)
        t.end = max(w.now + timedelta(seconds=30), t.end or w.now)
        x.free_at = t.end


def arrive(w: World, i: M.Inbound, actor: str = "system") -> None:
    i.status, i.arrived = "waiting", w.now
    late = round((w.now - i.appt).total_seconds() / 60)
    w.log("arrived", f"{i.number} from {i.supplier} is at the gate{f', {late} minutes late' if late > 15 else ''}.", "inbound", i.id, actor)


def remind(w: World, d: M.Departure) -> None:
    """Running for real, a truck leaves when somebody says it did. Ask, once it should be gone."""
    if d.leaves + timedelta(minutes=REMIND_MIN) > w.now:
        return
    if any(o.departure_id == d.id for o in w.orders.values()):
        w.alert("left", f"The {clock(d.leaves)} {d.route} truck should have left. Has it?", "departure", d.id, "amber", [
            {"key": "left", "label": "It has left", "effect": "Loaded orders count as shipped. The rest go on the next truck."}])
    else:
        d.status, d.left_at = "departed", d.leaves
        w.departures.pop(d.id)


def hold_truck(w: World, d: M.Departure) -> bool:
    """On autopilot, wait a few minutes when that saves orders that are nearly on board."""
    if not w.cfg.autopilot or d.held_min or d.kind == "parcel":
        return False
    near = [o for o in w.orders.values() if o.departure_id == d.id and o.status == "packed"]
    if not near:
        return False
    d.held_min = 12
    w.log("held", f"{d.route} truck waits up to 12 minutes for {len(near)} order{'s' if len(near) > 1 else ''} at the door.", "departure", d.id)
    for t in w.tasks.values():
        if t.kind == "load" and t.status == "released" and t.data["orders"][0] in {o.id for o in near}:
            t.boost = 1
    return True


def advance(db: Session, minutes: float, w: World | None = None) -> World | None:
    st = S.sim(db)
    target = st.now + timedelta(minutes=minutes)
    if st.next_event is not None and st.next_event > target and not st.dirty:
        st.now = target
        return None
    w = w or World(db)
    w.future = future_times(db)
    guard = 0
    while guard < 20000:
        guard += 1
        nxt = max(w.now, _loop_event(w))
        if nxt > target:
            break
        w.now = w.st.now = nxt
        process(w)
        if _loop_event(w) <= w.now:  # nothing moved this event on: step past it
            w.now = w.st.now = w.now + timedelta(seconds=30)
            if w.now > target:
                break
    w.now = max(w.now, target)
    st.now = w.now
    st.next_event = _loop_event(w)
    db.flush()
    return w


def catch_up(db: Session) -> None:
    """Running for real: bring the warehouse to the time it is now. Whoever changes something calls this first, so nothing is written with an old time."""
    st = S.sim(db)
    real = S.live(st)
    if real:
        behind = (S.wall(real["tz"]) - st.now).total_seconds() / 60
        if behind > 0:  # below zero for an hour when summer time ends
            advance(db, behind)


def future_times(db: Session) -> list[datetime]:
    return sorted(db.scalars(select(M.Order.created).where(M.Order.status == "future")))


def settle_now(db: Session, w: World) -> None:
    """After somebody changed something: let free people start, and find the next event again."""
    w.future = future_times(db)
    dispatch(w)
    w.st.next_event = _loop_event(w)
    db.flush()
