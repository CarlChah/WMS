"""People: how many are needed when, who does what, how the work compares with the standards, and what if."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from wms_engine import labor as W

from . import db as dbm
from . import floor, planner
from . import models as M
from .core import bad, change, iso, task_row, who
from .ops import ops
from .seed import HOURS
from .services import LOCK
from .work_api import unit_hours
from .world import SKILLS, World

router = APIRouter(tags=["labor"])
WORKS = list(SKILLS)


def _profile(db: Session, now: datetime) -> list[float]:
    """Share of a day's online orders that comes in during each hour, from the last days, else a usual shape."""
    n = [0] * 24
    for (t,) in db.execute(select(M.Order.created).join(M.Customer, M.Customer.id == M.Order.customer_id).where(M.Customer.channel == "online", M.Order.status != "future", M.Order.created < datetime(now.year, now.month, now.day))):
        n[t.hour] += 1
    base = n if sum(n) >= 100 else HOURS
    return [v / sum(base) for v in base]


def day_need(w: World, day) -> tuple[dict[tuple[str, int], float], dict[str, float], str]:
    """Person-hours by kind of work and hour. Today: the plan plus what usually still comes in. Later days: the forecast."""
    today = w.now.date()
    hours = list(range(24))
    uh = unit_hours(w)
    chunks: list[tuple[str, float, float, float]] = []
    share = _profile(w.db, w.now)
    first = min((x.shift_start for x in w.workers.values()), default=360) // 60
    last = max((x.shift_end for x in w.workers.values()), default=1200) // 60 - 1
    if day == today:
        h0 = w.now.hour + w.now.minute / 60
        for t in w.tasks.values():
            left = t.std_s if t.status != "active" else max(0.0, (t.end - w.now).total_seconds()) if t.end else t.std_s / 2
            due = t.due or w.now + timedelta(hours=6)
            if due.date() > today and t.kind in ("case", "each", "pallet", "pack"):
                due = datetime(today.year, today.month, today.day, last)
            chunks.append((t.skill, left / 3600, h0, max(h0, min(last, (due - datetime(day.year, day.month, day.day)).total_seconds() / 3600 - 0.5))))
        rest = sum(share[int(h0):18])
        for k in w.skus.values():
            if k.kind == "each":
                q = W.forecast([float(v) for v in k.history[-28:]]) * rest
                for s, h in uh[k.id].items():
                    if s != "dock":
                        chunks.append((s, q * h, h0 + 1, last))
        for i in w.inbound.values():
            if i.status == "due" and i.appt.date() == day:
                a = max(h0, (i.appt - datetime(day.year, day.month, day.day)).total_seconds() / 3600)
                chunks += [("dock", i.left * 80 / 3600 + 0.07, a, a + 1), ("lift", i.left * 65 / 3600, a, a + 2)]
        hours = [h for h in range(int(h0), last + 1)]
        basis = "Open work, plus the online orders and deliveries still expected today."
    else:
        ahead = (day - today).days
        for k in w.skus.values():
            hist = [float(v) for v in k.history[-28:]]
            for _ in range(ahead - 1):
                hist.append(W.forecast(hist))
            q = W.forecast(hist)
            for s, h in uh[k.id].items():
                if k.kind == "case":
                    chunks.append((s, q * h * 0.75, first, 14 if s != "dock" else 16))
                    chunks.append((s, q * h * 0.25, 12, 17))
                else:
                    chunks.append((s, q * h, first, last))
        chunks.append(("dock", sum(1.0 for d in w.departures.values() if d.kind == "truck" and d.leaves.date() == day) * 0.6 or 3.0, 8, 18))
        chunks.append(("count", w.cfg.counts_day * w.std["count_loc"] / 3600 * 1.6, first, last))
        hours = list(range(first, last + 1))
        basis = "Forecast from the last four weeks of sales: same weekday, recent trend."
    need = W.need_by_hour(chunks, hours)
    tot: dict[str, float] = defaultdict(float)
    for (s, _h), v in need.items():
        tot[s] += v
    return need, tot, basis


def staffing(w: World, day, out_ids: set[int] | None = None, extra: list[dict] | None = None, factor: float = 1.0) -> dict:
    need, tot, basis = day_need(w, day)
    if factor != 1.0:
        need = {k: v * factor for k, v in need.items()}
        tot = {k: v * factor for k, v in tot.items()}
    hours = sorted({h for _, h in need})
    people, names = [], {}
    for x in w.workers.values():
        if (x.off_on == day) or (out_ids and x.id in out_ids):
            continue
        end = x.shift_end + (x.extra_min if x.extra_on == day else 0)
        hs = tuple(h for h in hours if x.shift_start <= h * 60 + 29 and end >= h * 60 + 30)
        if hs:
            people.append(W.Person(x.id, tuple(x.skills), hs, x.pace))
            names[x.id] = x.name
    for n, e in enumerate(extra or [], 1):
        hs = tuple(h for h in hours if e["start"] <= h < e["end"])
        if hs:
            people.append(W.Person(-n, tuple(e["skills"]), hs, 0.85))
            names[-n] = e.get("name") or f"Extra person {n}"
    s = W.staff(people, need, hours, WORKS, w.cfg.utilization / 100, time_limit=4.0)
    skill_of = {p.id: p.skills for p in people}
    rows = [{"id": pid, "name": names[pid], "usual": skill_of[pid][0], "hours": {str(h): k for h, k in sorted(hs.items())}} for pid, hs in s.assign.items()]
    have = {h: sum(1 for p in people if h in p.hours) for h in hours}
    short_total = sum(s.short.values())
    say = []
    by_skill: dict[str, list] = defaultdict(list)
    for (k, h), v in s.short.items():
        by_skill[k].append((h, v))
    for k, v in sorted(by_skill.items(), key=lambda t: -sum(x for _, x in t[1])):
        amount = sum(x for _, x in v)
        if amount >= 0.3:
            say.append({"kind": "short", "skill": k, "text": f"{SKILLS[k]} is {amount:.1f} person-hours short, from {min(h for h, _ in v):02d}:00. {max(1, round(amount / 4))} more half shift{'s' if amount > 6 else ''} would cover it."})
    spare = sum(v for v in s.spare.values() if v > 0)
    if short_total < 0.3 and spare > 8:
        say.append({"kind": "spare", "text": f"There are about {spare:.0f} person-hours more than the work needs. Good time for counts, re-slotting or training."})
    change_: dict[int, list] = {}
    for r in rows:
        ks = list(r["hours"].items())
        runs = []
        for h, k in ks:
            if not runs or runs[-1][1] != k:
                runs.append((int(h), k))
        if any(k != r["usual"] for _, k in runs):
            change_[r["id"]] = [f"{SKILLS[k].lower()} from {h:02d}:00" for h, k in runs]
    for pid, v in list(change_.items())[:8]:
        say.append({"kind": "move", "worker_id": pid, "text": f"{names[pid]}: {', then '.join(v)}."})
    if not say:
        say.append({"kind": "ok", "text": "The people on shift cover the work, everybody in their usual job."})
    return {"day": day.isoformat(), "hours": hours, "need": {k: [round(need.get((k, h), 0.0), 2) for h in hours] for k in WORKS}, "total": {k: round(v, 1) for k, v in tot.items()}, "have": [have[h] for h in hours],
            "work_h": round(sum(tot.values()), 1), "staff_h": round(sum(have.values()) * w.cfg.utilization / 100, 1), "assign": rows, "short": [{"skill": k, "hour": h, "hours": v} for (k, h), v in sorted(s.short.items(), key=lambda t: t[0][1])],
            "short_h": round(short_total, 1), "say": say, "basis": basis, "status": s.status}


@router.get("/api/labor")
def labor(db: Session = Depends(dbm.get_db), day: int = Query(0, ge=0, le=6)):
    """Need against people for one day, with the best assignment of people to work."""
    w = World(db)
    d = (w.now + timedelta(days=day)).date()
    out = staffing(w, d)
    mid = datetime(d.year, d.month, d.day)
    out["people"] = [{"id": x.id, "code": x.code, "name": x.name, "skills": x.skills, "start": iso(mid + timedelta(minutes=x.shift_start)), "end": iso(mid + timedelta(minutes=x.shift_end + (x.extra_min if x.extra_on == d else 0))), "extra_min": x.extra_min if x.extra_on == d else 0, "out": x.off_on == d, "pace": x.pace, "wage": x.wage,
                      "manual": x.manual, "on": w.on_shift(x), "break": w.on_shift(x) and w.on_break(x), "task": task_row(w.tasks[x.task_id], {}) if x.task_id in w.tasks else None} for x in w.workers.values()]
    return out


@router.post("/api/labor/whatif")
def whatif(body: dict = Body(default={})):
    """The same day with people missing, extra people, or more work."""
    with dbm.session_scope() as db:
        w = World(db)
        d = (w.now + timedelta(days=int(body.get("day") or 0))).date()
        extra = []
        for e in (body.get("extra") or [])[:20]:
            k = [s for s in e.get("skills") or [] if s in SKILLS]
            if not k:
                bad("Choose what the extra person can do.")
            extra.append({"skills": k, "start": int(e.get("start") or 8), "end": int(e.get("end") or 16)})
        f = float(body.get("volume") or 100) / 100
        if not 0.2 <= f <= 5:
            bad("Volume is between 20% and 500%.")
        a = staffing(w, d)
        b = staffing(w, d, {int(i) for i in body.get("out") or []}, extra, f)
        cost = sum((e["end"] - e["start"]) * w.cfg.wage for e in extra)
        return {"before": a, "after": b, "extra_cost": round(cost)}


@router.get("/api/labor/performance")
def performance(db: Session = Depends(dbm.get_db), days: int = Query(1, ge=1, le=14)):
    """Each person's work against the engineered standards."""
    w = World(db)
    a = datetime(w.now.year, w.now.month, w.now.day) - timedelta(days=days - 1)
    acc: dict[int, dict] = {x.id: {"tasks": 0, "act": 0.0, "std": 0.0, "units": 0, "lines": 0, "feet": 0.0, "empty": 0.0, "kinds": defaultdict(lambda: [0, 0.0, 0.0, 0, 0]), "days": set()} for x in w.workers.values()}
    team: dict[str, list] = defaultdict(lambda: [0, 0.0, 0.0, 0, 0])
    for t in db.scalars(select(M.Task).where(M.Task.status == "done", M.Task.end >= a, M.Task.worker_id.is_not(None))):
        r = acc.get(t.worker_id)
        if r is None:
            continue
        std = t.std_s + t.empty_ft / (w.std["truck_fps"] if t.skill == "lift" else w.std["walk_fps"])
        act = t.actual_s
        x = w.workers[t.worker_id]
        b0, b1 = w.break_of(x, t.end.date())
        if t.start and t.start < b0 < t.end and act > 2400:
            act -= 1800
        r["tasks"] += 1
        r["act"] += act
        r["std"] += std
        r["units"] += t.units
        r["lines"] += t.lines
        r["feet"] += t.feet
        r["empty"] += t.empty_ft
        r["days"].add(t.end.date())
        for k in (r["kinds"][t.kind], team[t.kind]):
            k[0] += 1
            k[1] += act
            k[2] += std
            k[3] += t.units
            k[4] += t.lines
    out = []
    for x in w.workers.values():
        r = acc[x.id]
        paid = 0.0
        for d in {*r["days"], w.now.date()}:
            s, e = w.shift_of(x, d)
            if x.off_on != d:
                paid += max(0.0, (min(e, w.now) - s).total_seconds() - (1800 if w.now > w.break_of(x, d)[1] else 0))
        out.append({"id": x.id, "name": x.name, "skills": x.skills, "tasks": r["tasks"], "hours": round(r["act"] / 3600, 1), "perf": round(100 * r["std"] / r["act"]) if r["act"] > 300 else None, "util": round(100 * r["act"] / paid) if paid > 600 else None, "units": r["units"], "lines": r["lines"],
                    "lines_h": round(r["lines"] / (r["act"] / 3600)) if r["act"] > 900 else None, "miles": round(r["feet"] / 5280 + r["empty"] / 5280, 1), "pace": x.pace,
                    "kinds": [{"kind": k, "tasks": v[0], "perf": round(100 * v[2] / v[1]) if v[1] else None, "hours": round(v[1] / 3600, 2)} for k, v in r["kinds"].items()]})
    out.sort(key=lambda r: -(r["perf"] or 0))
    return {"people": out, "team": [{"kind": k, "tasks": v[0], "hours": round(v[1] / 3600, 1), "std_hours": round(v[2] / 3600, 1), "perf": round(100 * v[2] / v[1]) if v[1] else None, "units_h": round(v[3] / (v[1] / 3600)) if v[1] else None, "lines_h": round(v[4] / (v[1] / 3600)) if v[1] else None}
                                    for k, v in team.items()], "days": days}


# ----------------------------------------------------------------------------- changing people
def _check(body: dict, x: M.Worker) -> None:
    if "name" in body:
        x.name = str(body["name"]).strip()[:120] or x.name
    if "skills" in body:
        s = [k for k in dict.fromkeys(body["skills"]) if k in SKILLS]
        if not s:
            bad("Choose at least one kind of work.")
        x.skills = s
    for f, lo, hi in (("shift_start", 0, 1439), ("shift_end", 1, 1440)):
        if f in body:
            v = int(body[f])
            if not lo <= v <= hi:
                bad("Shift times are within one day.")
            setattr(x, f, v)
    if x.shift_end - x.shift_start < 60:
        bad("A shift is at least an hour long and ends on the same day.")
    if "wage" in body:
        x.wage = max(0.0, min(500.0, float(body["wage"])))


@router.post("/api/workers")
def add_worker(body: dict = Body(...)):
    with change("Somebody joined the team") as w:
        n = len(w.workers) + 1
        codes = {c for (c,) in w.db.execute(select(M.Worker.code))}
        while f"W{n:02d}" in codes:
            n += 1
        p = w.places["case_start"]
        x = M.Worker(code=f"W{n:02d}", name="", skills=["case"], shift_start=480, shift_end=960, wage=w.cfg.wage, x=p.x, y=p.y, aisle=0, temp=bool(body.get("temp")), pace=0.9 if body.get("temp") else 1.0, true_pace=0.9 if body.get("temp") else 1.0, extra_min=0, manual=False, active=True)
        if not str(body.get("name") or "").strip():
            bad("Enter a name.")
        _check(body, x)
        w.db.add(x)
        w.db.flush()
        w.workers[x.id] = x
        w.log("people", f"{x.name} joined the team.", "worker", x.id, who())
        out = {"id": x.id}
    return out


@router.patch("/api/workers/{wid}")
def edit_worker(wid: int, body: dict = Body(...)):
    with change("Somebody's shift or work changed") as w:
        x = w.workers.get(wid)
        if x is None:
            bad("No such person.", 404)
        _check(body, x)
        w.db.flush()
    return {"ok": True}


@router.post("/api/workers/{wid}/{action}")
def worker_action(wid: int, action: str, body: dict = Body(default={})):
    """out | back | overtime (minutes) | leave"""
    with change() as w:
        x = w.workers.get(wid)
        if x is None:
            bad("No such person.", 404)
        if action == "out":
            ops.call_out(w, x, who())
        elif action == "back":
            x.off_on = None
            w.log("people", f"{x.name} is back.", "worker", wid, who())
        elif action == "overtime":
            m = int(body.get("minutes") or 60)
            if not 0 <= m <= 240 or x.shift_end + m > 1439:
                bad("Overtime is up to 4 hours and ends before midnight.")
            x.extra_min, x.extra_on = m, w.now.date()
            w.log("people", f"{x.name} stays {m} minutes longer today." if m else f"{x.name} goes home on time.", "worker", wid, who())
        elif action == "leave":
            if x.task_id in w.tasks:
                ops.put_back(w, w.tasks[x.task_id])
            for t in w.tasks.values():
                if t.worker_id == wid:
                    t.worker_id, t.fixed = None, False
            x.active = False
            w.workers.pop(wid)
            w.log("people", f"{x.name} left the team.", "worker", wid, who())
        else:
            bad("Unknown action.", 404)
        p = planner.replan(w, {"out": f"{x.name} is out", "back": f"{x.name} is back", "overtime": f"{x.name} works longer", "leave": f"{x.name} left the team"}[action], auto=False)
        ops.watch(w)
        return {"ok": True, "changes": p.changes, "late": p.kpis["late"]}


__all__ = ["router", "floor", "LOCK"]
