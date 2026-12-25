"""Small shared helpers: the site clock, settings, the audit trail, numbering, and the building's layout."""
from __future__ import annotations

import threading
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from wms_engine.layout import Layout, Pt
from wms_engine.standards import merged

from . import models as M
from . import tenant
from .rules import DEFAULTS

LOCK = threading.RLock()  # one writer at a time: the clock or a request
_new_events: dict[int, list[dict]] = {}


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def sim(db: Session) -> M.SimState:
    st = db.scalars(select(M.SimState)).first()
    if st is None:
        raise RuntimeError("This company has no warehouse loaded.")
    return st


def live(st: M.SimState) -> dict | None:
    """``{"tz": ...}`` when the warehouse runs for real: on the wall clock, with people confirming their own work."""
    return (st.settings or {}).get("live") or None


def wall(tz: str) -> datetime:
    """The time on the wall of a warehouse in this time zone."""
    return datetime.now(ZoneInfo(tz)).replace(tzinfo=None, microsecond=0)


def company(db: Session) -> M.Company:
    return db.get(M.Company, tenant.current())


class Settings:
    """Read a rule by name: ``cfg.wage``. Anything not set has its standard value."""

    def __init__(self, values: dict | None):
        self.values = values or {}

    def __getattr__(self, k):
        if k in DEFAULTS:
            return self.values.get(k, DEFAULTS[k])
        raise AttributeError(k)


def cfg(db: Session) -> Settings:
    return Settings(sim(db).settings)


def standards(db: Session) -> dict:
    return merged((sim(db).settings or {}).get("standards"))


def layout_of(co: M.Company) -> tuple[Layout, dict]:
    """The walking layout, and the named places in front: ``case_start``, ``each_start``, ``pack``, ``wrap``, ``stage``."""
    d = (co.settings or {}).get("layout") or {}
    xs = {int(k): float(v) for k, v in (d.get("xs") or {"1": 0}).items()}
    places = {k: Pt(*v) for k, v in (d.get("places") or {}).items()}
    mid = sum(xs.values()) / len(xs)
    front = float(d.get("front", 40))
    for k in ("case_start", "each_start", "pack", "wrap", "stage"):
        places.setdefault(k, Pt(mid, front - 15))
    return Layout(front, float(d.get("back", front + 100)), xs, places["case_start"]), places


def next_number(st: M.SimState, kind: str, prefix: str, base: int = 10000) -> str:
    st.counters[kind] = int(st.counters.get(kind, 0)) + 1
    flag_modified(st, "counters")
    return f"{prefix}{base + st.counters[kind]}"


def log(db: Session, ts: datetime, kind: str, message: str, entity: str = "", entity_id: int | None = None, actor: str = "system") -> None:
    db.add(M.Event(ts=ts, kind=kind, entity=entity, entity_id=entity_id, actor=actor, message=message))
    q = _new_events.setdefault(tenant.current(), [])
    q.append({"ts": ts.isoformat(), "kind": kind, "entity": entity, "entity_id": entity_id, "actor": actor, "message": message})
    if len(q) > 300:
        del q[:150]


def drain_events() -> list[dict]:
    return _new_events.pop(tenant.current(), [])


def forget_company(company_id: int) -> None:
    _new_events.pop(company_id, None)
