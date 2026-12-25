"""Try a day: run the rest of the day in a private copy of the warehouse, once as it is and once with a change.

The copy is an in-memory database that only this run sees, under a company number of its own, so the same planner and the
same floor code do the work and nothing real is touched. Both runs get the same orders, people and true walking speeds;
what differs is the change. Made-up trouble is off in both.
"""
from __future__ import annotations

import itertools
import random
import threading
import time
from datetime import datetime, timedelta

from fastapi import APIRouter, Body, Depends
from sqlalchemy import create_engine, func, insert, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from . import floor, rules, tenant, world
from . import db as dbm
from . import models as M
from . import services as S
from .core import bad, iso
from .reports import day_numbers
from .services import LOCK

router = APIRouter(tags=["trial"])
RULES = ("pick_each", "each_orders", "pick_case", "case_orders", "route", "release", "interleave", "crossdock")
# the tables a day needs; accounts, keys and history stay out of the copy
COPIED = {m.__tablename__ for m in (M.SimState, M.Location, M.Door, M.Customer, M.Sku, M.Stock, M.Worker, M.Order, M.OrderLine, M.Task, M.Departure, M.Inbound)}
_ids = itertools.count(1_000_000_000)
_jobs: dict[int, dict] = {}
_one = threading.Semaphore(1)  # one trial at a time for the whole server: it is heavy work


def snapshot(db: Session, cid: int) -> dict[str, list[dict]]:
    """Everything needed to run on from this moment, as plain rows."""
    out = {"company": [dict(r) for r in db.execute(select(M.Company.__table__).where(M.Company.__table__.c.id == cid)).mappings()]}
    live = select(M.Order.__table__.c.id).where(M.Order.__table__.c.company_id == cid, M.Order.__table__.c.status.not_in(("shipped", "cancelled")))
    for t in dbm.Base.metadata.sorted_tables:
        if t.name not in COPIED:
            continue
        q = select(t).where(t.c.company_id == cid)
        if t.name == M.Order.__tablename__:
            q = q.where(t.c.status.not_in(("shipped", "cancelled")))
        elif t.name == M.OrderLine.__tablename__:
            q = q.where(t.c.order_id.in_(live))
        elif t.name == M.Task.__tablename__:
            q = q.where(t.c.status.in_(world.LIVE))
        elif t.name == M.Departure.__tablename__:
            q = q.where(t.c.status == "open")
        elif t.name == M.Inbound.__tablename__:
            q = q.where(t.c.status.in_(("due", "waiting", "unloading")))
        out[t.name] = [dict(r) for r in db.execute(q).mappings()]
    return out


def _change(rows: dict[str, list[dict]], what: dict) -> None:
    """Put the change into the copied rows."""
    st = rows[M.SimState.__tablename__][0]
    now, r = st["now"], random.Random(st["seed"])
    st["settings"] = {**(st["settings"] or {}), **what["rules"]}
    people, tasks, orders, lines = (rows[m.__tablename__] for m in (M.Worker, M.Task, M.Order, M.OrderLine))
    gone = set(what["out"])
    for x in people:
        if x["id"] in gone:
            x["active"], x["task_id"], x["free_at"] = False, None, None
    for t in tasks:
        if t["worker_id"] in gone:
            t["worker_id"], t["fixed"] = None, False
            if t["status"] == "active":
                t["status"], t["start"], t["end"] = "released", None, None
    top = max((x["id"] for x in people), default=0)
    for e in what["extra"]:
        for _ in range(e["n"]):
            top += 1
            like = dict(people[0])
            people.append({**like, "id": top, "code": f"X{top}", "name": f"Extra {top}", "skills": [e["skill"]], "shift_start": e["start"] * 60, "shift_end": min(1439, e["end"] * 60), "wage": what["wage"], "pace": 1.0, "true_pace": 1.0,
                           "task_id": None, "free_at": None, "off_on": None, "extra_min": 0, "extra_on": None, "manual": False, "active": True, "temp": True, "aisle": 0})
    if what["volume"] != 100:
        pool = [o for o in orders if o["status"] in ("future", "open") and o["due"] <= what["until"]]
        n = round(len(pool) * abs(what["volume"] - 100) / 100)
        if what["volume"] < 100:
            drop = {o["id"] for o in r.sample([o for o in pool if o["status"] == "future"], min(n, sum(o["status"] == "future" for o in pool)))}
            orders[:] = [o for o in orders if o["id"] not in drop]
            lines[:] = [l for l in lines if l["order_id"] not in drop]
        else:
            by: dict[int, list] = {}
            for l in lines:
                by.setdefault(l["order_id"], []).append(l)
            oid, lid = max(o["id"] for o in orders), max(l["id"] for l in lines)
            for o in r.choices(pool, k=n) if pool else []:
                oid += 1
                at = o["created"] + timedelta(minutes=r.randint(-15, 15)) if o["status"] == "future" else now + timedelta(minutes=1)
                orders.append({**o, "id": oid, "number": f"MORE{oid}", "status": "future", "created": max(at, now + timedelta(minutes=1)), "eta": None})
                for l in by.get(o["id"], []):
                    lid += 1
                    lines.append({**l, "id": lid, "order_id": oid, "face_qty": 0, "pallet_qty": 0, "short": 0, "firm": 0, "picked": 0})
    if what["earlier"]:
        cut = timedelta(minutes=what["earlier"])
        moved = {}
        for d in rows[M.Departure.__tablename__]:
            if d["leaves"] - cut > now + timedelta(minutes=30):
                d["leaves"] -= cut
                moved[d["id"]] = True
        for o in orders:
            if o["departure_id"] in moved:
                o["due"] -= cut
                o["promised"] -= cut


def run(rows: dict[str, list[dict]], what: dict | None, until: datetime, tell) -> dict:
    """Run one copy to ``until`` and measure it."""
    rows = {k: [dict(r) for r in v] for k, v in rows.items()}
    cid = next(_ids)
    st = rows[M.SimState.__tablename__][0]
    now = st["now"]
    st["settings"] = {k: v for k, v in {**(st["settings"] or {}), "surprises": False}.items() if k != "live"}
    st["dirty"], st["next_event"] = "A trial starts", None
    ends = {}
    for t in rows[M.Task.__tablename__]:
        if t["status"] == "active" and t["end"] is None:  # a real person has it: say they need the standard time
            t["end"] = ends[t["id"]] = now + timedelta(seconds=max(60, t["std_s"]))
    for x in rows[M.Worker.__tablename__]:
        x["manual"] = False
        x["free_at"] = ends.get(x["task_id"], x["free_at"])
    if what:
        _change(rows, what)
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        dbm.Base.metadata.create_all(eng)
        with eng.begin() as c:
            for t in dbm.Base.metadata.sorted_tables:
                part = rows.get(t.name)
                if part:
                    key = "id" if t.name == "company" else "company_id"
                    c.execute(insert(t), [{**r, key: cid} for r in part])
        with tenant.use(cid), tenant.writing(), dbm.SessionLocal(bind=eng) as db:
            at = now
            while at < until:
                step = min(30.0, (until - at).total_seconds() / 60)
                floor.advance(db, step)
                db.commit()
                at += timedelta(minutes=step)
                tell(min(1.0, (at - now) / (until - now)))
                time.sleep(0.02)  # let the live warehouse have a turn
            d = day_numbers(db, now, until)
            kinds = d.pop("kinds")
            paid = 0.0
            over = S.cfg(db).overtime
            for x in db.scalars(select(M.Worker).where(M.Worker.active.is_(True))):
                day = now.date()
                while day <= until.date():
                    mid = datetime(day.year, day.month, day.day)
                    a, b = max(now, mid + timedelta(minutes=x.shift_start)), min(until, mid + timedelta(minutes=x.shift_end))
                    if b > a and x.off_on != day:
                        paid += (b - a).total_seconds() / 3600 * x.wage
                        if x.extra_on == day:
                            paid += x.extra_min / 60 * x.wage * over
                    day += timedelta(days=1)
            due = db.scalar(select(func.count()).select_from(M.Order).where(M.Order.status.not_in(("cancelled", "future", "hold")), M.Order.promised > now, M.Order.promised <= until)) or 0
            ok = db.scalar(select(func.count()).select_from(M.Order).where(M.Order.status == "shipped", M.Order.missed.is_(False), M.Order.promised > now, M.Order.promised <= until)) or 0
            last = db.scalar(select(func.max(M.Task.end)).where(M.Task.kind.in_(("case", "each", "pallet", "pack")), M.Task.status == "done"))
            trips = kinds.get("case", {}).get("tasks", 0) + kinds.get("each", {}).get("tasks", 0)
            return {"due": due, "on_time": ok, "missed": due - ok, "shipped": d["shipped"], "full": d["full"], "hours": d["hours"], "paid": round(paid), "lines_hour": d["lines_hour"], "trips": trips,
                    "miles": round(sum(k["feet"] + k["empty_ft"] for k in kinds.values()) / 5280, 1), "last": iso(last)}
    finally:
        with tenant.system():
            world.forget(cid)
            S.forget_company(cid)
        eng.dispose()


def _work(job: dict, rows: dict, what: dict, until: datetime) -> None:
    try:
        with _one:
            job["status"] = "running"

            def tell(base: float):
                def f(p: float) -> None:
                    job["progress"] = round(base + p / 2, 3)
                return f

            a = run(rows, None, until, tell(0.0))
            b = run(rows, what, until, tell(0.5))
            job |= {"status": "done", "progress": 1.0, "before": a, "after": b}
    except Exception as e:
        job |= {"status": "failed", "error": f"{type(e).__name__}: {e}"}


def _read(body: dict, db: Session) -> tuple[dict, list[str]]:
    """The change in a safe form, and in words."""
    cfg, words = S.cfg(db), []
    names = dict(db.execute(select(M.Worker.id, M.Worker.name).where(M.Worker.active.is_(True))).all())
    what = {"rules": {}, "out": [], "extra": [], "volume": 100, "earlier": 0, "wage": cfg.wage}
    for k, v in (body.get("rules") or {}).items():
        if k not in RULES:
            bad(f"{k} cannot be tried here.")
        try:
            v = rules.check(k, v)
        except ValueError as e:
            bad(str(e))
        if v != getattr(cfg, k):
            what["rules"][k] = v
            r = next(x for x in rules.spec({k: v}) if x["key"] == k)
            words.append(f"{r['label']}: {next((c['label'] for c in r['choices'] if c['value'] == v), v) if r['choices'] else 'on' if v is True else 'off' if v is False else v}")
    what["out"] = sorted({int(i) for i in body.get("out") or []} & set(names))
    if what["out"]:
        words.append("Without " + ", ".join(names[i] for i in what["out"]))
    if len(what["out"]) >= len(names):
        bad("Somebody has to be there.")
    for e in body.get("extra") or []:
        n, a, b = int(e.get("n") or 0), int(e.get("start") or 0), int(e.get("end") or 0)
        if n <= 0:
            continue
        if e.get("skill") not in world.SKILLS or n > 20 or not 0 <= a < b <= 24:
            bad("Extra people need a kind of work, and hours between 0 and 24.")
        what["extra"].append({"n": n, "skill": e["skill"], "start": a, "end": b})
        words.append(f"{n} more for {world.SKILLS[e['skill']].lower()}, {a}:00 to {b}:00")
    what["volume"] = int(body.get("volume") or 100)
    if not 50 <= what["volume"] <= 200:
        bad("Volume is between 50 and 200 percent.")
    if what["volume"] != 100:
        words.append(f"{abs(what['volume'] - 100)}% {'more' if what['volume'] > 100 else 'fewer'} orders")
    what["earlier"] = int(body.get("earlier") or 0)
    if not 0 <= what["earlier"] <= 240:
        bad("Trucks can leave up to four hours earlier.")
    if what["earlier"]:
        words.append(f"Trucks leave {what['earlier']} minutes earlier")
    if not words:
        bad("Change something first, so there is something to compare.")
    return what, words


@router.post("/api/trial")
def start(body: dict = Body(...)):
    """``{rules, out: [person], extra: [{n, skill, start, end}], volume, earlier}``. Runs in the background; ask ``GET /api/trial`` how far it is."""
    cid = tenant.current()
    old = _jobs.get(cid)
    if old and old["status"] in ("waiting", "running"):
        bad("A trial is running already. Wait for it to finish.", 409)
    with LOCK, dbm.session_scope() as db:
        floor.catch_up(db)
        what, words = _read(body, db)
        now = S.sim(db).now
        rows = snapshot(db, cid)
    mid = datetime(now.year, now.month, now.day)
    until = mid + timedelta(days=1 if now.hour < 17 else 2) - timedelta(seconds=1)
    what["until"] = until
    job = {"status": "waiting", "progress": 0.0, "words": words, "from": iso(now), "until": iso(until)}
    if len(_jobs) > 200:
        for k in [k for k, v in _jobs.items() if v["status"] in ("done", "failed")][:100]:
            _jobs.pop(k)
    _jobs[cid] = job
    threading.Thread(target=_work, args=(job, rows, what, until), daemon=True).start()
    return job


@router.get("/api/trial")
def state(db: Session = Depends(dbm.get_db)):
    return _jobs.get(tenant.current()) or {"status": "none", "tomorrow": S.sim(db).now.hour >= 17}
