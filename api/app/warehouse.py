"""Companies and the warehouse each one holds.

A company is created once, when someone signs up or tries the demo, and keeps its row for good. Its warehouse (building,
products, stock, orders, people, the clock) can be replaced: by starting over, by an upload, or by going back to the
sample. ``replace`` is the one place that swap happens.
"""
from __future__ import annotations

import random
import secrets
from datetime import date, datetime, timedelta

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from . import address as A
from . import config, seed, tenant, world
from . import models as M
from . import services as S
from .db import Base, Owned
from .services import utcnow

ACCOUNT_TABLES = {"user", "invite", "dataset", "api_key"}  # belong to the account, so they survive a restart


def blank_company(db: Session, account_name: str = "", kind: str = "account") -> M.Company:
    now = utcnow()
    co = M.Company(name=config.DEMO_COMPANY, account_name=account_name, kind=kind, settings={}, public_id=secrets.token_urlsafe(9), created=now, last_seen=now)
    db.add(co)
    db.flush()
    return co


def stored(db: Session) -> M.StoredDataset | None:
    return db.scalars(select(M.StoredDataset).order_by(M.StoredDataset.id.desc())).first()


def source(db: Session) -> str:
    return (S.company(db).settings or {}).get("source", "sample")


def _owned_tables() -> list:
    names = {m.class_.__tablename__ for m in Base.registry.mappers if issubclass(m.class_, Owned)}
    return [t for t in reversed(Base.metadata.sorted_tables) if t.name in names]


def clear(db: Session, company_id: int, everything: bool = False) -> None:
    db.flush()
    with tenant.system():
        for t in _owned_tables():
            if t.name in ACCOUNT_TABLES and not everything:
                continue
            db.execute(delete(t).where(t.c.company_id == company_id))
    db.expire_all()
    S.forget_company(company_id)
    world.forget(company_id)


def _dt(v) -> datetime | None:
    return None if v is None else v if isinstance(v, datetime) else datetime.fromisoformat(str(v))


def _d(v) -> date | None:
    return None if not v else v if isinstance(v, date) and not isinstance(v, datetime) else date.fromisoformat(str(v)[:10])


def _bulk(db: Session, model, rows: list[dict]) -> None:
    """Insert many rows at once. Every row gets the current company and the model's own defaults."""
    if not rows:
        return
    cid = tenant.current()
    keys = {k for r in rows for k in r}
    db.execute(insert(model), [{"company_id": cid, **{k: r.get(k) for k in keys}} for r in rows])


def load(db: Session, ds: dict) -> M.Company:
    """Put a dataset into the current, empty company."""
    co = S.company(db)
    start = _dt(ds["start"])
    co.name = ds["company"]
    co.settings = {"source": ds.get("source", "sample"), "layout": ds["layout"], "routes": ds["routes"], "pop": {}, **({"tms": co.settings["tms"]} if (co.settings or {}).get("tms") else {})}
    st = M.SimState(now=start, start=start, seed=int(ds.get("seed") or 7), settings=dict(ds.get("settings") or {}), counters={}, speed=60.0, dirty="First plan of the day")
    db.add(st)
    r = random.Random(st.seed)
    _bulk(db, M.Location, [{**l, "last_count": start - timedelta(days=r.randint(5, 80)), "touches": 0, "shorts": 0} for l in ds["locations"]])
    _bulk(db, M.Door, ds["doors"])
    if ds.get("source") == "sample":
        _bulk(db, M.DayStat, seed.past_days(st.seed, start.date()))
    _bulk(db, M.Customer, ds["customers"])
    _bulk(db, M.Client, [{**c, "since": _d(c.get("since")) or start.date()} for c in ds.get("clients") or []])
    db.flush()
    clients = {c: i for c, i in db.execute(select(M.Client.code, M.Client.id))}
    loc = {c: i for c, i in db.execute(select(M.Location.code, M.Location.id))}
    fields = {c.name for c in M.Sku.__table__.columns}
    _bulk(db, M.Sku, [{**{k: v for k, v in s.items() if k in fields}, "face_id": loc.get(s.get("face")), "client_id": clients.get(s.get("client"))} for s in ds["skus"]])
    db.flush()
    sku = {c: i for c, i in db.execute(select(M.Sku.code, M.Sku.id))}
    _bulk(db, M.Kit, [{"code": k["code"], "name": k["name"], "active": k.get("active", True), "parts": [{"sku_id": sku[c], "qty": q} for c, q in k["parts"]]} for k in ds.get("kits") or []])
    co.settings = {**co.settings, "pop": {str(sku[s["code"]]): s["pop"] for s in ds["skus"] if s.get("pop")}}
    rows = []
    for n, k in enumerate(ds["stock"], 1):
        rows.append({"lpn": k.get("lpn") or f"P{100000 + n}", "sku_id": sku[k["sku"]], "location_id": loc[k["location"]], "qty": int(k["qty"]), "real_qty": k.get("real_qty"), "lot": k.get("lot") or "",
                     "expiry": _d(k.get("expiry")), "received": _dt(k.get("received")) or start, "status": k.get("status") or "available", "note": k.get("note") or ""})
    _bulk(db, M.Stock, rows)
    st.counters = {"lpn": len(rows)}
    if ds.get("client_days"):
        from .billing import load_history

        load_history(db, clients, ds["client_days"])
    places = ds["layout"]["places"]
    wr = []
    for w in ds["workers"]:
        p = places["case_start"] if w["skills"][0] in ("case", "lift", "dock") else places["each_start"]
        wr.append({"code": w["code"], "name": w["name"], "skills": w["skills"], "shift_start": w["shift_start"], "shift_end": w["shift_end"], "wage": w.get("wage", 27.0),
                   "true_pace": w.get("true_pace", 1.0), "pace": 1.0, "x": p[0], "y": p[1], "aisle": 0})
    _bulk(db, M.Worker, wr)
    db.flush()
    from .ops import ops

    ops.open_day(db, start.date(), first=True)
    custs = {c.code: c for c in db.scalars(select(M.Customer))}
    skus = {s.code: s for s in db.scalars(select(M.Sku))}
    for o in ds.get("orders") or []:
        ops.add_order(db, custs[o["customer"]], [(skus[s], q) for s, q in o["lines"]], created=_dt(o["created"]), number=o.get("number"), due=_dt(o.get("ship_by")), priority=o.get("priority"),
                      ship_to=o.get("ship_to") or "", source="upload", address=o.get("address"), kits=[{**k, "parts": [{"sku_id": skus[c].id, "qty": q} for c, q in k["parts"]]} for k in o.get("kits") or []])
    for t in ds.get("inbound") or []:
        appt = _dt(t["appt"])
        lines = [{**l, "sku_id": skus[l["sku"]].id} for l in t["lines"]]
        n = sum(l["pallets"] for l in lines)
        db.add(M.Inbound(number=t["number"], supplier=t["supplier"], appt=appt, arrives=appt, lines=lines, pallets=n, left=n, source="upload",
                         chilled=any(skus[l["sku"]].zone == "chilled" for l in t["lines"])))
    db.flush()
    return co


def replace(db: Session, ds: dict) -> M.Company:
    """Swap the current company's warehouse for ``ds``. The caller holds the lock and commits."""
    from . import auth

    cid = tenant.current()
    old = {w.id: w.code for w in db.scalars(select(M.Worker))}
    clear(db, cid)
    load(db, ds)
    new = {w.code: w.id for w in db.scalars(select(M.Worker))}
    # associates keep their sign-in when a person with the same code comes back
    for u in db.scalars(select(M.User).where(M.User.worker_id.is_not(None))).all():
        to = new.get(old.get(u.worker_id, ""))
        if to is None:
            auth.revoke_user(db, u.id)
            u.worker_id = None
            if u.email is None:
                db.delete(u)
        else:
            u.worker_id = to
    for i in db.scalars(select(M.Invite).where(M.Invite.worker_id.is_not(None), M.Invite.used_by.is_(None))).all():
        i.worker_id = new.get(old.get(i.worker_id, ""))
        if i.worker_id is None:
            db.delete(i)
    st = S.sim(db)
    S.log(db, st.now, "loaded", f"{ds['company']} loaded: {len(ds['skus'])} products, {len(ds['locations'])} locations, {len(ds['workers'])} people.")
    db.flush()
    auth._cache.clear()
    return S.company(db)


def restart(db: Session, seed_value: int | None = None, want: str | None = None) -> M.Company:
    """Back to the first morning, or switch to ``want`` ("sample" or "upload"). Settings the company made are kept."""
    which = want or source(db)
    try:
        same = which == source(db)
        keep = dict(S.sim(db).settings) if same else {}
    except RuntimeError:
        keep = {}
    if which == "upload":
        row = stored(db)
        if row is None:
            raise LookupError("No uploaded data is saved. Upload a workbook first.")
        ds = {**row.payload, "source": "upload"}
    else:
        ds = seed.generate(seed_value)
    keep.pop("live", None)
    ds["settings"] = {**(ds.get("settings") or {}), **keep}
    return replace(db, ds)


def go_live(db: Session, now: datetime, tz: str) -> M.Company:
    """Start the uploaded warehouse for real, from this minute. Every order in the workbook is open now; what was typed while practicing is not carried over."""
    row = stored(db)
    if row is None:
        raise LookupError("No uploaded data is saved. Upload a workbook first.")
    ds = {**row.payload, "source": "upload", "start": now.isoformat()}
    ds["orders"] = [{**o, "created": now.isoformat(), "ship_by": o["ship_by"] if o.get("ship_by") and _dt(o["ship_by"]) > now else None} for o in ds.get("orders") or []]
    ds["settings"] = {**(ds.get("settings") or {}), **S.sim(db).settings, "live": {"tz": tz}, "surprises": False, "sample_feed": False, "autopilot": False}
    co = replace(db, ds)
    st = S.sim(db)
    st.running, st.speed = True, 1.0
    S.log(db, st.now, "live", "The warehouse went live. From now on people confirm their own work.")
    return co


def create_company(db: Session, account_name: str = "", kind: str = "account", running: bool | None = None) -> M.Company:
    """A new company with its own copy of the sample warehouse."""
    with tenant.system():
        co = blank_company(db, account_name, kind)
    with tenant.use(co.id):
        load(db, seed.generate())
        S.sim(db).running = config.AUTOSTART if running is None else running
        db.flush()
    return co


def delete_company(db: Session, company_id: int) -> None:
    with tenant.system():
        db.execute(delete(M.AuthSession).where(M.AuthSession.company_id == company_id))
        clear(db, company_id, everything=True)
        db.execute(delete(M.Company).where(M.Company.id == company_id))
