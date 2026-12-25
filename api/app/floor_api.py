"""The phone or scanner screen of one person on the floor: the task to do now, stop by stop."""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from . import auth, floor, kits, planner
from . import db as dbm
from . import models as M
from . import services as S
from .core import bad, iso, task_row
from .services import LOCK
from .world import SKILLS, World

router = APIRouter(prefix="/api/floor", tags=["floor"])


def me_id(worker_id: int | None = Query(None)) -> int:
    """The person this request is for. An associate's own id always wins; office staff name one."""
    p = auth.principal()
    wid = p.worker_id if p.role == "associate" else worker_id
    if not wid:
        bad("Choose whose screen to open.", 403)
    return int(wid)


def _screen(w: World, wid: int) -> dict:
    x = w.workers.get(wid)
    if x is None:
        bad("This person is not on the team any more.", 404)
    mid = datetime(w.now.year, w.now.month, w.now.day)
    done = list(w.db.scalars(select(M.Task).where(M.Task.worker_id == wid, M.Task.status == "done", M.Task.end >= mid)))
    act, std = sum(t.actual_s for t in done), sum(t.std_s + t.empty_ft / 5 for t in done)
    a, b = w.shift_of(x)
    names = {x.id: x.name}
    t = w.tasks.get(x.task_id) if x.task_id else None
    nxt = sorted((t for t in w.tasks.values() if t.worker_id == wid and t.status in ("released", "planned")), key=lambda t: (-t.boost, t.plan_start or mid + timedelta(days=9)))[:4]
    cur = None
    if t is not None:
        cur = {**task_row(t, names), "data": {k: v for k, v in t.data.items() if k in ("stops", "from", "to", "sku", "name", "qty", "lpn", "door", "loc", "order", "trip", "options", "swap", "cross", "pallets", "number")}}
        if t.kind == "count":
            cur["expect"] = [{"stock_id": s.id, "sku": w.skus[s.sku_id].code, "name": w.skus[s.sku_id].name, "lot": s.lot} for s in w.by_loc[t.data["loc_id"]].values()]
        if t.kind == "each":  # every order has a tote of its own on the cart, numbered from 1
            tote = {o: n for n, o in enumerate(t.data["orders"], 1)}
            cur["data"]["stops"] = [{**s, "tote": tote.get(s["order_id"])} for s in t.data["stops"]]
        if t.kind == "load" and (o := w.orders.get(t.data["orders"][0])) and (dep := w.departures.get(o.departure_id)):
            cur["truck"] = {"route": dep.route, "carrier": dep.carrier, "leaves": iso(dep.leaves), "door": w.doors[dep.door_id].name if dep.door_id in w.doors else "", "customer": w.customers[o.customer_id].name}
        if t.kind == "receive":
            cur["data"]["pallets"] = [{"sku": w.skus[g["sku_id"]].code, "name": w.skus[g["sku_id"]].name, "qty": g["qty"], "lot": g.get("lot")} for g in t.data["pallets"]]
        if t.kind == "pack":
            cur["orders_"] = [{"id": o.id, "number": o.number, "ship_to": o.ship_to, "kits": kits.shown(o, w.skus), "items": [{"sku": w.skus[l.sku_id].code, "name": w.skus[l.sku_id].name, "qty": l.picked} for l in w.lines[o.id] if w.skus[l.sku_id].kind == "each" and l.picked]} for i in t.data["orders"] if (o := w.orders.get(i))]
            from wms_engine.cartonize import cartonize

            for r, i in zip(cur["orders_"], [i for i in t.data["orders"] if i in w.orders]):
                pieces = [(l.sku_id, l.picked, (k.l_in, k.w_in, k.h_in), k.lb) for l in w.lines[i] if (k := w.skus[l.sku_id]).kind == "each" and l.picked]
                r["boxes"] = [c.box.name for c in cartonize(pieces)] if pieces else []
    return {"now": iso(w.now), "running": w.st.running or w.live, "live": w.live, "worker": {"id": x.id, "name": x.name, "skills": [SKILLS[s] for s in x.skills], "manual": x.manual, "on": w.on_shift(x), "break": w.on_shift(x) and w.on_break(x), "start": iso(a), "end": iso(b)}, "task": cur, "next": [task_row(t, names) for t in nxt],
            "today": {"tasks": len(done), "lines": sum(t.lines for t in done), "units": sum(t.units for t in done), "perf": round(100 * std / act) if act > 300 else None, "miles": round(sum(t.feet + t.empty_ft for t in done) / 5280, 1)}}


@router.get("/me")
def me(wid: int = Depends(me_id), db: Session = Depends(dbm.get_db)):
    from .runtime import hub

    hub.touch(S.sim(db).company_id)
    hub.phone(S.sim(db).company_id, wid)
    return _screen(World(db), wid)


@router.post("/{action}")
def act(action: str, body: dict = Body(default={}), wid: int = Depends(me_id)):
    """signin | signout | next | stop (one stop confirmed) | done | skip (cannot do it now) | report (something is wrong at a location)"""
    with LOCK, dbm.session_scope() as db:
        floor.catch_up(db)
        w = World(db)
        x = w.workers.get(wid)
        if x is None:
            bad("This person is not on the team any more.", 404)
        t = w.tasks.get(x.task_id) if x.task_id else None
        if action == "signin":
            x.manual = True  # from now on this person confirms their own work
            if t is not None:
                t.end = None
        elif action == "signout":
            floor.sign_off(w, x)
        elif action == "next":
            if t is None:
                n = floor.next_for(w, x)
                if n is None:
                    bad("Nothing is waiting for you right now. New work shows up here by itself.", 409)
                x.manual = True
                floor.start_task(w, x, n)
        elif action == "stop":
            if t is None or t.kind not in ("case", "each"):
                bad("There is no trip to confirm.", 409)
            i, q = int(body.get("index", -1)), int(body.get("qty", -1))
            stops = t.data["stops"]
            if not 0 <= i < len(stops) or not 0 <= q <= stops[i]["qty"]:
                bad("Enter how many you picked.")
            stops[i]["got"] = q
            x.x, x.y, x.aisle = stops[i]["x"], stops[i]["y"], stops[i]["aisle"]
            flag_modified(t, "data")
        elif action == "done":
            if t is None:
                bad("There is no task to finish.", 409)
            got = None
            if t.kind in ("case", "each"):
                got = {}
                for s in t.data["stops"]:
                    got[str(s["line_id"])] = s.get("got", s["qty"])
            elif t.kind == "count":
                got = {str(k): int(v) for k, v in (body.get("counts") or {}).items()}
            elif t.kind == "receive":
                got = {}
                for n, p in enumerate((body.get("pallets") or [])[:len(t.data["pallets"])]):
                    q, st = int(p.get("qty", 0)), str(p.get("status") or "")
                    if not 0 <= q <= 100000 or st not in ("", "available", "damaged"):
                        bad("Enter how many came off, and whether they are damaged.")
                    got[str(n)] = {"qty": q, "status": "damaged" if st == "damaged" else ""}
            t.end = w.now
            floor.finish_task(w, t, x.name, got)
            if w.st.dirty:
                planner.replan(w, w.st.dirty, auto=True)
        elif action == "skip":
            if t is None:
                bad("There is no task to put back.", 409)
            from .ops import ops

            ops.put_back(w, t)
            t.boost = -1
            w.log("skip", f"{x.name} put {t.number} back: {str(body.get('reason') or 'no reason given')[:120]}.", "task", t.id, x.name)
        elif action == "report":  # something is wrong at a location: count it soon, or tell the office
            code, note = str(body.get("loc") or "").strip().upper(), " ".join(str(body.get("note") or "").split())[:200]
            l = next((l for l in w.locs.values() if l.code.upper() == code), None)
            if l is None:
                bad(f"There is no location {code or 'without a code'}. Scan its label or type it as printed.")
            if body.get("what") == "count":
                if floor.add_count(w, l.id, f"{x.name} says the stock here is not right{': ' + note if note else ''}.", urgent=True) is None:
                    bad(f"{l.code} is already on the list to be counted.", 409)
            else:
                if not note:
                    bad("Say in a few words what is wrong.")
                w.alert("report", f"{x.name} at {l.code}: {note}", "location", l.id)
            w.log("report", f"{x.name} reported {l.code}{': ' + note if note else ''}.", "location", l.id, x.name)
        else:
            bad("Unknown action.", 404)
        floor.settle_now(db, w)
        return _screen(w, wid)
