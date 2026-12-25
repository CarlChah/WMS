"""The live state of one warehouse in memory, loaded for the length of one piece of work.

Products and locations hardly change, so plain copies of them are kept between calls (``static``); whoever edits one
calls ``forget``. Everything that moves (stock, orders, tasks, people, trucks) is read fresh from the database.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from wms_engine.layout import Pt

from . import models as M
from . import services as S
from . import tenant

SKILL = {"receive": "dock", "load": "dock", "putaway": "lift", "replen": "lift", "pallet": "lift", "move": "lift", "case": "case", "each": "each", "pack": "pack", "count": "count"}
SKILLS = {"dock": "Receiving and loading", "lift": "Lift truck", "case": "Case picking", "each": "Piece picking", "pack": "Packing", "count": "Counting"}
KIND = {"receive": "Receive", "putaway": "Put away", "replen": "Refill", "pallet": "Pick a pallet", "case": "Pick cases", "each": "Pick pieces", "pack": "Pack", "load": "Load", "count": "Count",
        "move": "Re-slot"}
OPEN = ("open", "working", "packed", "loaded")  # orders that are not gone yet
LIVE = ("planned", "released", "active")

_static: dict[int, tuple] = {}
derived: dict[tuple, object] = {}  # answers worked out from products and locations, by (company, what)


def forget(company_id: int | None = None) -> None:
    if company_id is None:
        _static.clear()
        derived.clear()
    else:
        _static.pop(company_id, None)
        for k in [k for k in derived if k[0] == company_id]:
            derived.pop(k, None)


_SKU_COLS = [c for c in M.Sku.__table__.columns if c.name != "company_id"]
_LOC_COLS = [c for c in M.Location.__table__.columns if c.name not in ("company_id", "last_count", "shorts", "touches")]


def static(db: Session) -> tuple[dict, dict, dict]:
    """(products by id, locations by id, location ids by code)"""
    cid = tenant.current()
    hit = _static.get(cid)
    if hit is None:
        skus = {r.id: SimpleNamespace(**r._mapping) for r in db.execute(select(*_SKU_COLS).where(M.Sku.company_id == cid))}
        locs = {r.id: SimpleNamespace(**r._mapping) for r in db.execute(select(*_LOC_COLS).where(M.Location.company_id == cid))}
        for l in locs.values():
            l.pt = Pt(l.x, l.y, l.aisle)
        if len(_static) > 40:
            _static.pop(next(iter(_static)))
        hit = _static[cid] = (skus, locs, {l.code: l.id for l in locs.values()})
    return hit


class World:
    def __init__(self, db: Session):
        self.db = db
        self.st = S.sim(db)
        self.now: datetime = self.st.now
        self.cfg = S.Settings(self.st.settings)
        self.live = S.live(self.st) is not None
        self.std = S.standards(db)
        self.co = S.company(db)
        self.lay, self.places = S.layout_of(self.co)
        self.skus, self.locs, self.loc_id = static(db)
        self.customers = {c.id: c for c in db.scalars(select(M.Customer))}
        self.clients = dict(db.execute(select(M.Client.id, M.Client.code)).all())  # codes, by id
        self.orders = {o.id: o for o in db.scalars(select(M.Order).where(M.Order.status.in_((*OPEN, "hold"))))}
        self.lines: dict[int, list[M.OrderLine]] = defaultdict(list)
        self.line: dict[int, M.OrderLine] = {}
        for ln in db.scalars(select(M.OrderLine).join(M.Order, M.Order.id == M.OrderLine.order_id).where(M.Order.status.in_((*OPEN, "hold"))).order_by(M.OrderLine.id)):
            self.lines[ln.order_id].append(ln)
            self.line[ln.id] = ln
        self.tasks = {t.id: t for t in db.scalars(select(M.Task).where(M.Task.status.in_(LIVE)))}
        self.workers = {w.id: w for w in db.scalars(select(M.Worker).where(M.Worker.active.is_(True)).order_by(M.Worker.id))}
        self.departures = {d.id: d for d in db.scalars(select(M.Departure).where(M.Departure.status == "open").order_by(M.Departure.leaves))}
        self.inbound = {i.id: i for i in db.scalars(select(M.Inbound).where(M.Inbound.status.in_(("due", "waiting", "unloading"))))}
        self.doors = {d.id: d for d in db.scalars(select(M.Door).where(M.Door.active.is_(True)))}
        self.stock: dict[int, M.Stock] = {}
        self.by_sku: dict[int, dict[int, M.Stock]] = defaultdict(dict)
        self.by_loc: dict[int, dict[int, M.Stock]] = defaultdict(dict)
        for s in db.scalars(select(M.Stock)):
            self.track(s)
        self.trace: list[dict] = []

    # -- stock ---------------------------------------------------------------------------------
    def track(self, s: M.Stock) -> None:
        self.stock[s.id] = s
        self.by_sku[s.sku_id][s.id] = s
        self.by_loc[s.location_id][s.id] = s

    def drop(self, s: M.Stock) -> None:
        self.stock.pop(s.id, None)
        self.by_sku[s.sku_id].pop(s.id, None)
        self.by_loc[s.location_id].pop(s.id, None)
        self.db.delete(s)

    def shift(self, s: M.Stock, to: int) -> None:
        self.by_loc[s.location_id].pop(s.id, None)
        s.location_id = to
        self.by_loc[to][s.id] = s

    def txn(self, kind: str, sku_id: int, qty: int, frm: str = "", to: str = "", ref: str = "", actor: str = "system", lot: str = "") -> None:
        self.db.add(M.Txn(lot=lot, ts=self.now, kind=kind, sku_id=sku_id, qty=qty, frm=frm, to=to, ref=ref, actor=actor))

    def usable(self, s: M.Stock) -> bool:
        return s.status == "available" and s.qty > 0 and not self.locs[s.location_id].blocked and (s.expiry is None or s.expiry > self.now.date())

    def on_face(self, sku_id: int) -> int:
        f = self.skus[sku_id].face_id
        return sum(s.qty for s in self.by_loc[f].values() if s.sku_id == sku_id and self.usable(s)) if f else 0

    # -- helpers -------------------------------------------------------------------------------
    def log(self, kind: str, message: str, entity: str = "", entity_id: int | None = None, actor: str = "system") -> None:
        S.log(self.db, self.now, kind, message, entity, entity_id, actor)

    def alert(self, kind: str, message: str, entity: str = "", entity_id: int | None = None, severity: str = "amber", options: list | None = None) -> M.Alert | None:
        """Raise an alert once: an open one about the same thing is brought up to date instead."""
        old = self.db.scalars(select(M.Alert).where(M.Alert.status == "open", M.Alert.kind == kind, M.Alert.entity == entity, M.Alert.entity_id == entity_id)).first()
        if old:
            old.message, old.severity, old.options = message, severity, options or []
            return old
        a = M.Alert(ts=self.now, kind=kind, severity=severity, entity=entity, entity_id=entity_id, message=message, options=options or [])
        self.db.add(a)
        self.db.flush()
        return a

    def clear_alerts(self, kind: str, entity_id: int | None, outcome: str = "") -> None:
        for a in self.db.scalars(select(M.Alert).where(M.Alert.status == "open", M.Alert.kind == kind, M.Alert.entity_id == entity_id)):
            a.status, a.outcome = "gone", outcome

    def sec(self, t: datetime) -> float:
        return (t - self.now).total_seconds()

    def at(self, s: float) -> datetime:
        return self.now + timedelta(seconds=round(s))

    def shift_of(self, w: M.Worker, day=None) -> tuple[datetime, datetime]:
        day = day or self.now.date()
        mid = datetime(day.year, day.month, day.day)
        end = w.shift_end + (w.extra_min if w.extra_on == day else 0)
        return mid + timedelta(minutes=w.shift_start), mid + timedelta(minutes=end)

    def break_of(self, w: M.Worker, day=None) -> tuple[datetime, datetime]:
        a, _ = self.shift_of(w, day)
        m = (w.shift_end - w.shift_start) // 2 - 15 + (w.id % 3 - 1) * 20  # staggered, so an area never empties at once
        b = a + timedelta(minutes=m)
        return b, b + timedelta(minutes=30)

    def on_shift(self, w: M.Worker) -> bool:
        a, b = self.shift_of(w)
        return a <= self.now < b and w.off_on != self.now.date()

    def on_break(self, w: M.Worker) -> bool:
        a, b = self.break_of(w)
        return a <= self.now < b

    def pt_of(self, w: M.Worker) -> Pt:
        return Pt(w.x, w.y, w.aisle)

    def miss_cost(self, priority: int) -> float:
        return {1: self.cfg.miss_1, 2: self.cfg.miss_2}.get(priority, self.cfg.miss_3)

    def left_to_plan(self, ln: M.OrderLine) -> int:
        return ln.qty - ln.firm

    def stage_pt(self, o: M.Order) -> Pt:
        d = self.departures.get(o.departure_id)
        door = self.doors.get(d.door_id) if d and d.door_id else None
        return Pt(door.x, self.places["stage"].y) if door else self.places["stage"]

    def dirty(self, why: str) -> None:
        new = re.compile(r"(\d+) new orders?")
        a, b = new.search(self.st.dirty or ""), new.fullmatch(why)
        if a and b:  # say "10 new orders", not "3 new orders, 4 new orders, 3 new orders"
            n = int(a[1]) + int(b[1])
            self.st.dirty = f"{self.st.dirty[:a.start()]}{n} new orders{self.st.dirty[a.end():]}"
            return
        if not self.st.dirty:
            self.st.dirty = why[:200]
        elif why not in self.st.dirty and not self.st.dirty.endswith("more changes"):
            self.st.dirty = f"{self.st.dirty}, {why}" if len(self.st.dirty) + len(why) < 110 else f"{self.st.dirty} and more changes"
