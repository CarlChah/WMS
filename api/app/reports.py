"""Numbers about what happened: service, productivity, people and money."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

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
