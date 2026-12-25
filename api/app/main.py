"""Gehirn WMS API: start-up, the clock, orders and the plan. The other screens have their own modules."""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from fastapi import Body, Depends, FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import auth, config, floor, orders, rules, tenant, warehouse, world
from . import db as dbm
from . import models as M
from . import services as S
from .core import bad, change, iso, order_row, task_row, who, write
from .glossary import GLOSSARY
from .ops import ops
from .reports import day_numbers
from .runtime import hub, sim_dict, snapshot
from .services import LOCK
from .world import KIND, SKILLS, World


def init_db(reset: bool = False) -> None:
    """Create the tables, and add new columns to the ones already there. ``reset`` empties the database (tests only)."""
    if reset:
        dbm.Base.metadata.drop_all(dbm.engine)
        world.forget()
        auth._cache.clear()
        hub.reset()
    dbm.check_owned()
    dbm.Base.metadata.create_all(dbm.engine)
    added = dbm.add_missing_columns()
    if added:
        print("Database updated in place, columns added: " + ", ".join(added), flush=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    if config.BACKGROUND_CLOCK:
        hub.start()
    yield


app = FastAPI(title="Gehirn WMS", version="1.0.0", lifespan=lifespan, dependencies=[Depends(auth.gate)],
              description="Warehouse management that decides: when and how to pick, where to store, who does what next. Everything is planned again when something changes.")
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"], expose_headers=["Content-Disposition"])
app.include_router(auth.router)
get_db = dbm.get_db


@app.exception_handler(ValueError)
@app.exception_handler(TypeError)
async def bad_value(_request, exc):
    """A value of the wrong kind in a request is the caller's mistake, not a crash."""
    from fastapi.responses import JSONResponse

    return JSONResponse(status_code=400, content={"detail": str(exc)[:300] or "A value in the request has the wrong type."})


# ----------------------------------------------------------------------------- meta and the clock
@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/glossary")
def glossary():
    return GLOSSARY


@app.get("/api/meta")
def meta(db: Session = Depends(get_db)):
    co = S.company(db)
    s = co.settings or {}
    lay = s.get("layout") or {}
    return {"company": co.name, "source": s.get("source", "sample"), "sim": sim_dict(S.sim(db)), "glossary": GLOSSARY, "kinds": KIND, "skills": SKILLS, "routes": s.get("routes", []),
            "layout": {"front": lay.get("front"), "back": lay.get("back"), "xs": lay.get("xs"), "places": lay.get("places"), "width": lay.get("width"), "bays": lay.get("bays")},
            "doors": [{"id": d.id, "name": d.name, "kind": d.kind, "x": d.x, "y": d.y, "chilled": d.chilled} for d in db.scalars(select(M.Door).where(M.Door.active.is_(True)).order_by(M.Door.id))],
            "customers": [{"id": c.id, "code": c.code, "name": c.name, "channel": c.channel, "priority": c.priority, "route": c.route} for c in db.scalars(select(M.Customer).order_by(M.Customer.name))],
            "workers": [{"id": x.id, "name": x.name, "skills": x.skills} for x in db.scalars(select(M.Worker).where(M.Worker.active.is_(True)).order_by(M.Worker.id))]}


@app.get("/api/map")
def floor_map(db: Session = Depends(get_db)):
    """The pick locations and racks, for drawing the floor. One row for each bay: aisle, x, y, zone and how busy it is."""
    lines = dict(db.execute(select(M.Sku.face_id, M.Sku.lines_day).where(M.Sku.face_id.is_not(None))).all())
    full = {i for (i,) in db.execute(select(M.Stock.location_id).distinct())}
    bays: dict[tuple, dict] = {}
    for l in db.execute(select(M.Location.id, M.Location.aisle, M.Location.bay, M.Location.x, M.Location.y, M.Location.zone, M.Location.kind, M.Location.hazmat).where(M.Location.kind.in_(("case", "each", "reserve")))):
        b = bays.setdefault((l.aisle, l.bay), {"aisle": l.aisle, "bay": l.bay, "x": l.x, "y": l.y, "zone": l.zone, "shelf": False, "hazmat": l.hazmat, "lines": 0.0, "n": 0, "used": 0})
        b["shelf"] = b["shelf"] or l.kind == "each"
        b["lines"] = round(b["lines"] + (lines.get(l.id) or 0), 1)
        b["n"] += 1
        b["used"] += l.id in full
    return list(bays.values())


@app.get("/api/live")
def live(db: Session = Depends(get_db)):
    hub.touch(tenant.current())  # keeps the clock moving for browsers that cannot hold a websocket
    return snapshot(db, include_events=False)


def not_live(st: M.SimState) -> None:
    if S.live(st):
        bad("The warehouse runs for real. Leave live mode first, on the Your data screen.", 409)


@app.post("/api/sim/control")
def sim_control(body: dict = Body(...)):
    with write() as db:
        st = S.sim(db)
        not_live(st)
        if "running" in body:
            st.running = bool(body["running"])
        if "speed" in body:
            sp = float(body["speed"])
            if not 1 <= sp <= 3600:
                bad("Speed must be between 1x and 3600x.")
            st.speed = sp
        return sim_dict(st)


@app.post("/api/sim/step")
def sim_step(body: dict = Body(default={})):
    minutes = float(body.get("minutes", 60))
    if not 0 < minutes <= 1440:
        bad("Step between 1 minute and 24 hours at a time.")
    left = minutes
    while left > 0:  # an hour at a time, so other people get a turn in between
        with write() as db:
            not_live(S.sim(db))
            floor.advance(db, min(60.0, left))
            out = sim_dict(S.sim(db))
        left -= 60.0
    return out


@app.post("/api/sim/reset")
def sim_reset(body: dict = Body(default={})):
    """Back to the first morning. Accounts, uploads and settings stay."""
    with write() as db:
        not_live(S.sim(db))
        warehouse.restart(db, seed_value=body.get("seed"))
        st = S.sim(db)
        st.running = bool(body.get("running", False))
        S.log(db, st.now, "restart", "The warehouse was restarted from its first morning.", actor=who())
        return sim_dict(st)


@app.websocket("/ws")
async def ws(sock: WebSocket):
    """Live updates for one company. The browser's first message is ``{"token": ...}``."""
    await sock.accept()
    cid = None
    try:
        first = await asyncio.wait_for(sock.receive_text(), timeout=10)
        try:
            token = json.loads(first).get("token")
        except (ValueError, AttributeError):
            token = None
        p = await asyncio.to_thread(auth.from_token, token)
        if p is None or not p.staff:
            await sock.close(code=4401)
            return
        cid = p.company_id
        hub.join(cid, sock)
        while True:
            await sock.receive_text()
            hub.touch(cid)
    except (WebSocketDisconnect, asyncio.TimeoutError):
        pass
    except Exception:
        pass
    finally:
        if cid is not None:
            hub.leave(cid, sock)


# ----------------------------------------------------------------------------- settings
@app.get("/api/settings")
def settings(db: Session = Depends(get_db)):
    from wms_engine.standards import STANDARDS

    st = S.sim(db)
    own = (st.settings or {}).get("standards") or {}
    return {"rules": rules.spec(st.settings), "standards": [{"key": k, "standard": v[0], "value": own.get(k, v[0]), "unit": v[1], "group": v[2], "label": v[3]} for k, v in STANDARDS.items()]}


@app.patch("/api/settings")
def set_settings(body: dict = Body(...)):
    """Change rules or labor standards; the plan is made again with them."""
    from wms_engine.standards import DEFAULTS as STD

    std = body.pop("standards", None)
    clean = {k: rules.check(k, v) for k, v in body.items()}
    with write() as db:
        st = S.sim(db)
        new = {**(st.settings or {}), **clean}
        if std is not None:
            mine = dict(new.get("standards") or {})
            for k, v in std.items():
                if k not in STD:
                    bad(f"There is no labor standard called {k}.")
                if v is None:
                    mine.pop(k, None)
                    continue
                v = float(v)
                if not 0 < v <= 3600:
                    bad("A labor standard is a number above 0.")
                mine[k] = v
            new["standards"] = mine
        st.settings = new
        labels = [rules.BY_KEY[k][3] for k in clean] + (["labor standards"] if std is not None else [])
        S.log(db, st.now, "settings", "Settings changed: " + ", ".join(labels) + ".", actor=who())
        db.flush()
    if set(clean) - {"autopilot", "surprises", "sample_feed", "auto_replan", "counts_day", "service"} or std is not None:
        with change("Settings changed: " + ", ".join(labels)):
            pass
    with dbm.session_scope() as db:
        return {"sim": sim_dict(S.sim(db)), **settings(db)}


# ----------------------------------------------------------------------------- the control tower
@app.get("/api/tower")
def tower(db: Session = Depends(get_db)):
    """The numbers at the top of the first screen, and what needs attention."""
    st = S.sim(db)
    now = st.now
    mid = datetime(now.year, now.month, now.day)
    today = day_numbers(db, mid, now + timedelta(seconds=1))
    done = db.scalar(select(func.count()).select_from(M.Order).where(M.Order.packed_at >= mid, M.Order.status.in_(("packed", "loaded", "shipped")))) or 0
    today["cost_done"] = round(today["labor_cost"] / done, 2) if done else None  # orders finished, not only those that left
    plan = db.scalars(select(M.Plan).order_by(M.Plan.id.desc())).first()
    deps = []
    rows = db.execute(select(M.Order.departure_id, M.Order.status, func.count()).where(M.Order.status.in_(("open", "working", "packed", "loaded"))).group_by(M.Order.departure_id, M.Order.status)).all()
    by: dict[int, dict] = {}
    for d, s, n in rows:
        by.setdefault(d, {})[s] = n
    late = dict(db.execute(select(M.Order.departure_id, func.count()).where(M.Order.status.in_(("open", "working")), M.Order.eta > M.Order.due).group_by(M.Order.departure_id)).all())
    for d in db.scalars(select(M.Departure).where(M.Departure.status == "open").order_by(M.Departure.leaves).limit(14)):
        c = by.get(d.id, {})
        n = sum(c.values())
        if n:
            deps.append({"id": d.id, "route": d.route, "carrier": d.carrier, "kind": d.kind, "leaves": iso(d.leaves), "orders": n, "ready": c.get("loaded", 0) + c.get("packed", 0), "late": late.get(d.id, 0), "held_min": d.held_min})
    tasks = [{"kind": k, "status": s, "n": n} for k, s, n in db.execute(select(M.Task.kind, M.Task.status, func.count()).where(M.Task.status.in_(("planned", "released", "active"))).group_by(M.Task.kind, M.Task.status))]
    return {"today": today, "plan": plan_row(plan) if plan else None, "departures": deps[:8], "tasks": tasks,
            "alerts": [alert_row(a) for a in db.scalars(select(M.Alert).where(M.Alert.status == "open").order_by(M.Alert.severity.desc(), M.Alert.id.desc()).limit(40))],
            "docks": db.scalar(select(func.count()).select_from(M.Task).where(M.Task.kind == "putaway", M.Task.status == "released")) or 0}


def alert_row(a: M.Alert) -> dict:
    return {"id": a.id, "ts": iso(a.ts), "kind": a.kind, "severity": a.severity, "entity": a.entity, "entity_id": a.entity_id, "message": a.message, "options": a.options or []}


@app.post("/api/alerts/{aid}")
def answer_alert(aid: int, body: dict = Body(...)):
    """Act on an alert with one of its options, or ``dismiss`` it."""
    key = str(body.get("option") or "")
    with LOCK, dbm.session_scope() as db:
        floor.catch_up(db)
        w = World(db)
        a = db.get(M.Alert, aid)
        if a is None or a.status != "open":
            bad("This alert is already closed.", 404)
        opt = next((o for o in a.options or [] if o["key"] == key), None)
        if key != "dismiss" and opt is None:
            bad("Choose one of the options.")
        o = w.orders.get(a.entity_id) if a.entity == "order" else None
        if key == "left" and a.entity_id in w.departures:
            floor.depart(w, w.departures[a.entity_id])
        elif key == "back" and (t := w.tasks.get(a.entity_id)) and t.status == "active":
            floor.sign_off(w, w.workers[t.worker_id])
        elif key == "ship_short" and o:
            floor.ship_short(w, o, who())
        elif key == "rush" and o:
            orders.rush(w, o)
        elif key in ("wait", "next_truck") and o:
            orders.move_truck(w, o)
        a.status, a.outcome = "done", opt["label"] if opt else "Dismissed"
        if key != "dismiss":
            from . import planner

            planner.replan(w, f"{opt['label']}: {o.number if o else a.kind}", auto=False)
        floor.settle_now(db, w)
    return {"ok": True}


@app.get("/api/events")
def events(db: Session = Depends(get_db), limit: int = Query(60, le=500), entity: str | None = None, entity_id: int | None = None, kind: str | None = None):
    q = select(M.Event).order_by(M.Event.ts.desc(), M.Event.id.desc()).limit(limit)
    if entity:
        q = q.where(M.Event.entity == entity)
    if entity_id:
        q = q.where(M.Event.entity_id == entity_id)
    if kind:
        q = q.where(M.Event.kind == kind)
    return [{"id": e.id, "ts": iso(e.ts), "kind": e.kind, "entity": e.entity, "entity_id": e.entity_id, "actor": e.actor, "message": e.message} for e in db.scalars(q)]


# ----------------------------------------------------------------------------- the plan
def plan_row(p: M.Plan) -> dict:
    return {"id": p.id, "ts": iso(p.ts), "trigger": p.trigger, "auto": p.auto, "kpis": p.kpis, "before": p.before, "changes": p.changes, "seconds": p.seconds}


@app.get("/api/plans")
def plans(db: Session = Depends(get_db), limit: int = Query(40, le=200)):
    return [plan_row(p) for p in db.scalars(select(M.Plan).order_by(M.Plan.id.desc()).limit(limit))]


@app.post("/api/plans")
def plan_now():
    """Make the plan again now, with more computing time than the automatic runs."""
    with LOCK, dbm.session_scope() as db:
        floor.catch_up(db)
        w = World(db)
        from . import planner

        p = planner.replan(w, f"Asked for by {who()}", auto=False, budget=2 * config.PLAN_SECONDS)
        ops.watch(w)
        floor.settle_now(db, w)
        return plan_row(p)


@app.get("/api/schedule")
def schedule(db: Session = Depends(get_db)):
    """Who does what: every person with their finished, current and planned work of today."""
    st = S.sim(db)
    mid = datetime(st.now.year, st.now.month, st.now.day)
    ts = list(db.scalars(select(M.Task).where(or_(M.Task.status.in_(("planned", "released", "active")), M.Task.end >= mid))))
    mine: dict[int, list] = {}
    rest = []
    for t in ts:
        if t.status == "cancelled":
            continue
        if t.worker_id and (t.start or t.plan_start):
            a, b = t.start or t.plan_start, t.end or t.plan_end
            if a < mid + timedelta(days=1):
                mine.setdefault(t.worker_id, []).append({"id": t.id, "number": t.number, "kind": t.kind, "status": t.status, "a": iso(a), "b": iso(b), "due": iso(t.due), "n": len((t.data or {}).get("orders", ())), "fixed": t.fixed,
                                                         "late": bool(t.due and b and b > t.due and t.kind in ("case", "each", "pallet"))})
        elif t.status != "done":
            rest.append(task_row(t, {}))
    people = []
    for x in db.scalars(select(M.Worker).where(M.Worker.active.is_(True)).order_by(M.Worker.shift_start, M.Worker.id)):
        people.append({"id": x.id, "name": x.name, "skills": x.skills, "shift": [iso(mid + timedelta(minutes=x.shift_start)), iso(mid + timedelta(minutes=x.shift_end + (x.extra_min if x.extra_on == mid.date() else 0)))],
                       "out": x.off_on == mid.date(), "pace": x.pace, "tasks": sorted(mine.get(x.id, []), key=lambda t: t["a"])})
    return {"now": iso(st.now), "people": people, "unassigned": rest[:100],
            "departures": [{"route": d.route, "leaves": iso(d.leaves)} for d in db.scalars(select(M.Departure).where(M.Departure.leaves >= mid, M.Departure.leaves < mid + timedelta(days=1)).order_by(M.Departure.leaves))]}


from . import billing, data_api, floor_api, kits, labor_api, link_api, print_api, records, reports, stock_api, trial, work_api  # noqa: E402

for _r in (orders.router, work_api.router, stock_api.router, labor_api.router, floor_api.router, link_api.router, link_api.open_router, data_api.router, kits.router, records.router, reports.router, billing.router, trial.router, print_api.router):
    app.include_router(_r)
