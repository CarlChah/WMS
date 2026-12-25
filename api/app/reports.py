"""Numbers about what happened: service, productivity, people and money."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from fastapi import APIRouter, Depends
from sqlalchemy import Integer, cast, func, select
from sqlalchemy.orm import Session

from . import db as dbm
from . import models as M
from . import services as S


def day_numbers(db: Session, a: datetime, b: datetime) -> dict:
    """What one stretch of time looked like."""
    cfg = S.cfg(db)
    os = db.execute(select(M.Order.missed, M.Order.short, M.Order.shipped_at, M.Order.created, M.Order.promised, M.Order.priority).where(M.Order.status == "shipped", M.Order.shipped_at >= a, M.Order.shipped_at < b)).all()
    ts = db.execute(select(M.Task.kind, M.Task.units, M.Task.lines, M.Task.actual_s, M.Task.std_s, M.Task.feet, M.Task.empty_ft).where(M.Task.status == "done", M.Task.end >= a, M.Task.end < b)).all()
    kinds: dict[str, dict] = defaultdict(lambda: {"tasks": 0, "units": 0, "lines": 0, "hours": 0.0, "std_hours": 0.0, "feet": 0.0, "empty_ft": 0.0})
    for t in ts:
        k = kinds[t.kind]
        k["tasks"] += 1
        k["units"] += t.units
        k["lines"] += t.lines
        k["hours"] += t.actual_s / 3600
        k["std_hours"] += t.std_s / 3600
        k["feet"] += t.feet
        k["empty_ft"] += t.empty_ft
    hours = sum(k["hours"] for k in kinds.values())
    n = len(os)
    lines = kinds["case"]["lines"] + kinds["each"]["lines"] + kinds["pallet"]["lines"]
    pick_h = kinds["case"]["hours"] + kinds["each"]["hours"] + kinds["pallet"]["hours"]
    cost = hours / max(0.01, cfg.utilization / 100) * cfg.wage
    return {"shipped": n, "on_time": sum(1 for o in os if not o.missed), "full": sum(1 for o in os if not o.short), "perfect": sum(1 for o in os if not o.missed and not o.short),
            "lines": lines, "hours": round(hours, 1), "labor_cost": round(cost), "cost_order": round(cost / n, 2) if n else None, "lines_hour": round(lines / pick_h, 1) if pick_h else None,
            "dock_pallets": kinds["receive"]["units"], "kinds": {k: {a_: round(v_, 1) for a_, v_ in v.items()} for k, v in kinds.items()}}


# ----------------------------------------------------------------------------- the reports screen
router = APIRouter(tags=["reports"])


@router.get("/api/reports")
def reports(db: Session = Depends(dbm.get_db)):
    """Day by day, and what the planner saves against working by hand."""
    st = S.sim(db)
    mid = datetime(st.now.year, st.now.month, st.now.day)
    days = [{"day": d.day.isoformat(), **d.data} for d in db.scalars(select(M.DayStat).order_by(M.DayStat.day)) if d.data.get("shipped") or d.data.get("hours")]
    today = {"day": mid.date().isoformat(), "partial": True, **day_numbers(db, mid, st.now)}
    late = defaultdict(int)
    for e in db.scalars(select(M.Event).where(M.Event.kind == "missed")):
        late["No stock" if "no stock" in e.message else "Not ready in time"] += 1
    ch = [{"channel": c, "orders": n, "on_time": n - (m or 0), "full": n - (s or 0)} for c, n, m, s in
          db.execute(select(M.Customer.channel, func.count(), func.sum(cast(M.Order.missed, Integer)), func.sum(cast(M.Order.short, Integer))).join(M.Customer, M.Customer.id == M.Order.customer_id).where(M.Order.status == "shipped").group_by(M.Customer.channel))]
    cust = [{"name": c, "orders": n, "missed": m or 0, "short": s or 0} for c, n, m, s in
            db.execute(select(M.Customer.name, func.count(), func.sum(cast(M.Order.missed, Integer)), func.sum(cast(M.Order.short, Integer))).join(M.Customer, M.Customer.id == M.Order.customer_id).where(M.Order.status == "shipped", M.Customer.channel != "online").group_by(M.Customer.name).order_by(func.count().desc()))]
    trips = db.execute(select(M.Task.feet, M.Task.data).where(M.Task.kind.in_(("case", "each")), M.Task.status == "done")).all()
    walked, alone = sum(t.feet for t in trips), sum((t.data or {}).get("alone_ft", t.feet) for t in trips)
    fps = 4.5
    saved_h = max(0.0, (alone - walked) / fps / 3600)
    cfg = S.cfg(db)
    n_days = max(1, len(days) + (1 if trips else 0))
    return {"days": days, "today": today, "late": [{"why": k, "n": v} for k, v in late.items()], "channels": ch, "customers": cust[:30],
            "walking": {"walked": round(walked), "alone": round(alone), "saved_pct": round(100 * (1 - walked / alone)) if alone else None, "saved_h": round(saved_h, 1), "saved_usd": round(saved_h / (cfg.utilization / 100) * cfg.wage), "days": n_days}}
