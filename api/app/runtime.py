"""The background clock: ticks the simulation and pushes live updates to browsers."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select

from . import config, floor, tenant
from . import db as dbm
from . import models as M
from . import services as S
from .services import LOCK
from .world import World

TICK_SECONDS = 0.5
MAX_STEP_MIN = 30.0
PHONE_SECONDS = 300  # in the simulation, a floor screen that was closed this long ago hands its work back to it


class Hub:
    """Keeps every company's clock moving while someone from that company is looking, and sends them the updates."""

    def __init__(self) -> None:
        self.clients: dict[int, set] = {}  # company id -> open websockets
        self.seen: dict[int, float] = {}  # company id -> when a browser last asked for live data
        self.last_tick: dict[int, float] = {}
        self.idle: dict[int, int] = {}
        self.errors: dict[int, str] = {}
        self.phones: dict[int, dict[int, float]] = {}  # company id -> person -> when their floor screen last asked for work
        self.task: asyncio.Task | None = None
        self.swept = 0.0

    def join(self, company_id: int, ws) -> None:
        self.clients.setdefault(company_id, set()).add(ws)
        self.touch(company_id)

    def leave(self, company_id: int, ws) -> None:
        group = self.clients.get(company_id)
        if group:
            group.discard(ws)
            if not group:
                self.clients.pop(company_id, None)
                self.touch(company_id)

    def touch(self, company_id: int) -> None:
        self.seen[company_id] = time.monotonic()

    def phone(self, company_id: int, worker_id: int) -> None:
        self.phones.setdefault(company_id, {})[worker_id] = time.monotonic()

    def silent(self, db, company_id: int) -> list[int]:
        """People whose floor screen was closed without signing off."""
        now = time.monotonic()
        if company_id not in self.phones:  # after a server restart: everybody signed in gets a fresh start
            self.phones[company_id] = {i: now for i in db.scalars(select(M.Worker.id).where(M.Worker.manual.is_(True)))}
        return [i for i, t in self.phones[company_id].items() if now - t > PHONE_SECONDS]

    def reset(self) -> None:
        for d in (self.clients, self.seen, self.last_tick, self.idle, self.errors, self.phones):
            d.clear()

    def forget(self, company_id: int) -> None:
        for d in (self.seen, self.last_tick, self.idle, self.errors, self.phones):
            d.pop(company_id, None)

    def active(self) -> list[int]:
        """Companies with a browser open now, or one that asked for live data in the last couple of minutes."""
        now = time.monotonic()
        for cid in [c for c, t in self.seen.items() if now - t > config.IDLE_PAUSE_SECONDS and c not in self.clients]:
            self.forget(cid)
        return sorted(set(self.clients) | set(self.seen))

    async def broadcast(self, company_id: int, payload: dict) -> None:
        group = self.clients.get(company_id)
        if not group:
            return
        msg = json.dumps(payload, default=str)
        for ws in list(group):
            try:
                await ws.send_text(msg)
            except Exception:
                self.leave(company_id, ws)

    def start(self) -> None:
        if self.task is None or self.task.done():
            self.task = asyncio.get_event_loop().create_task(self._loop())

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(TICK_SECONDS)
            for cid in self.active():
                nowm = time.monotonic()
                elapsed = min(nowm - self.last_tick.get(cid, nowm - TICK_SECONDS), 2.0)
                try:
                    payload = await asyncio.to_thread(tick, cid, elapsed)
                    self.errors.pop(cid, None)
                except Exception as e:  # keep the clock alive; report on /api/sim
                    self.errors[cid] = f"{type(e).__name__}: {e}"
                    payload = None
                self.last_tick[cid] = time.monotonic()
                if payload is not None:
                    idle = self.idle[cid] = 0 if payload["sim"]["running"] else self.idle.get(cid, 0) + 1
                    if payload["sim"]["running"] or idle % 6 == 1 or payload["events"]:
                        await self.broadcast(cid, payload)
            if time.monotonic() - self.swept > 600:
                self.swept = time.monotonic()
                try:
                    await asyncio.to_thread(sweep)
                except Exception:
                    pass


hub = Hub()


def sweep() -> None:
    from . import auth

    with LOCK, tenant.writing(), dbm.session_scope() as db:
        auth.sweep(db)


def tick(company_id: int, elapsed: float) -> dict | None:
    with LOCK, tenant.use(company_id), tenant.writing():
        with dbm.session_scope() as db:
            try:
                st = S.sim(db)
            except RuntimeError:
                return None
            if S.live(st):
                floor.catch_up(db)
            elif st.running:
                quiet = hub.silent(db, company_id)
                if quiet:
                    w = World(db)
                    for i in quiet:
                        hub.phones[company_id].pop(i, None)
                        if i in w.workers and w.workers[i].manual:
                            floor.sign_off(w, w.workers[i])
                            w.log("signoff", f"The floor screen of {w.workers[i].name} was closed. The simulation carries on for them.", "worker", i)
                    floor.settle_now(db, w)
                floor.advance(db, min(MAX_STEP_MIN, st.speed * elapsed / 60.0))
            return snapshot(db)


def sim_dict(st: M.SimState) -> dict:
    return {"now": st.now.isoformat(), "start": st.start.isoformat(), "speed": st.speed, "running": st.running, "day": (st.now.date() - st.start.date()).days + 1,
            "settings": st.settings or {}, "dirty": st.dirty, "live": S.live(st), "error": hub.errors.get(st.company_id, "")}


def snapshot(db, include_events: bool = True) -> dict:
    """What the live screens show, small enough to send twice a second."""
    st = S.sim(db)
    now = st.now
    mid = datetime(now.year, now.month, now.day)
    active = {t.worker_id: t for t in db.scalars(select(M.Task).where(M.Task.status == "active"))}
    people = []
    for x in db.scalars(select(M.Worker).where(M.Worker.active.is_(True)).order_by(M.Worker.id)):
        t = active.get(x.id)
        minute = (now - mid).total_seconds() / 60
        on = x.shift_start <= minute < x.shift_end + (x.extra_min if x.extra_on == now.date() else 0) and x.off_on != now.date()
        brk = x.shift_start + (x.shift_end - x.shift_start) // 2 - 15 + (x.id % 3 - 1) * 20
        p = {"id": x.id, "name": x.name, "x": round(x.x, 1), "y": round(x.y, 1), "state": "working" if t else "out" if x.off_on == now.date() else "off" if not on else "break" if brk <= minute < brk + 30 else "free"}
        if t:
            p["task"] = {"id": t.id, "number": t.number, "kind": t.kind, "start": t.start.isoformat(), "end": t.end.isoformat() if t.end else None, "path": t.data.get("path") or [], "units": t.units, "lines": t.lines}
        people.append(p)
    orders = dict(db.execute(select(M.Order.status, func.count()).where(M.Order.status.in_(("open", "working", "packed", "loaded", "hold"))).group_by(M.Order.status)).all())
    orders["shipped"] = db.scalar(select(func.count()).select_from(M.Order).where(M.Order.status == "shipped", M.Order.shipped_at >= mid)) or 0
    late = db.scalar(select(func.count()).select_from(M.Order).where(M.Order.status.in_(("open", "working")), or_(M.Order.missed.is_(True), M.Order.eta > M.Order.due, M.Order.due < st.now))) or 0
    trucks = [{"id": i.id, "number": i.number, "supplier": i.supplier, "status": i.status, "door_id": i.door_id, "left": i.left, "pallets": i.pallets}
              for i in db.scalars(select(M.Inbound).where(M.Inbound.status.in_(("waiting", "unloading"))))]
    alerts = db.scalar(select(func.count()).select_from(M.Alert).where(M.Alert.status == "open")) or 0
    return {"type": "tick", "sim": sim_dict(st), "people": people, "orders": orders, "late": late, "trucks": trucks, "open_alerts": alerts, "events": S.drain_events() if include_events else []}
