"""The operations around the floor: days opening and closing, orders coming in, and keeping an eye on things."""
from __future__ import annotations

import math
import random
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from wms_engine import stock as K

from . import address as A
from . import config, kits, seed
from . import models as M
from . import services as S
from .floor import add_count, next_departure, rng, settle, ship_short
from .planner import clock
from .world import OPEN, World, forget


class Ops:
    # ----------------------------------------------------------------------- orders
    def add_order(self, db: Session, cust: M.Customer, lines: list[tuple], created: datetime, number: str | None = None, due: datetime | None = None, priority: int | None = None, ship_to: str = "",
                  source: str = "manual", status: str | None = None, ref: str = "", note: str = "", address: dict | None = None, kits: list[dict] | None = None) -> M.Order:
        st = S.sim(db)
        dep = self.departure_for(db, cust, created, due)
        if dep is None:
            raise ValueError(f"No truck on route {cust.route or '(none)'} leaves after {created:%a %H:%M}.")
        o = M.Order(number=number or S.next_number(st, "order", {"store": "SO", "wholesale": "WH"}.get(cust.channel, "WEB")), customer_id=cust.id, ship_to=ship_to or cust.name, priority=priority or cust.priority,
                    status=status or ("future" if created > st.now else "open"), created=created, departure_id=dep.id, due=dep.leaves, promised=dep.leaves, source=source, ref=ref, note=note, cartons=[], address=A.other(address, cust), kits=kits or [])
        db.add(o)
        db.flush()
        for k, q in lines:
            db.add(M.OrderLine(order_id=o.id, sku_id=k.id, qty=int(q), face_qty=0, pallet_qty=0, short=0, firm=0, picked=0))
        return o

    def departure_for(self, db: Session, cust: M.Customer, created: datetime, due: datetime | None = None) -> M.Departure | None:
        """The truck an order goes on: the last one before the time it was asked for, else the first it can still make."""
        ds = list(db.scalars(select(M.Departure).where(M.Departure.status == "open", M.Departure.route == cust.route).order_by(M.Departure.leaves)))
        if due is not None:
            day = due.date()
            for _ in range(7):  # the last day on which this route runs in time; its trucks may not be in the calendar yet
                if day <= created.date() or (day - created.date()).days > 90 or any(d.leaves.date() == day and d.leaves <= due for d in ds):
                    break
                self.trucks(db, day)
                ds = list(db.scalars(select(M.Departure).where(M.Departure.status == "open", M.Departure.route == cust.route).order_by(M.Departure.leaves)))
                day -= timedelta(days=1)
            ok = [d for d in ds if d.leaves <= due and d.leaves > created]
            if ok:
                return ok[-1]
            d = M.Departure(route=cust.route or "Own pickup", carrier="", kind="parcel" if cust.channel == "online" else "truck", leaves=due)
            d.door_id = self.door_for(db, d.route)
            db.add(d)
            db.flush()
            return d
        need = timedelta(minutes=75 if cust.channel == "online" else 150)
        ok = [d for d in ds if d.leaves >= created + need]
        if ok:
            return ok[0]
        self.trucks(db, (ds[-1].leaves if ds else created).date() + timedelta(days=1))
        ds = list(db.scalars(select(M.Departure).where(M.Departure.status == "open", M.Departure.route == cust.route, M.Departure.leaves >= created + need).order_by(M.Departure.leaves)))
        return ds[0] if ds else None

    def open_order(self, w: World, o: M.Order) -> None:
        o.status = "open"
        dep = w.departures.get(o.departure_id)
        if dep is None or dep.leaves <= w.now:
            nxt = next_departure(w, w.customers[o.customer_id].route, w.now + timedelta(minutes=45))
            if nxt:
                o.departure_id, o.due, o.promised = nxt.id, nxt.leaves, nxt.leaves
        w.db.flush()  # or the next look for arriving orders finds this one again
        w.orders[o.id] = o
        w.lines[o.id] = list(w.db.scalars(select(M.OrderLine).where(M.OrderLine.order_id == o.id).order_by(M.OrderLine.id)))
        w.line.update({ln.id: ln for ln in w.lines[o.id]})

    # ----------------------------------------------------------------------- days
    def door_for(self, db: Session, route: str) -> int | None:
        doors = list(db.scalars(select(M.Door).where(M.Door.kind == "out", M.Door.active.is_(True)).order_by(M.Door.id)))
        if not doors:
            return None
        names = [r["route"] for r in (S.company(db).settings or {}).get("routes", [])]
        return doors[(names.index(route) if route in names else len(names)) % len(doors)].id

    def trucks(self, db: Session, day: date) -> None:
        """The trucks of one day, from the routes."""
        have = {(d.route, d.leaves) for d in db.scalars(select(M.Departure).where(M.Departure.leaves >= datetime(day.year, day.month, day.day), M.Departure.leaves < datetime(day.year, day.month, day.day) + timedelta(days=1)))}
        for r in (S.company(db).settings or {}).get("routes", []):
            if r.get("days") and day.weekday() not in r["days"]:
                continue
            for hm in r["times"]:
                h, m = hm.split(":")
                at = datetime(day.year, day.month, day.day, int(h), int(m))
                if S.live(S.sim(db)) and at <= S.sim(db).now:  # already gone when the warehouse went live
                    continue
                if (r["route"], at) not in have:
                    db.add(M.Departure(route=r["route"], carrier=r.get("carrier", ""), kind=r.get("kind", "truck"), leaves=at, door_id=self.door_for(db, r["route"])))
        db.flush()

    def open_day(self, db: Session, day: date, first: bool = False) -> None:
        st = S.sim(db)
        self.trucks(db, day)
        self.trucks(db, day + timedelta(days=1))
        skus = list(db.scalars(select(M.Sku).where(M.Sku.active.is_(True))))
        cls = K.abc({s.id: s.lines_day or s.units_day for s in skus})
        for s in skus:
            if s.abc != cls[s.id]:
                s.abc = cls[s.id]
        co = S.company(db)
        own = (co.settings or {}).get("source") != "sample"
        if own and not first and (st.settings or {}).get("sample_feed", False):
            self.like_before(db, st, day)
            self.buy(db, st, day + timedelta(days=1), skus)
        elif not own and (st.settings or {}).get("sample_feed", True):
            pop = {int(k): v for k, v in co.settings.get("pop", {}).items()}
            custs = list(db.scalars(select(M.Customer).order_by(M.Customer.id)))
            sets, by_id = list(kits.by_code(db).values()), {s.id: s for s in skus}
            for n, o in enumerate(seed.day_orders(st.seed, day, skus, pop, custs)):
                if o["lines"] and (first or o["created"] > st.now):
                    lines, asked = {s.id: q for s, q in o["lines"]}, {}
                    if sets and n % 23 == 5 and o["customer"].channel == "online":
                        kits.add(lines, asked, sets[n // 23 % len(sets)], 1)
                    self.add_order(db, o["customer"], [(by_id[k], q) for k, q in lines.items()], o["created"], ship_to=o.get("ship_to", ""), source="sample", address=o.get("address"), kits=list(asked.values()))
            days = (day, day + timedelta(days=1)) if first else (day + timedelta(days=1),)
            for i, d in enumerate(days):
                self.buy(db, st, d, skus, extra=i)
                self.returns(db, st, d, skus)
        st.counters["day"] = day.isoformat()
        flag_modified(st, "counters")
        forget(st.company_id)
        db.flush()

    def like_before(self, db: Session, st: M.SimState, day: date) -> None:
        """For a company's own data: a day of made-up orders that look like the uploaded ones."""
        row = db.scalars(select(M.StoredDataset).order_by(M.StoredDataset.id.desc())).first()
        old = (row.payload or {}).get("orders") if row else None
        if not old:
            return
        r = random.Random(f"{st.seed}-{day.isoformat()}")
        n = max(1, round(len(old) / max(1, len({o["created"][:10] for o in old}))))
        custs, skus = {c.code: c for c in db.scalars(select(M.Customer))}, {s.code: s for s in db.scalars(select(M.Sku))}
        for o in r.choices(old, k=n):
            t = datetime.fromisoformat(o["created"])
            at = datetime(day.year, day.month, day.day, t.hour, t.minute) + timedelta(minutes=r.randint(-20, 20))
            c = custs.get(o["customer"])
            lines = [(skus[k], max(1, round(q * r.uniform(0.6, 1.4)))) for k, q in o["lines"] if k in skus]
            if c and lines and at > st.now:
                self.add_order(db, c, lines, at, ship_to=o.get("ship_to") or "", source="sample", address=o.get("address"))

    def buy(self, db: Session, st: M.SimState, day: date, skus: list, extra: int = 0) -> None:
        """Order from suppliers what will run low, to arrive on ``day``."""
        have = dict(db.execute(select(M.Stock.sku_id, func.sum(M.Stock.qty)).group_by(M.Stock.sku_id)).all())
        for i in db.scalars(select(M.Inbound).where(M.Inbound.status.in_(("due", "waiting", "unloading")))):
            for l in i.lines:
                have[l["sku_id"]] = have.get(l["sku_id"], 0) + l["qty"]
        want = []
        for s in skus:
            if s.units_day <= 0:
                continue
            left = have.get(s.id, 0) / s.units_day
            if left < 3.6:
                goal = 5.5 if s.shelf_days and s.shelf_days < 60 else 7.0
                want.append((left, s, max(1, min(6, round((goal - left) * s.units_day / s.per_pallet)))))
        want.sort(key=lambda t: t[0])
        room = db.scalar(select(func.count()).select_from(M.Location).where(M.Location.kind == "reserve")) - (
            db.scalar(select(func.count(func.distinct(M.Stock.location_id))).join(M.Location, M.Location.id == M.Stock.location_id).where(M.Location.kind == "reserve")) or 0)
        out, n = [], 0
        for _left, s, k in want:
            if n + k > min(105, room):
                break
            out.append((s, k))
            n += k
        for t in seed.day_inbound(st.seed, day, out):
            db.add(M.Inbound(number=S.next_number(st, "po", "PO", 40000), left=t["pallets"], status="due", source="sample", **t))
        db.flush()

    def returns(self, db: Session, st: M.SimState, day: date, skus: list) -> None:
        """A small van with what online customers sent back. It waits for an inspection before it can be sold again."""
        r = random.Random(f"back-{st.seed}-{day.isoformat()}")
        some = r.sample([s for s in skus if s.kind == "each" and s.units_day > 0 and s.zone == "ambient"] or skus, 3)
        at = datetime(day.year, day.month, day.day, 10, 20)
        lines = [{"sku_id": s.id, "qty": r.randint(6, 40), "pallets": 1, "lot": "", "expiry": (day + timedelta(days=round(s.shelf_days * 0.6))).isoformat() if s.shelf_days else None, "status": "hold"} for s in some]
        db.add(M.Inbound(number=S.next_number(st, "po", "RT", 40000), supplier="Online customers", kind="return", appt=at, arrives=at + timedelta(minutes=r.randint(-10, 25)), lines=lines, pallets=3, left=3, status="due", source="sample"))

    def new_day(self, w: World) -> None:
        """Midnight: close the books of yesterday and open today."""
        db, today = w.db, w.now.date()
        y = today - timedelta(days=1)
        a = datetime(y.year, y.month, y.day)
        b = a + timedelta(days=1)
        from .billing import close_day
        from .reports import day_numbers

        if not db.scalars(select(M.DayStat).where(M.DayStat.day == y)).first():
            db.flush()
            db.add(M.DayStat(day=y, data=day_numbers(db, a, b)))
        close_day(db, y)
        used = dict(db.execute(select(M.Txn.sku_id, func.sum(-M.Txn.qty)).where(M.Txn.kind == "pick", M.Txn.ts >= a, M.Txn.ts < b).group_by(M.Txn.sku_id)).all())
        lines = dict(db.execute(select(M.OrderLine.sku_id, func.count()).join(M.Order, M.Order.id == M.OrderLine.order_id).where(M.Order.created >= a, M.Order.created < b).group_by(M.OrderLine.sku_id)).all())
        for s in db.scalars(select(M.Sku)):
            s.history = [*(s.history or [])[-83:], int(used.get(s.id, 0))]
            tail = s.history[-28:]
            s.units_day = round(sum(tail) / len(tail), 2)
            s.lines_day = round(0.93 * s.lines_day + 0.07 * lines.get(s.id, 0), 3)
        if w.live:
            self.clean_up(db, w.now - timedelta(days=60), w.now - timedelta(days=config.KEEP_LIVE_DAYS))
        else:
            self.clean_up(db, w.now - timedelta(days=config.KEEP_DAYS))
        for s in list(w.stock.values()):  # stock past its date may not be sold
            if s.expiry and s.expiry <= today and s.status == "available":
                s.status, s.note = "expired", f"Expired {s.expiry}"
                w.txn("hold", s.sku_id, s.qty, w.locs[s.location_id].code, w.locs[s.location_id].code, "Expired")
        db.flush()
        self.open_day(db, today)
        skus, locs = w.skus, w.locs
        from .world import static

        w.skus, w.locs, w.loc_id = static(db)
        del skus, locs
        w.departures = {d.id: d for d in db.scalars(select(M.Departure).where(M.Departure.status == "open").order_by(M.Departure.leaves))}
        w.inbound = {i.id: i for i in db.scalars(select(M.Inbound).where(M.Inbound.status.in_(("due", "waiting", "unloading"))))}
        w.future = sorted(db.scalars(select(M.Order.created).where(M.Order.status == "future")))
        if w.cfg.surprises:
            for x in w.workers.values():
                if rng(w, "sick", x.id, today).random() < 0.05:
                    self.call_out(w, x)
        self.plan_counts(w)
        w.dirty("A new day")

    def clean_up(self, db: Session, before: datetime, trail: datetime | None = None) -> None:
        """Forget finished work. ``trail``: orders and stock movements are kept from this earlier day on."""
        trail = trail or before
        old = select(M.Order.id).where(M.Order.status.in_(("shipped", "cancelled")), M.Order.due < trail)
        ids = list(db.scalars(old))
        for n in range(0, len(ids), 500):
            part = ids[n:n + 500]
            db.execute(delete(M.OrderLine).where(M.OrderLine.order_id.in_(part)).execution_options(synchronize_session=False))
            db.execute(delete(M.Order).where(M.Order.id.in_(part)).execution_options(synchronize_session=False))
        for model, col, more in ((M.Task, M.Task.created, M.Task.status.in_(("done", "cancelled"))), (M.Event, M.Event.ts, None), (M.Plan, M.Plan.ts, None), (M.Txn, M.Txn.ts, None), (M.Alert, M.Alert.ts, M.Alert.status != "open")):
            q = delete(model).where(col < (trail if model is M.Txn else before))
            db.execute((q.where(more) if more is not None else q).execution_options(synchronize_session=False))

    # ----------------------------------------------------------------------- people
    def call_out(self, w: World, x: M.Worker, actor: str = "system") -> None:
        x.off_on = w.now.date()
        t = w.tasks.get(x.task_id) if x.task_id else None
        if t is not None:
            self.put_back(w, t)
        for t in w.tasks.values():
            if t.worker_id == x.id and t.status != "active":
                t.worker_id, t.fixed = None, False
        w.log("absent", f"{x.name} is out today. Their work goes to others.", "worker", x.id, actor)
        w.dirty(f"{x.name} is out")

    def put_back(self, w: World, t: M.Task) -> None:
        """Someone stops in the middle of a task: it returns to the list."""
        x = w.workers.get(t.worker_id)
        if x:
            x.task_id = x.free_at = None
        t.status, t.worker_id, t.start, t.end = "released", None, None, None
        t.data.pop("path", None)
        for s in t.data.get("stops", []):
            s.pop("at", None)
        flag_modified(t, "data")

    # ----------------------------------------------------------------------- counting
    def count_list(self, db: Session, w: World, n: int) -> list[dict]:
        """The locations most worth counting now, best first."""
        out = []
        busy = {t.data["loc_id"] for t in w.tasks.values() if t.kind == "count"}
        for l in db.execute(select(M.Location.id, M.Location.code, M.Location.last_count, M.Location.shorts, M.Location.touches).where(M.Location.kind.in_(("case", "each", "reserve")))):
            rows = w.by_loc.get(l.id)
            if not rows or l.id in busy:
                continue
            k = w.skus[next(iter(rows.values())).sku_id]
            q = sum(s.qty for s in rows.values())
            score, why = K.count_score(k.abc, (w.now - l.last_count).days if l.last_count else 200, l.shorts, l.touches, q * k.value, q <= max(2, 0.08 * (k.face_max or k.per_pallet)))
            out.append({"loc_id": l.id, "loc": l.code, "sku": k.code, "sku_id": k.id, "name": k.name, "qty": q, "score": score, "why": why, "last": l.last_count.isoformat() if l.last_count else None})
        out.sort(key=lambda r: (-r["score"], r["loc"]))
        return out[:n]

    def plan_counts(self, w: World) -> int:
        n = w.cfg.counts_day - sum(1 for t in w.tasks.values() if t.kind == "count")
        if n <= 0:
            return 0
        w.db.flush()
        for r in self.count_list(w.db, w, n):
            add_count(w, r["loc_id"], "Routine count: " + (", ".join(r["why"]) or "due") + ".")
        return n

    # ----------------------------------------------------------------------- watching
    def watch(self, w: World) -> None:
        """After a plan: tell people about what the planner cannot solve by itself, or solve it on autopilot."""
        for o in list(w.orders.values()):
            if o.status not in ("open", "working"):
                continue
            left = (o.due - w.now).total_seconds() / 60
            short = sum(ln.short for ln in w.lines[o.id])
            busy = any(ln.firm > ln.picked for ln in w.lines[o.id]) or any(o.id in t.data.get("orders", ()) for t in w.tasks.values())
            cust = w.customers[o.customer_id]
            if short and (left < 16 * 60 or o.missed):
                coming = self.coming(w, {ln.sku_id for ln in w.lines[o.id] if ln.short})
                in_time = coming is not None and coming < o.due - timedelta(minutes=w.cfg.load_min + 30)
                if not in_time and not busy and w.cfg.autopilot and any(ln.picked for ln in w.lines[o.id]) and not o.short:
                    ship_short(w, o)
                elif not o.short and (o.missed or (cust.channel != "online" and (o.priority >= 2 or left < 180))):
                    text = f"{o.number} for {cust.name} is short {short} unit{'s' if short != 1 else ''}{' and has missed a truck' if o.missed else ''}." + (f" More is due {coming.strftime('%a %H:%M')}." if coming else " Nothing on order.")
                    w.alert("short", text, "order", o.id, "red" if o.priority == 3 else "amber", [
                        {"key": "ship_short", "label": "Ship without them", "effect": "The order leaves on time with what we have."},
                        {"key": "wait", "label": "Wait for the delivery", "effect": f"The order moves to the next {cust.route} truck."}])
            else:
                w.clear_alerts("short", o.id, "Stock found")
            if o.eta and o.eta > o.due and o.priority >= 2 and left < 6 * 60:
                m = round((o.eta - o.due).total_seconds() / 60)
                w.alert("late", f"{o.number} for {cust.name} will be ready {m} minutes after its {clock(o.due)} truck leaves.", "order", o.id, "red" if o.priority == 3 else "amber", [
                    {"key": "rush", "label": "Pick it first", "effect": "It goes to the front. Other orders wait a little."},
                    {"key": "next_truck", "label": "Move to the next truck", "effect": "Frees people for orders that can still make it."}])
            else:
                w.clear_alerts("late", o.id, "Back on time")

    def coming(self, w: World, skus: set[int]) -> datetime | None:
        t = [max(i.appt, w.now) for i in w.inbound.values() if any(l["sku_id"] in skus for l in i.lines)]
        return min(t) if t else None


ops = Ops()
__all__ = ["ops", "OPEN", "math", "settle"]
