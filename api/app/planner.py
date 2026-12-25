"""The planner: turns everything that is open right now into one plan for the floor.

One run answers, in this order:

    which stock fills which order        wms_engine.allocation
    which orders share a pick trip       wms_engine.batching
    what must be refilled first          here
    who does what, and when              wms_engine.schedule
    what goes to the floor now           here: only work that starts soon, so the rest can still change

Tasks that were released or started are commitments. They are planned around, never undone, though a new order may join
a trip that has room when the detour is small. Everything still ``planned`` is thrown away and worked out again, which is
what makes the plan best for all orders together and not just for the newest one.
"""
from __future__ import annotations

import time
from collections import defaultdict
from datetime import timedelta

from sqlalchemy.orm.attributes import flag_modified

from wms_engine import allocation as A
from wms_engine import batching as B
from wms_engine import schedule as Q
from wms_engine.layout import Pt
from wms_engine.standards import pack_s, pallet_move_s, pick_case_s, pick_each_s

from . import config
from . import models as M
from . import services as S
from .world import SKILL, World

MIN = 60.0
AHEAD_H = 16  # orders due later than this are left for later: more will join them


class Draft:
    """A plan being made: the tasks, before they are written down."""

    def __init__(self) -> None:
        self.trips: list[tuple[str, B.Trip]] = []


def pack_why(trip: M.Task) -> str:
    n = len(trip.data["orders"])
    return f"Packs the {n} orders of trip {trip.number}." if n != 1 else f"Packs the order of trip {trip.number}."


def pack_time(w: World, units: float, orders: list[int]) -> float:
    """Seconds at the packing table, putting kits together included."""
    n = sum(k["qty"] for i in orders if i in w.orders for k in w.orders[i].kits or [])
    return pack_s(w.std, units, len(orders)) + n * w.std["pack_kit"]


def cart(w: World, kind: str) -> B.Cart:
    c, s = w.cfg, w.std
    if kind == "case":
        return B.Cart(totes=c.case_orders, cube=62.0 * c.jack_pallets, lb=2000.0 * c.jack_pallets, start_s=s["trip_case"], end_s=s["wrap_drop"], fps=s["jack_fps"])
    return B.Cart(totes=c.each_orders, cube=36.0, lb=450.0, start_s=s["trip_each"], end_s=0.0, fps=s["walk_fps"])


def pick_due(w: World, o: M.Order, kind: str) -> float:
    """Seconds from now by which picking has to be finished for the order to catch its truck."""
    d = w.departures.get(o.departure_id)
    lead = 35.0 if d is not None and d.kind == "parcel" else float(w.cfg.load_min)
    return w.sec(o.due) - lead * MIN


def allocate(w: World) -> dict[int, A.Fill]:
    """Give the stock out again to every line that is not on the floor yet, most urgent orders first."""
    whole_ok = {}
    promised: set[int] = set()
    face_taken: dict[int, int] = defaultdict(int)
    for t in w.tasks.values():
        if t.status == "planned":
            continue
        if t.kind == "pallet":
            promised.add(t.data["stock_id"])
        elif t.kind == "replen" or (t.kind == "putaway" and t.status == "active"):
            whole_ok[t.data["stock_id"]] = False
        elif t.kind in ("case", "each"):
            for s in t.data["stops"]:
                face_taken[s["sku_id"]] += s["qty"]
    pool = []
    for s in w.stock.values():
        if s.id in promised or not w.usable(s):
            continue
        l = w.locs[s.location_id]
        full = s.qty >= w.skus[s.sku_id].per_pallet and l.kind in ("reserve", "dock") and (l.kind != "dock" or w.cfg.crossdock)
        pool.append(A.Pallet(s.id, s.sku_id, s.qty, s.received.timestamp(), s.expiry, face=not (full and whole_ok.get(s.id, True)), usable=True))
    needs, today = [], w.now.date()
    for o in w.orders.values():
        if o.status not in ("open", "working"):
            continue
        cust = w.customers[o.customer_id]
        for ln in w.lines[o.id]:
            q = w.left_to_plan(ln)
            if q > 0:
                keep = today + timedelta(days=cust.min_shelf_days) if cust.min_shelf_days and w.skus[ln.sku_id].shelf_days else None
                needs.append(A.Need(ln.id, o.id, ln.sku_id, q, o.priority, w.sec(o.due), keep))
            else:
                ln.short = 0
    fills = A.allocate(needs, pool, {k: s.per_pallet for k, s in w.skus.items() if s.kind == "case"}, face_taken)
    out = {}
    for f in fills:
        ln = w.line[f.line]
        ln.short, ln.face_qty, ln.pallet_qty = f.short, f.face, sum(q for _, q in f.pallets)
        out[f.line] = f
    return out


def pick_from(w: World, sku_id: int) -> int | None:
    """Where a picker finds the product: its pick location, or the oldest stock when it has none."""
    f = w.skus[sku_id].face_id
    if f:
        return f
    mine = [s for s in w.by_sku[sku_id].values() if w.usable(s)]
    return min(mine, key=lambda s: (s.expiry or A.FAR, s.received)).location_id if mine else None


def jobs(w: World, fills: dict[int, A.Fill]) -> dict[str, list[B.Job]]:
    out: dict[str, list[B.Job]] = {"case": [], "each": []}
    for o in w.orders.values():
        if o.status not in ("open", "working") or w.sec(o.due) > AHEAD_H * 3600:
            continue
        stops: dict[str, list[B.Stop]] = {"case": [], "each": []}
        for ln in w.lines[o.id]:
            f = fills.get(ln.id)
            if f is None or f.face <= 0:
                continue
            k = w.skus[ln.sku_id]
            loc = pick_from(w, ln.sku_id)
            if loc is None:
                continue
            l = w.locs[loc]
            sec = pick_case_s(w.std, f.face, k.lb, l.height_in) if k.kind == "case" else pick_each_s(w.std, f.face, l.height_in)
            stops[k.kind].append(B.Stop(l.pt, ln.id, loc, sec, k.l_in * k.w_in * k.h_in / 1728.0 * f.face, k.lb * f.face))
        for kind, st in stops.items():
            if st:
                out[kind].append(B.Job(o.id, st, pick_due(w, o, kind), o.priority))
    return out


def method_of(w: World, kind: str, js: list[B.Job]) -> tuple[str, list[B.Trip]]:
    """The trips by the chosen way of picking. ``auto`` tries batches and zones and keeps the one that takes less work."""
    start = w.places["case_start" if kind == "case" else "each_start"]
    end = w.places["wrap" if kind == "case" else "pack"]
    want = getattr(w.cfg, f"pick_{kind}")

    def run(m: str) -> list[B.Trip]:
        return B.build(w.lay, js, cart(w, kind), 0.0, m, w.cfg.route, w.cfg.zones, start, end, w.cfg.spread_min * MIN)

    if want != "auto":
        return want, run(want)
    tried = {m: run(m) for m in ("batch", "zone")}
    best = min(tried, key=lambda m: sum(t.seconds for t in tried[m]))
    return best, tried[best]


def stop_dict(w: World, s: B.Stop, qty: int) -> dict:
    ln = w.line[s.key]
    o, k, l = w.orders[ln.order_id], w.skus[ln.sku_id], w.locs[s.loc]
    return {"line_id": ln.id, "order_id": o.id, "order": o.number, "sku_id": k.id, "sku": k.code, "name": k.name, "loc_id": l.id, "loc": l.code, "qty": qty, "x": l.x, "y": l.y, "aisle": l.aisle,
            "sec": round(s.seconds, 1)}


def clock(t) -> str:
    return t.strftime("%H:%M")


def join_open_trips(w: World, fills: dict[int, A.Fill], js: dict[str, list[B.Job]]) -> list[str]:
    """Small new orders may join a trip that is released or already under way, when it has room and the detour is short."""
    said = []
    for kind in ("each", "case"):
        c = cart(w, kind)
        open_trips = [t for t in w.tasks.values() if t.kind == kind and t.status in ("released", "active") and not (t.status == "active" and w.workers.get(t.worker_id) and w.workers[t.worker_id].manual)]
        if not open_trips:
            continue
        end = w.places["wrap" if kind == "case" else "pack"]
        for j in sorted(js[kind], key=lambda j: j.due):
            if len(j.stops) > 5 or j.cube > c.cube * 0.4:
                continue
            best = None
            for t in open_trips:
                ids = set(t.data["orders"])
                if len(ids) >= c.totes or t.data.get("cube", 0) + j.cube > c.cube or j.order in ids or t.data.get("zone"):
                    continue
                due = w.sec(t.due) if t.due else j.due
                if abs(due - j.due) > w.cfg.spread_min * MIN:
                    continue
                if t.status == "active":
                    el = (w.now - t.start).total_seconds()
                    rest = [s for s in t.data["stops"] if s.get("at", 0) > el + 20]
                    if not rest:
                        continue  # on the way to the drop-off
                    first = rest[0]
                    at = Pt(first["x"], first["y"], first["aisle"])
                    keep, rest = [s for s in t.data["stops"] if s.get("at", 0) <= el + 20] + [first], rest[1:]
                    left = (t.end - w.now).total_seconds() if t.end else t.std_s
                else:
                    at, keep, rest = w.places["case_start" if kind == "case" else "each_start"], [], list(t.data["stops"])
                    left = t.std_s + (w.sec(t.plan_start) if t.plan_start else 0)
                seq, extra = B.insert_cost(w.lay, [Pt(s["x"], s["y"], s["aisle"]) for s in rest], j, at, end, c.fps)
                detour = extra - sum(s.seconds for s in j.stops)
                if left + extra > min(due, j.due) and left <= due:
                    continue
                alone = B.feet(w.lay, [s.pt for s in j.stops], at, end) / c.fps
                if detour > (0.25 if j.due > 5400 else 0.6) * alone:
                    continue
                if best is None or detour < best[0]:
                    best = (detour, t, keep, rest, seq, extra)
            if best is None:
                continue
            detour, t, keep, rest, seq, extra = best
            new = [stop_dict(w, s, fills[s.key].face) for s in j.stops]
            order = [*rest, *new]
            t.data["stops"] = [*keep, *(order[i] for i in seq)]
            t.data["orders"] = [*t.data["orders"], j.order]
            t.data["cube"] = round(t.data.get("cube", 0) + j.cube, 2)
            t.data["joined"] = [*t.data.get("joined", []), j.order]
            flag_modified(t, "data")
            t.lines += len(new)
            t.units += sum(s["qty"] for s in new)
            t.std_s += extra
            t.feet += detour * c.fps
            if t.due is None or w.at(j.due) < t.due:
                t.due = w.at(j.due)
            if t.status == "active":
                from .floor import retime

                retime(w, t)
            for s in j.stops:
                ln = w.line[s.key]
                ln.firm += fills[s.key].face
            o = w.orders[j.order]
            o.status = "working"
            o.released_at = o.released_at or w.now
            who = w.workers.get(t.worker_id) if t.worker_id else None
            said.append({"kind": "join", "entity": "order", "entity_id": o.id, "text": f"{o.number} joins trip {t.number}{' that ' + who.name + ' is already walking' if t.status == 'active' and who else ''}: "
                         f"{detour * c.fps:.0f} ft extra instead of a trip of {alone * c.fps:.0f} ft."})
            js[kind] = [k for k in js[kind] if k is not j]
            for p in w.tasks.values():  # its packing grows with it
                if p.kind == "pack" and t.id in p.after:
                    p.data = {**p.data, "orders": [*p.data["orders"], j.order]}
                    p.units += sum(s["qty"] for s in new)
                    p.std_s = pack_time(w, p.units, p.data["orders"])
                    p.why = pack_why(t)
    return said


def new_task(w: World, kind: str, **kw) -> M.Task:
    t = M.Task(number=S.next_number(w.st, "task", "T"), kind=kind, skill=SKILL[kind], created=w.now, after=kw.pop("after", []), data=kw.pop("data", {}), **kw)
    w.db.add(t)
    return t


def replenish(w: World, trips: list[M.Task], fills: dict[int, A.Fill]) -> list[M.Task]:
    """Refills that must happen before a trip can pick, then top-ups for locations that are running low."""
    whole = {pid for f in fills.values() for pid, _ in f.pallets}
    pending: dict[int, list[M.Task]] = defaultdict(list)
    busy: set[int] = set(whole)
    left: dict[int, int] = {}  # what a reserve pallet still has after the refills planned from it
    need: dict[int, int] = defaultdict(int)
    for t in w.tasks.values():
        if t.kind == "replen" and t.status != "planned":
            pending[t.data["sku_id"]].append(t)
            left[t.data["stock_id"]] = left.get(t.data["stock_id"], w.stock[t.data["stock_id"]].qty if t.data["stock_id"] in w.stock else 0) - t.data["qty"]
        elif t.kind == "pallet" and t.status != "planned":
            busy.add(t.data["stock_id"])
        elif t.kind in ("case", "each") and t.status != "planned":
            for s in t.data["stops"]:
                need[s["sku_id"]] += s["qty"]
    phys: dict[int, int] = {}
    avail: dict[int, int] = {}

    def look(k: int) -> None:
        if k not in phys:
            phys[k] = w.on_face(k) - need[k]
            avail[k] = phys[k] + sum(t.data["qty"] for t in pending[k])

    made: list[M.Task] = []

    def refill(k: int, due, why: str, miss: int) -> M.Task | None:
        sku = w.skus[k]
        face = w.locs[sku.face_id]
        src = [s for s in w.by_sku[k].values() if s.id not in busy and w.usable(s) and w.locs[s.location_id].kind in ("reserve", "dock") and left.get(s.id, s.qty) > 0]
        if not src:
            return None
        s = min(src, key=lambda s: (s.expiry or A.FAR, s.received, s.id))
        have = left.get(s.id, s.qty)
        room = max(sku.per_case, sku.face_max - max(0, avail[k]))
        qty = have if sku.kind == "case" else min(have, max(sku.per_case, room // sku.per_case * sku.per_case))
        if sku.kind == "each":
            qty = min(have, max(qty, -(-miss // sku.per_case) * sku.per_case))
        left[s.id] = have - qty
        l = w.locs[s.location_id]
        ft = w.lay.dist(l.pt, face.pt)
        sec = pallet_move_s(w.std, ft, l.height_in if l.level > 1 else 0, 0) + (qty / sku.per_case * w.std["replen_case"] if sku.kind == "each" else 0)
        if sku.kind == "each" and left[s.id] > 0:
            sec += pallet_move_s(w.std, ft, 0, l.height_in if l.level > 1 else 0)  # the rest of the pallet goes back up
        t = new_task(w, "replen", due=due, std_s=round(sec, 1), feet=round(ft), units=qty, lines=1, why=why, priority=2 if due else 1,
                     data={"stock_id": s.id, "sku_id": k, "sku": sku.code, "name": sku.name, "qty": qty, "from": l.code, "from_id": l.id, "to": face.code, "to_id": face.id})
        w.db.flush()
        w.tasks[t.id] = t
        pending[k].append(t)
        avail[k] += qty
        made.append(t)
        # a pallet that was waiting on the dock goes straight to where it is needed
        for p in list(w.tasks.values()):
            if p.kind == "putaway" and p.status == "released" and p.data["stock_id"] == s.id:
                p.status, p.end = "cancelled", w.now
                p.why = "Went straight to the pick location."
                w.tasks.pop(p.id)
        return t

    for t in sorted(trips, key=lambda t: (t.due, t.id)):
        waits: set[int] = set()
        for s in t.data["stops"]:
            k = s["sku_id"]
            if not w.skus[k].face_id:
                continue
            look(k)
            phys[k] -= s["qty"]
            avail[k] -= s["qty"]
            guard = 0
            while avail[k] < 0 and guard < 6:
                guard += 1
                if refill(k, t.due - timedelta(seconds=t.std_s), f"{w.skus[k].name} runs out during trip {t.number}. Refill before it starts.", -avail[k]) is None:
                    break
            if phys[k] < 0:
                waits |= {p.id for p in pending[k]}
        if waits:
            t.after = sorted(waits)
    low = []
    for k, sku in w.skus.items():
        if sku.face_id and sku.active and sku.units_day > 0:
            look(k)
            if avail[k] < sku.face_min:
                low.append((avail[k] / sku.units_day, k))
    for _days, k in sorted(low)[:25]:
        refill(k, None, f"Below its minimum of {w.skus[k].face_min}. Topped up when a lift driver is near.", 0)
    return made


def crew(w: World, busy_until: dict[int, float]) -> list[Q.Worker]:
    out, lifts = [], 0
    limit = w.cfg.lift_trucks
    for x in sorted(w.workers.values(), key=lambda x: (not x.skills or x.skills[0] != "lift", x.id)):
        day = w.now.date()
        a, b = w.shift_of(x, day)
        if x.off_on == day or b <= w.now:  # done for today: plan with the next shift
            day += timedelta(days=1)
            a, b = w.shift_of(x, day)
        skills = tuple(x.skills)
        if "lift" in skills:
            lifts += 1
            if lifts > limit:
                skills = tuple(s for s in skills if s != "lift")
        br = w.break_of(x, day)
        free = max(w.sec(a), busy_until.get(x.id, 0.0), 0.0)
        end = w.pt_of(x)
        t = w.tasks.get(x.task_id) if x.task_id else None
        if t is not None:
            end = ends(w, t)[1]
        fps = w.std["truck_fps"] if skills and skills[0] == "lift" else w.std["walk_fps"]
        out.append(Q.Worker(x.id, skills, end, free, w.sec(b), max(0.6, min(1.4, x.pace)), fps, ((w.sec(br[0]), w.sec(br[1])),)))
    return out


def ends(w: World, t: M.Task) -> tuple[Pt, Pt]:
    """Where a task starts and ends."""
    d, pl = t.data, w.places
    if t.kind == "case":
        return pl["case_start"], pl["wrap"]
    if t.kind == "each":
        return pl["each_start"], pl["pack"]
    if t.kind == "pack":
        return pl["pack"], pl["pack"]
    if t.kind == "receive":
        door = w.doors.get(d.get("door_id"))
        p = Pt(door.x if door else pl["stage"].x, 14.0)
        return p, p
    if t.kind == "load":
        p = Pt(d.get("x", pl["stage"].x), pl["stage"].y)
        return p, p
    if t.kind == "count":
        p = w.locs[d["loc_id"]].pt
        return p, p
    a = w.locs[d["from_id"]].pt
    if t.kind == "pallet":
        return a, Pt(d.get("x", pl["stage"].x), pl["stage"].y)
    return a, w.locs[d["to_id"]].pt


def replan(w: World, trigger: str, auto: bool = True, budget: float | None = None, baseline: bool | None = None, focus: int | None = None) -> M.Plan:
    """Make the plan again. ``focus``: the order somebody is asking about; the changes say what happened to it first."""
    t0 = time.monotonic()
    db, cfg = w.db, w.cfg
    old_eta = {o.id: o.eta for o in w.orders.values()}
    old_short = {ln.id: ln.short for ln in w.line.values()}
    old_late = {o.id for o in w.orders.values() if o.eta and o.eta > o.due}
    fresh = [o for o in w.orders.values() if o.eta is None and o.status == "open" and w.sec(o.due) <= AHEAD_H * 3600]
    old_who: dict[int, str] = {}
    for t in sorted(w.tasks.values(), key=lambda t: (t.plan_start or w.now, t.id)):
        if t.worker_id and t.status == "planned" and t.plan_start and t.worker_id not in old_who:
            old_who[t.worker_id] = t.skill

    # throw away what is not firm
    firm_trips = {t.id for t in w.tasks.values() if t.kind in ("case", "each") and t.status != "planned"}
    for t in list(w.tasks.values()):
        if t.status == "planned" and not (t.kind == "pack" and any(a in firm_trips for a in t.after)):
            w.tasks.pop(t.id)
            db.delete(t)
    db.flush()

    fills = allocate(w)
    js = jobs(w, fills)
    changes: list[dict] = join_open_trips(w, fills, js) if cfg.release == "stream" else []

    # whole pallets
    made: list[M.Task] = []
    for f in fills.values():
        o = w.orders[f.order]
        if w.sec(o.due) > AHEAD_H * 3600:
            continue
        for sid, qty in f.pallets:
            s = w.stock[sid]
            l = w.locs[s.location_id]
            to = w.stage_pt(o)
            ft = w.lay.dist(l.pt, to)
            cross = l.kind == "dock"
            k = w.skus[s.sku_id]
            made.append(new_task(w, "pallet", due=w.at(pick_due(w, o, "case")), std_s=round(pallet_move_s(w.std, ft, l.height_in if l.level > 1 else 0, 0), 1), feet=round(ft), units=qty, lines=1,
                                 priority=o.priority, why=("Just arrived and an order is waiting for it: straight across the dock, no storage." if cross else
                                                           f"A full pallet for {o.number}: one move instead of picking {qty} cases by hand."),
                                 data={"stock_id": sid, "sku_id": k.id, "sku": k.code, "name": k.name, "qty": qty, "from": l.code, "from_id": l.id, "to": "Stage", "x": to.x, "orders": [o.id],
                                       "line_id": f.line, "cross": cross}))
    # pick trips
    trips: list[M.Task] = []
    single_ft = walk_ft = 0.0
    used = {}
    for kind in ("case", "each"):
        c = cart(w, kind)
        used[kind], built = method_of(w, kind, js[kind])
        start, end = w.places["case_start" if kind == "case" else "each_start"], w.places["wrap" if kind == "case" else "pack"]
        for tr in built:
            alone = sum(B.feet(w.lay, [s.pt for s in j.stops], start, end) for j in tr.jobs)
            single_ft += alone
            walk_ft += tr.feet
            os = [w.orders[i] for i in tr.orders]
            due = w.at(tr.due)
            first = min(os, key=lambda o: o.due)
            route = w.departures[first.departure_id].route if first.departure_id in w.departures else ""
            why = (f"{len(os)} orders in one walk of {tr.feet:,.0f} ft; one by one they would take {alone:,.0f} ft. " if len(os) > 1 else f"One order, {tr.feet:,.0f} ft. ")
            why += f"Must be picked by {clock(due)} for the {clock(first.due)} {route} truck."
            trips.append(new_task(w, kind, due=due, std_s=round(tr.seconds, 1), feet=round(tr.feet), lines=len(tr.stops), units=sum(fills[s.key].face for s in tr.stops), priority=tr.priority, why=why,
                                  data={"orders": tr.orders, "stops": [stop_dict(w, s, fills[s.key].face) for s in tr.stops], "cube": round(sum(s.cube for s in tr.stops), 2), "zone": tr.zone,
                                        "method": used[kind], "alone_ft": round(alone), "pallets": max(1, -(-int(sum(s.cube for s in tr.stops)) // 62)) if kind == "case" else 0}))
    db.flush()
    for t in (*made, *trips):
        w.tasks[t.id] = t
    replenish(w, trips, fills)
    for t in [t for t in trips if t.kind == "each"]:
        u = t.units
        p = new_task(w, "pack", due=min(w.orders[i].due for i in t.data["orders"]) - timedelta(minutes=10), std_s=pack_time(w, u, t.data["orders"]), units=u, lines=t.lines, priority=t.priority,
                     why=pack_why(t), data={"orders": t.data["orders"], "trip": t.number})
        db.flush()
        p.after = [t.id]
        w.tasks[p.id] = p

    # who does what
    busy: dict[int, float] = {}
    ending: dict[int, float] = {}
    for t in w.tasks.values():
        if t.status == "active":
            e = max(30.0, w.sec(t.end)) if t.end else max(60.0, t.std_s - (w.now - t.start).total_seconds())
            ending[t.id] = e
            if t.worker_id:
                busy[t.worker_id] = e
    todo: list[Q.Task] = []
    for t in w.tasks.values():
        if t.status == "active":
            continue
        a, b = ends(w, t)
        miss = sum(w.miss_cost(w.orders[i].priority) for i in t.data.get("orders", ()) if i in w.orders) or (15.0 if t.kind == "receive" else 8.0 if t.due else 0.0)
        ready = max([ending.get(k, 0.0) for k in t.after], default=0.0)
        todo.append(Q.Task(t.id, t.skill, t.std_s, a, b, w.sec(t.due) if t.due else float("inf"), ready, tuple(k for k in t.after if k in w.tasks and k not in ending), miss * 0.02, miss,
                           t.worker_id if t.fixed else None, 60.0 * t.boost, t.kind))
    people = crew(w, busy)
    weights = Q.Weights(cfg.wage, cfg.w_walk, cfg.w_late, interleave=cfg.interleave)
    budget = budget if budget is not None else (config.AUTO_PLAN_SECONDS if auto else config.PLAN_SECONDS)
    sch = Q.solve(todo, people, w.lay, 0.0, weights, budget, seed=w.st.seed)

    slot = {s.task: s for s in sch.slots}
    eta: dict[int, float] = {}
    for t in w.tasks.values():
        if t.status == "active":
            e = ending[t.id]
        else:
            s = slot.get(t.id)
            if not t.fixed:
                t.worker_id = s.worker if s else None
            t.plan_start, t.plan_end = (w.at(s.start), w.at(s.end)) if s else (None, None)
            e = s.end if s else 30 * 3600.0
        extra = {"case": 22 * MIN, "pallet": 12 * MIN, "each": 8 * MIN, "pack": 2 * MIN, "load": 0.0}.get(t.kind)
        if extra is not None:
            for i in t.data.get("orders", ()):
                eta[i] = max(eta.get(i, 0.0), e + extra)
    for o in w.orders.values():
        if o.id in eta:
            o.eta = w.at(eta[o.id])
        elif o.status == "loaded" or (o.status == "packed"):
            o.eta = o.eta or w.now
        elif o.status in ("open", "working") and w.sec(o.due) <= AHEAD_H * 3600:
            o.eta = None if any(ln.short for ln in w.lines[o.id]) else o.eta
    release(w)

    # what changed, in words
    late_now = {o.id for o in w.orders.values() if o.eta and o.eta > o.due and o.status in OPEN_WORK}
    say = changes.append
    trip_of = {i: t for t in w.tasks.values() if t.kind in ("each", "case", "pallet") for i in t.data.get("orders", ())}
    show = sorted(fresh, key=lambda o: (o.id != focus, -o.priority, o.due))
    for o in show[:4]:
        t = trip_of.get(o.id)
        if t is None or any(c.get("entity_id") == o.id and c["kind"] == "join" for c in changes):
            continue
        others = len(t.data["orders"]) - 1
        who = w.workers.get(t.worker_id)
        say({"kind": "new", "entity": "order", "entity_id": o.id, "text": f"{o.number} is picked {'with ' + str(others) + ' other order' + ('s' if others > 1 else '') if others else 'on its own trip'}"
             f"{' by ' + who.name if who else ''}{' at ' + clock(t.plan_start) if t.plan_start else ''}, ready {clock(o.eta) if o.eta else 'later'} for its {clock(o.due)} truck."})
    if len(show) > 4:
        say({"kind": "new", "text": f"{len(show) - 4} more new orders were fitted into the plan."})
    for i in sorted(late_now - old_late):
        o = w.orders[i]
        say({"kind": "late", "entity": "order", "entity_id": i, "text": f"{o.number} would now miss its {clock(o.due)} truck by {max(1, round((o.eta - o.due).total_seconds() / 60))} minutes."})
    for i in sorted(old_late - late_now):
        o = w.orders.get(i)
        if o and o.eta:
            say({"kind": "saved", "entity": "order", "entity_id": i, "text": f"{o.number} makes its {clock(o.due)} truck again."})
    moved = [(o, (o.eta - old_eta[o.id]).total_seconds() / 60) for o in w.orders.values() if o.eta and old_eta.get(o.id) and o.status in OPEN_WORK]
    later, sooner = [m for m in moved if m[1] > 8], [m for m in moved if m[1] < -8]
    if later:
        o, m = max(later, key=lambda x: x[1])
        ok = sum(1 for o, _ in later if o.eta <= o.due)
        say({"kind": "shift", "text": f"{len(later)} order{'s' if len(later) > 1 else ''} will be ready later to make room, {o.number} the most ({m:.0f} minutes). {ok} of them still make{'s' if ok == 1 else ''} their truck."})
    if sooner:
        say({"kind": "shift", "text": f"{len(sooner)} order{'s' if len(sooner) > 1 else ''} will be ready sooner."})
    for ln in w.line.values():
        was = old_short.get(ln.id, 0)
        if ln.short > was and old_eta.get(ln.order_id) is not None and ln.order_id in w.orders and len(changes) < 30:
            o, k = w.orders[ln.order_id], w.skus[ln.sku_id]
            say({"kind": "stock", "entity": "order", "entity_id": o.id, "text": f"{o.number} is now short {ln.short} of {k.name}: the stock went to a more urgent order."})
    now_who, skill_of = {}, {t.id: t.skill for t in todo}
    for s in sorted(sch.slots, key=lambda s: s.start):
        now_who.setdefault(s.worker, skill_of[s.task])
    from .world import SKILLS

    for wid, k in now_who.items():
        if wid in old_who and old_who[wid] != k and len(changes) < 30:
            say({"kind": "people", "entity": "worker", "entity_id": wid, "text": f"{w.workers[wid].name} switches to {SKILLS[k].lower()} next."})

    due_today = [o for o in w.orders.values() if o.status in OPEN_WORK and w.sec(o.due) <= AHEAD_H * 3600]
    work_h = sum(t.std_s for t in w.tasks.values() if t.status != "active") / 3600
    kp = {"orders": len(due_today), "late": len(late_now), "short": sum(1 for o in due_today if any(ln.short for ln in w.lines[o.id])), "trips": len(trips), "tasks": len(todo), "walk_ft": round(walk_ft),
          "alone_ft": round(single_ft), "empty_ft": round(sch.walk_ft), "work_h": round(work_h, 1), "cost": round(sch.cost), "finish": w.at(sch.finish).isoformat() if sch.slots else None,
          "unplanned": len(sch.unplanned), "method": used, "tries": sch.tries, "people": len(people)}
    base = {}
    if baseline if baseline is not None else not auto:
        base = by_hand(w, js, made, todo, people, weights)
    p = M.Plan(ts=w.now, trigger=trigger[:200], auto=auto, kpis=kp, before=base, changes=changes[:30], seconds=round(time.monotonic() - t0, 2))
    db.add(p)
    w.st.dirty = ""
    w.st.counters["last_plan"] = w.now.isoformat()
    flag_modified(w.st, "counters")
    db.flush()
    return p


OPEN_WORK = ("open", "working")


def by_hand(w: World, js: dict, pallets: list, todo: list[Q.Task], people: list[Q.Worker], weights: Q.Weights) -> dict:
    """The same work without the planner: every order its own trip by S-shape, tasks taken first come, first served."""
    rest = [t for t in todo if t.kind not in ("case", "each", "pack", "replen")]
    tasks, ft, n = list(rest), 0.0, 0
    replen = [t for t in todo if t.kind == "replen"]
    tasks += [Q.Task(t.id, t.skill, t.seconds, t.start, t.end, t.due, 0.0, (), t.late_cost, t.miss_cost) for t in replen]
    for kind in ("case", "each"):
        c = cart(w, kind)
        start, end = w.places["case_start" if kind == "case" else "each_start"], w.places["wrap" if kind == "case" else "pack"]
        for tr in B.build(w.lay, js[kind], c, 0.0, "single", "sshape", 3, start, end):
            n += 1
            ft += tr.feet
            o = w.orders[tr.jobs[0].order]
            miss = w.miss_cost(o.priority)
            tasks.append(Q.Task(f"b{n:05d}", kind, tr.seconds, start, end, tr.due, 0.0, (), miss * 0.02, miss, kind=kind))
            if kind == "each":
                tasks.append(Q.Task(f"p{n:05d}", "pack", pack_s(w.std, sum(w.line[s.key].face_qty for s in tr.stops), 1), end, end, w.sec(o.due) - 600, 0.0, (f"b{n:05d}",), 0.0, 0.0, kind="pack"))
    s = Q.fifo(tasks, people, w.lay, 0.0, weights)
    due = {t.id: t.due for t in tasks}
    late = sum(1 for x in s.slots if str(x.task)[0] == "b" and x.end > due[x.task]) + sum(1 for k in s.unplanned if str(k)[0] == "b" and due[k] < 16 * 3600)
    return {"walk_ft": round(ft), "late": late, "work_h": round(sum(t.seconds for t in tasks) / 3600, 1), "cost": round(s.cost), "trips": n, "finish": w.at(s.finish).isoformat() if s.slots else None}


def make_firm(w: World, t: M.Task) -> None:
    """Hand a planned task to the floor. From here on it is a commitment."""
    if t.status != "planned":
        return
    t.status, t.released_at = "released", w.now
    if t.kind in ("case", "each"):
        for s in t.data["stops"]:
            w.line[s["line_id"]].firm += s["qty"]
    elif t.kind == "pallet":
        w.line[t.data["line_id"]].firm += t.data["qty"]
        for p in list(w.tasks.values()):  # it crosses the dock, so it need not be put away
            if p.kind == "putaway" and p.status == "released" and p.data["stock_id"] == t.data["stock_id"]:
                p.status, p.end, p.why = "cancelled", w.now, "Went straight across the dock."
                w.tasks.pop(p.id)
    for i in t.data.get("orders", ()):
        o = w.orders.get(i)
        if o and o.status == "open" and t.kind in ("case", "each", "pallet"):
            o.status = "working"
            o.released_at = o.released_at or w.now
    for k in t.after:
        if k in w.tasks and w.tasks[k].kind == "replen":
            make_firm(w, w.tasks[k])


def wave_end(w: World):
    n = w.cfg.wave_min
    mins = w.now.hour * 60 + w.now.minute
    return w.now + timedelta(minutes=n - mins % n)


def release(w: World) -> int:
    """Streaming: whatever should start within the next minutes. Waves: whatever has to be picked before the next wave ends."""
    n = 0
    ahead = w.now + timedelta(minutes=w.cfg.ahead_min)
    wave = wave_end(w) + timedelta(minutes=w.cfg.wave_min) if w.cfg.release == "wave" else None
    for t in sorted(w.tasks.values(), key=lambda t: t.id):
        if t.status != "planned" or t.kind == "pack":
            continue
        if wave is not None and t.kind in ("case", "each", "pallet"):
            go = t.due is not None and t.due <= wave
        else:
            go = t.plan_start is not None and t.plan_start <= ahead
        if go:
            make_firm(w, t)
            n += 1
    return n
