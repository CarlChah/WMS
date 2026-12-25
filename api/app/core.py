"""Shared by the API routes: opening the warehouse for a change, and turning records into JSON."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime

from fastapi import HTTPException

from . import auth, floor, planner
from . import db as dbm
from . import models as M
from .ops import ops
from .services import LOCK
from .world import KIND, World


def bad(msg: str, code: int = 400):
    raise HTTPException(code, msg)


def iso(t) -> str | None:
    return t.isoformat() if t else None


@contextmanager
def change(why: str = "", plan: bool = True):
    """Change the warehouse. Yields its live state; afterwards the plan is made again (when ``why`` is given) and free people start."""
    with LOCK, dbm.session_scope() as db:
        floor.catch_up(db)
        w = World(db)
        yield w
        if why and plan:
            planner.replan(w, why, auto=False)
            ops.watch(w)
        floor.settle_now(db, w)


@contextmanager
def write():
    """Change records that do not touch the floor."""
    with LOCK, dbm.session_scope() as db:
        yield db


def who() -> str:
    return auth.actor()


def risk(o: M.Order, now: datetime) -> str:
    """ok | tight | late | short"""
    if o.status in ("shipped", "cancelled", "loaded", "hold", "future"):
        return "late" if o.missed else "ok"
    if o.missed or (o.eta and o.eta > o.due) or (o.status in ("open", "working") and o.due < now):
        return "late"
    if o.status in ("open", "working") and o.eta and (o.due - o.eta).total_seconds() < 1800:
        return "tight"
    return "ok"


def order_row(o: M.Order, cust: M.Customer | None, now: datetime, lines: int = 0, units: int = 0, short: int = 0, route: str = "") -> dict:
    return {"id": o.id, "number": o.number, "customer": cust.name if cust else "", "customer_id": o.customer_id, "channel": cust.channel if cust else "", "ship_to": o.ship_to, "priority": o.priority, "status": o.status,
            "created": iso(o.created), "due": iso(o.due), "eta": iso(o.eta), "route": route, "missed": o.missed, "short": bool(short) or o.short, "short_units": int(short or 0), "lines": lines, "units": int(units or 0), "risk": risk(o, now),
            "pallets": o.pallets, "cartons": len(o.cartons or []), "source": o.source, "shipped_at": iso(o.shipped_at)}


def task_row(t: M.Task, names: dict[int, str], full: bool = False) -> dict:
    d = t.data or {}
    out = {"id": t.id, "number": t.number, "kind": t.kind, "label": KIND[t.kind], "skill": t.skill, "status": t.status, "worker_id": t.worker_id, "worker": names.get(t.worker_id, ""), "fixed": t.fixed, "boost": t.boost, "priority": t.priority,
           "due": iso(t.due), "plan_start": iso(t.plan_start), "plan_end": iso(t.plan_end), "start": iso(t.start), "end": iso(t.end), "std_s": round(t.std_s), "actual_s": round(t.actual_s), "feet": round(t.feet), "empty_ft": round(t.empty_ft),
           "units": t.units, "lines": t.lines, "why": t.why, "orders": len(d.get("orders", ())), "what": what(t), "after": t.after or [], "cross": bool(d.get("cross")), "joined": len(d.get("joined", ()))}
    if full:
        out["data"] = {k: v for k, v in d.items() if k != "path"}
    return out


def what(t: M.Task) -> str:
    """The task in a few words."""
    d = t.data or {}
    n = len(d.get("orders", ()))
    s = "s" if n != 1 else ""
    if t.kind in ("case", "each"):
        return f"{t.lines} stop{'s' if t.lines != 1 else ''} for {n} order{s}"
    if t.kind == "pack":
        return f"{n} order{s} from {d.get('trip', 'a trip')}"
    if t.kind == "load":
        return f"{t.units} pallet{'s' if t.units != 1 else ''} of {d.get('order', '')}"
    if t.kind == "receive":
        return f"{t.units} pallets at door {d.get('door', '')}"
    if t.kind == "count":
        return d.get("loc", "")
    if t.kind == "move" and d.get("swap"):
        return f"{d.get('sku', '')} and {d['swap']}: swap {d.get('from', '')} and {d.get('to', '')}"
    return f"{d.get('sku', '')}: {d.get('from', '')} to {d.get('to', 'storage')}"
