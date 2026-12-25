"""Stock and where it lives: products, lots, holds, counts, reordering and slotting."""
from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import replace
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wms_engine import slotting as L
from wms_engine import stock as K

from . import address as A
from . import db as dbm
from . import floor, kits, records, seed
from . import models as M
from . import services as S
from .core import bad, change, iso, who
from .ops import ops
from .planner import new_task
from .work_api import add_inbound
from .world import World, derived, forget

router = APIRouter(tags=["stock"])


def _on_order(db: Session) -> dict[int, tuple[int, datetime]]:
    out: dict[int, tuple[int, datetime]] = {}
    for i in db.scalars(select(M.Inbound).where(M.Inbound.status.in_(("due", "waiting", "unloading"))).order_by(M.Inbound.appt)):
        for l in i.lines:
            q, t = out.get(l["sku_id"], (0, i.appt))
            out[l["sku_id"]] = (q + l["qty"], t)
    return out


def sku_rows(w: World) -> list[dict]:
    today, coming, rows = w.now.date(), _on_order(w.db), []
    waiting: dict[int, int] = defaultdict(int)
    names = dict(w.db.execute(select(M.Client.id, M.Client.name)).all())
    for o in w.orders.values():
        if o.status in ("open", "working"):
            for l in w.lines[o.id]:
                waiting[l.sku_id] += max(0, l.qty - l.picked)
    for k in w.skus.values():
        mine = list(w.by_sku[k.id].values())
        good = sum(s.qty for s in mine if w.usable(s))
        held = sum(s.qty for s in mine if s.status != "available")
        face = w.on_face(k.id)
        pol = K.reorder([float(v) for v in k.history[-28:]], good, k.lead_days, w.cfg.service / 100, unit_value=k.value, per_pallet=k.per_pallet)
        inc, eta = coming.get(k.id, (0, None))
        exp = min((s.expiry for s in mine if s.expiry and s.status == "available" and s.qty), default=None)
        days = pol.days_left if pol.days_left < 9999 else None
        flags = []
        if good <= 0 and k.units_day > 0:
            flags.append("out")
        elif good + inc < pol.reorder_at and k.units_day > 0:
            flags.append("reorder")
        if exp and (exp - today).days < max(7, min(30, (days or 0) * 0.8)):
            flags.append("expiring")
        if days and days > 60 and good * k.value > 500:
            flags.append("slow")
        if held:
            flags.append("held")
        rows.append({"id": k.id, "code": k.code, "name": k.name, "family": k.family, "kind": k.kind, "zone": k.zone, "hazmat": k.hazmat, "abc": k.abc, "loc": w.locs[k.face_id].code if k.face_id else "", "on_hand": good, "held": held, "face": face, "face_min": k.face_min, "face_max": k.face_max, "waiting": waiting.get(k.id, 0),
                     "coming": inc, "coming_at": iso(eta), "units_day": round(k.units_day, 1), "lines_day": round(k.lines_day, 1), "days_left": round(days, 1) if days is not None else None, "expiry": iso(exp), "reorder_at": pol.reorder_at, "safety": pol.safety, "order_qty": pol.order_qty, "value": round(good * k.value),
                     "supplier": k.supplier, "lead_days": k.lead_days, "client": names.get(k.client_id, ""), "client_id": k.client_id, "flags": flags})
    return rows


@router.get("/api/stock")
def stock(db: Session = Depends(dbm.get_db), q: str | None = None, flag: str | None = None, client: int | None = None, sort: str = "code", limit: int = Query(200, le=2000)):
    w = World(db)
    rows = sku_rows(w)
    res = [l for l in w.locs.values() if l.kind == "reserve"]
    used = sum(1 for l in res if w.by_loc.get(l.id))
    acc = accuracy(db, w.now)
    summary = {"skus": len(rows), "value": sum(r["value"] for r in rows), "out": sum("out" in r["flags"] for r in rows), "reorder": sum("reorder" in r["flags"] for r in rows), "expiring": sum("expiring" in r["flags"] for r in rows), "slow": sum("slow" in r["flags"] for r in rows), "held": sum("held" in r["flags"] for r in rows),
               "reserve_used": used, "reserve": len(res), "accuracy": acc}
    if q:
        words = q.lower().split()
        rows = [r for r in rows if all(x in f"{r['code']} {r['name']} {r['family']} {r['loc']} {r['supplier']}".lower() for x in words)]
    if client is not None:  # 0: the warehouse's own goods
        rows = [r for r in rows if (r["client_id"] or 0) == client]
    if flag:
        rows = [r for r in rows if flag in r["flags"]]
    key = {"days": lambda r: r["days_left"] if r["days_left"] is not None else 1e9, "value": lambda r: -r["value"], "fast": lambda r: -r["lines_day"], "waiting": lambda r: -r["waiting"]}.get(sort, lambda r: r["code"])
    rows.sort(key=key)
    return {"summary": summary, "total": len(rows), "rows": rows[:limit]}


def accuracy(db: Session, now: datetime) -> dict:
    """Share of counted locations whose record was right."""
    done = list(db.scalars(select(M.Task).where(M.Task.kind == "count", M.Task.status == "done")))
    wrong = sum(1 for t in done if t.data.get("diff"))
    return {"counted": len(done), "wrong": wrong, "pct": round(100 * (1 - wrong / len(done)), 1) if done else None, "today": sum(1 for t in done if t.end and t.end.date() == now.date())}


@router.get("/api/skus")
def skus(db: Session = Depends(dbm.get_db), q: str = "", limit: int = Query(20, le=2000), sets: bool = False):
    """A light product search for pickers of products on forms."""
    w = [x for x in q.lower().split() if x]
    have = dict(db.execute(select(M.Stock.sku_id, func.sum(M.Stock.qty)).where(M.Stock.status == "available").group_by(M.Stock.sku_id)).all())
    out = []
    if sets:  # kits have no stock and no number of their own among the products; an order asks for them by code
        left = kits.free(db)
        out = [{"id": -k.id, "code": k.code, "name": k.name, "kind": "kit", "per_pallet": 0, "per_case": 0, "on_hand": kits.can_make(k, left)} for k in kits.by_code(db).values() if all(x in f"{k.code} {k.name}".lower() for x in w)][:4 if not w else limit]
    for s in db.execute(select(M.Sku.id, M.Sku.code, M.Sku.name, M.Sku.kind, M.Sku.per_pallet, M.Sku.per_case, M.Sku.lines_day).where(M.Sku.active.is_(True)).order_by(M.Sku.lines_day.desc())):
        if all(x in f"{s.code} {s.name}".lower() for x in w):
            out.append({"id": s.id, "code": s.code, "name": s.name, "kind": s.kind, "per_pallet": s.per_pallet, "per_case": s.per_case, "on_hand": have.get(s.id, 0)})
            if len(out) >= limit:
                break
    return out


@router.get("/api/skus/{sid}")
def sku(sid: int, db: Session = Depends(dbm.get_db)):
    w = World(db)
    k = w.skus.get(sid)
    if k is None:
        bad("No such product.", 404)
    row = next(r for r in sku_rows(w) if r["id"] == sid)
    pol = K.reorder([float(v) for v in k.history[-28:]], row["on_hand"], k.lead_days, w.cfg.service / 100, unit_value=k.value, per_pallet=k.per_pallet)
    where = sorted(({"id": s.id, "lpn": s.lpn, "loc": w.locs[s.location_id].code, "loc_kind": w.locs[s.location_id].kind, "qty": s.qty, "lot": s.lot, "expiry": iso(s.expiry), "received": iso(s.received), "status": s.status, "note": s.note} for s in w.by_sku[sid].values()), key=lambda r: (r["loc_kind"] == "reserve", r["expiry"] or "9", r["loc"]))
    return {**row, "size": [k.l_in, k.w_in, k.h_in], "lb": k.lb, "per_case": k.per_case, "per_pallet": k.per_pallet, "shelf_days": k.shelf_days, "unit_value": k.value, "history": k.history[-28:], "sd": round(pol.sd, 1), "stock": where,
            "txns": [{"ts": iso(t.ts), "kind": t.kind, "qty": t.qty, "frm": t.frm, "to": t.to, "ref": t.ref, "actor": t.actor} for t in db.scalars(select(M.Txn).where(M.Txn.sku_id == sid).order_by(M.Txn.id.desc()).limit(60))]}


@router.patch("/api/skus/{sid}")
def edit_sku(sid: int, body: dict = Body(...)):
    """Name, size, refill levels, lead time, supplier and value of one product."""
    with change("A product changed") as w:
        k = w.db.get(M.Sku, sid)
        if k is None:
            bad("No such product.", 404)
        records.edit_sku_fields(k, body)
        for f in ("name", "family", "supplier", "client_id", *records.SKU_NUMBERS):
            setattr(w.skus[sid], f, getattr(k, f))
        records.remember(w.db, "skus", [records._saved_sku(w, k)])
        w.db.flush()
        forget(w.st.company_id)
    return {"ok": True}


@router.post("/api/stock/{stid}/{action}")
def stock_action(stid: int, action: str, body: dict = Body(default={})):
    """adjust (qty, reason) | hold (reason) | release | scrap"""
    with change("Stock was corrected" if action == "adjust" else "Stock changed status") as w:
        s = w.stock.get(stid)
        if s is None:
            bad("That stock is not there any more.", 404)
        k, loc = w.skus[s.sku_id], w.locs[s.location_id]
        if any(t.data.get("stock_id") == stid for t in w.tasks.values() if t.status != "planned"):
            bad("Somebody is about to move this pallet. Try again when it is put down.", 409)
        why = str(body.get("reason") or "").strip()[:160]
        if action == "adjust":
            q = int(body.get("qty"))
            if not 0 <= q <= 1000000:
                bad("Enter the right quantity.")
            if not why:
                bad("Say why the quantity changes. It is kept in the history.")
            w.txn("adjust", k.id, q - s.qty, loc.code, loc.code, why[:40], who())
            w.log("adjust", f"{k.name} at {loc.code}: {q} instead of {s.qty}. {why}", "sku", k.id, who())
            s.qty, s.real_qty = q, None
            if q == 0:
                w.drop(s)
        elif action == "hold":
            s.status, s.note = "hold", why or "On hold"
            w.txn("hold", k.id, s.qty, loc.code, loc.code, "Hold", who())
            w.log("stockhold", f"{s.qty} {k.name} at {loc.code} on hold. {s.note}", "sku", k.id, who())
        elif action == "release":
            if s.expiry and s.expiry <= w.now.date():
                bad("This stock is past its date.")
            s.status, s.note = "available", ""
            w.txn("hold", k.id, s.qty, loc.code, loc.code, "Released", who())
            w.log("stockhold", f"{s.qty} {k.name} at {loc.code} can be sold again.", "sku", k.id, who())
        elif action == "scrap":
            w.txn("adjust", k.id, -s.qty, loc.code, "Scrap", why[:40] or "Scrapped", who())
            w.log("adjust", f"{s.qty} {k.name} at {loc.code} thrown away. {why}", "sku", k.id, who())
            w.drop(s)
        else:
            bad("Unknown action.", 404)
    return {"ok": True}


# ----------------------------------------------------------------------------- stock that cannot be sold yet
@router.get("/api/inspect")
def to_inspect(db: Session = Depends(dbm.get_db)):
    """Returns, held, damaged and expired stock. First what an order is waiting for, then what is worth most."""
    w = World(db)
    short: dict[int, int] = defaultdict(int)
    for o in w.orders.values():
        for ln in w.lines[o.id]:
            if o.status in ("open", "working"):
                short[ln.sku_id] += ln.short
    moving = {t.data.get("stock_id") for t in w.tasks.values()}
    out = []
    for s in w.stock.values():
        if s.status != "available" and s.qty > 0:
            k = w.skus[s.sku_id]
            old = bool(s.expiry and s.expiry <= w.now.date())
            out.append({"id": s.id, "lpn": s.lpn, "sku_id": k.id, "sku": k.code, "name": k.name, "unit": "cases" if k.kind == "case" else "pieces", "loc": w.locs[s.location_id].code, "qty": s.qty, "status": s.status, "note": s.note, "lot": s.lot, "expiry": s.expiry.isoformat() if s.expiry else None,
                        "expired": old, "received": iso(s.received), "value": round(s.qty * k.value), "waiting": 0 if old else min(s.qty, short[k.id]), "moving": s.id in moving})
    out.sort(key=lambda r: (-r["waiting"], -r["value"], r["id"]))
    return {"now": iso(w.now), "items": out, "value": sum(r["value"] for r in out), "waiting": sum(r["waiting"] for r in out)}


@router.post("/api/inspect/{stid}")
def inspect(stid: int, body: dict = Body(...)):
    """What an inspection found: ``{good, damaged, scrap}`` add up to what is there. Good goes back on sale, damaged stays apart, the rest is thrown away."""
    with change("Stock was inspected") as w:
        s = w.stock.get(stid)
        if s is None:
            bad("That stock is not there any more.", 404)
        if s.status == "available":
            bad("This stock is already for sale.", 409)
        if any(t.data.get("stock_id") == stid for t in w.tasks.values()):
            bad("This pallet is still being put away. Inspect it when it is in its location.", 409)
        try:
            good, damaged, scrap = (int(body.get(x) or 0) for x in ("good", "damaged", "scrap"))
        except (TypeError, ValueError):
            bad("Enter whole numbers.")
        k, code, qty = w.skus[s.sku_id], w.locs[s.location_id].code, s.qty
        if min(good, damaged, scrap) < 0 or good + damaged + scrap != qty:
            bad(f"The three numbers must add up to {qty}.")
        if good and s.expiry and s.expiry <= w.now.date():
            bad("This stock is past its date, so none of it can go back on sale.")
        note = str(body.get("note") or "").strip()[:160]
        if scrap:
            w.txn("adjust", k.id, -scrap, code, "Scrap", "Inspection", who(), s.lot)
        if good:
            w.txn("hold", k.id, good, code, code, "Passed inspection", who(), s.lot)
        s.real_qty = None
        if good and damaged:
            d = M.Stock(lpn=S.next_number(w.st, "lpn", "P", 100000), sku_id=k.id, location_id=s.location_id, qty=damaged, lot=s.lot, expiry=s.expiry, received=s.received, status="damaged", note=note or "Failed inspection")
            w.db.add(d)
            w.db.flush()
            w.track(d)
        if good:
            s.qty, s.status, s.note = good, "available", ""
        elif damaged:
            s.qty, s.status, s.note = damaged, "damaged", note or s.note or "Failed inspection"
        else:
            w.drop(s)
        parts = [f"{n} {t}" for n, t in ((good, "back on sale"), (damaged, "damaged"), (scrap, "thrown away")) if n]
        w.log("inspect", f"{k.name} at {code} inspected: {', '.join(parts)}.{' ' + note if note else ''}", "sku", k.id, who())
    return {"ok": True}


# ----------------------------------------------------------------------------- lots and recalls
@router.get("/api/lots")
def lots(db: Session = Depends(dbm.get_db), q: str = Query("", max_length=60)):
    """Lots by number or product, the ones in stock first."""
    w = World(db)
    words = q.lower().split()
    seen: dict[tuple, dict] = {}
    for s in w.stock.values():
        if s.lot:
            r = seen.setdefault((s.sku_id, s.lot), {"on_hand": 0, "held": 0, "picked": 0})
            r["on_hand"] += s.qty
            r["held"] += s.qty if s.status != "available" else 0
    for sid, lot, n in db.execute(select(M.Txn.sku_id, M.Txn.lot, func.sum(-M.Txn.qty)).where(M.Txn.kind == "pick", M.Txn.lot != "").group_by(M.Txn.sku_id, M.Txn.lot)):
        seen.setdefault((sid, lot), {"on_hand": 0, "held": 0, "picked": 0})["picked"] = int(n or 0)
    rows = [{"sku_id": sid, "sku": k.code, "name": k.name, "lot": lot, **r} for (sid, lot), r in seen.items() if (k := w.skus.get(sid)) and all(x in f"{lot} {k.code} {k.name}".lower() for x in words)]
    rows.sort(key=lambda r: (not r["on_hand"], -r["picked"], r["lot"]))
    return {"lots": rows[:40], "total": len(rows)}


@router.get("/api/lots/trace")
def trace(sku_id: int, lot: str = Query(..., min_length=1, max_length=24), db: Session = Depends(dbm.get_db)):
    """Where one lot is now and which orders it went into."""
    w = World(db)
    k = w.skus.get(sku_id)
    if k is None:
        bad("No such product.", 404)
    here = [{"id": s.id, "lpn": s.lpn, "loc": w.locs[s.location_id].code, "qty": s.qty, "status": s.status} for s in w.by_sku[sku_id].values() if s.lot == lot and s.qty > 0]
    went = {ref: int(n) for ref, n in db.execute(select(M.Txn.ref, func.sum(-M.Txn.qty)).where(M.Txn.kind == "pick", M.Txn.sku_id == sku_id, M.Txn.lot == lot).group_by(M.Txn.ref))}
    orders = []
    refs = list(went)
    for n in range(0, len(refs), 500):
        for o, c in db.execute(select(M.Order, M.Customer).join(M.Customer, M.Customer.id == M.Order.customer_id).where(M.Order.number.in_(refs[n:n + 500]))):
            a = A.of(o, c)
            orders.append({"id": o.id, "number": o.number, "customer": c.name, "ship_to": o.ship_to, "place": ", ".join(x for x in (a.get("city"), a.get("state")) if x), "qty": went[o.number], "status": o.status, "shipped": iso(o.shipped_at)})
    orders.sort(key=lambda r: (r["status"] == "shipped", r["customer"], r["number"]))
    return {"sku_id": k.id, "sku": k.code, "name": k.name, "unit": "cases" if k.kind == "case" else "pieces", "lot": lot, "stock": here, "on_hand": sum(s["qty"] for s in here), "for_sale": sum(s["qty"] for s in here if s["status"] == "available"),
            "orders": orders, "inside": sum(o["qty"] for o in orders if o["status"] != "shipped"), "gone": sum(went.values()) - sum(o["qty"] for o in orders if o["status"] != "shipped"), "customers": len({o["customer"] for o in orders if o["status"] == "shipped"})}


@router.post("/api/lots/hold")
def hold_lot(body: dict = Body(...)):
    """Stop all stock of one lot at once: ``{sku_id, lot, reason}``. A pallet somebody is about to take stays where it is, see ``floor.done_pallet``."""
    with change("A lot was put on hold") as w:
        lot, why = str(body.get("lot") or ""), str(body.get("reason") or "").strip()[:160] or "Recall"
        k = w.skus.get(int(body.get("sku_id") or 0))
        rows = [s for s in w.by_sku[k.id].values() if s.lot == lot and s.status == "available" and s.qty > 0] if k and lot else []
        if not rows:
            bad("None of this lot is for sale any more.", 409)
        held = 0
        for s in rows:
            s.status, s.note = "hold", why
            held += s.qty
            w.txn("hold", k.id, s.qty, w.locs[s.location_id].code, w.locs[s.location_id].code, "Hold", who(), lot)
        w.log("stockhold", f"Lot {lot} of {k.name}: {held} on hold. {why}", "sku", k.id, who())
    return {"held": held}


@router.get("/api/locations")
def locations(db: Session = Depends(dbm.get_db), q: str = "", empty: bool = False, limit: int = Query(200, le=2000)):
    w = World(db)
    out = []
    face = {k.face_id: k for k in w.skus.values() if k.face_id}
    for l in w.locs.values():
        rows = w.by_loc.get(l.id) or {}
        ks = {s.sku_id for s in rows.values()}
        k = w.skus[next(iter(ks))] if ks else face.get(l.id)
        if (empty and rows) or (q and not all(x in f"{l.code} {l.kind} {l.zone} {k.code + ' ' + k.name if k else ''}".lower() for x in q.lower().split())):
            continue
        out.append({"id": l.id, "code": l.code, "kind": l.kind, "zone": l.zone, "hazmat": l.hazmat, "blocked": l.blocked, "sku": k.code if k else "", "sku_id": k.id if k else None, "name": k.name if k else "", "qty": sum(s.qty for s in rows.values())})
        if len(out) >= limit:
            break
    return out


@router.post("/api/locations/{lid}/block")
def block(lid: int, body: dict = Body(default={})):
    """Take a location out of use, or back into it."""
    with change("A location was blocked or opened") as w:
        l = w.db.get(M.Location, lid)
        if l is None:
            bad("No such location.", 404)
        l.blocked = bool(body.get("blocked", True))
        w.locs[lid].blocked = l.blocked
        w.log("location", f"{l.code} is {'out of use' if l.blocked else 'in use again'}.", "", None, who())
        w.db.flush()
        forget(w.st.company_id)
    return {"ok": True}


# ----------------------------------------------------------------------------- counting
@router.get("/api/counts")
def counts(db: Session = Depends(dbm.get_db)):
    w = World(db)
    names = {x.id: x.name for x in w.workers.values()}
    done = list(db.scalars(select(M.Task).where(M.Task.kind == "count", M.Task.status == "done").order_by(M.Task.end.desc()).limit(40)))
    return {"suggested": ops.count_list(db, w, 60), "open": [{"id": t.id, "number": t.number, "loc": t.data["loc"], "status": t.status, "worker": names.get(t.worker_id, ""), "why": t.why, "urgent": t.priority > 1} for t in w.tasks.values() if t.kind == "count"],
            "done": [{"id": t.id, "loc": t.data["loc"], "end": iso(t.end), "worker": names.get(t.worker_id, ""), "diff": t.data.get("diff", 0)} for t in done], "accuracy": accuracy(db, w.now), "a_day": w.cfg.counts_day}


@router.post("/api/counts")
def add_counts(body: dict = Body(...)):
    ids = [int(i) for i in body.get("loc_ids") or []]
    if not ids or len(ids) > 500:
        bad("Choose the locations to count.")
    n = 0
    with change() as w:
        for i in ids:
            if i in w.locs and floor.add_count(w, i, f"Asked for by {who()}."):
                n += 1
        w.log("count", f"{n} counts were added.", "", None, who())
    return {"added": n}


# ----------------------------------------------------------------------------- reordering
@router.get("/api/reorder")
def reorder(db: Session = Depends(dbm.get_db)):
    """What to order today, by supplier."""
    w = World(db)
    rows = []
    for r in sku_rows(w):
        if {"reorder", "out"} & set(r["flags"]) and r["coming"] + r["on_hand"] < r["reorder_at"]:
            k = w.skus[r["id"]]
            left = r["on_hand"] + r["coming"]
            least = max(1, -(-(r["reorder_at"] - left) // k.per_pallet))
            rows.append((r, k, left, least, max(least, -(-r["order_qty"] // k.per_pallet))))
    room = reserve_room(w, max((k.lead_days for _, k, *_ in rows), default=0))
    least, best = sum(x[3] for x in rows), sum(x[4] for x in rows)
    share = 1.0 if best <= room else max(0.0, (room - least) / (best - least)) if best > least else 0.0
    by: dict[str, list] = defaultdict(list)
    for r, k, left, lo, hi in rows:
        n = lo + int((hi - lo) * share)
        by[k.supplier or "No supplier"].append({**{x: r[x] for x in ("id", "code", "name", "on_hand", "coming", "units_day", "days_left", "reorder_at", "safety", "lead_days", "waiting")}, "pallets": n, "best": hi, "qty": n * k.per_pallet, "cost": round(n * k.per_pallet * k.value),
                                                "why": f"{left:,} left or coming, and {r['reorder_at']:,} are needed to last the {k.lead_days:.0f} day{'s' if round(k.lead_days) != 1 else ''} until a delivery with {r['safety']:,} to spare."})
    out = [{"supplier": s, "pallets": sum(i["pallets"] for i in v), "best": sum(i["best"] for i in v), "room": room, "cost": sum(i["cost"] for i in v), "lead_days": max(i["lead_days"] for i in v), "items": sorted(v, key=lambda i: i["days_left"] if i["days_left"] is not None else 0)} for s, v in by.items()]
    return sorted(out, key=lambda s: -s["pallets"])


def reserve_room(w: World, days: float) -> int:
    """Pallets that fit in reserve ``days`` from now: what is empty, less what is on its way, plus what sales will empty."""
    free = sum(1 for l in w.locs.values() if l.kind == "reserve" and not l.blocked and not w.by_loc.get(l.id))
    coming = sum(i.left if i.status == "unloading" else i.pallets for i in w.inbound.values())
    return max(0, int(free - coming + days * sum(k.units_day / k.per_pallet for k in w.skus.values())))


@router.post("/api/reorder")
def order_stock(body: dict = Body(...)):
    """Book the suggested delivery of one supplier: ``{supplier, items: [{sku_id, pallets}]}``."""
    with change("Stock was ordered") as w:
        items = [{"sku_id": int(i["sku_id"]), "pallets": int(i["pallets"])} for i in body.get("items") or []]
        lead = max((w.skus[i["sku_id"]].lead_days for i in items if i["sku_id"] in w.skus), default=2)
        day = (w.now + timedelta(days=max(1, round(lead)))).date()
        t = add_inbound(w, {"supplier": body.get("supplier"), "lines": items, "appt": (datetime(day.year, day.month, day.day) + timedelta(minutes=seed.APPTS[len(w.inbound) % 6])).isoformat()})
        out = {"id": t.id, "number": t.number, "appt": iso(t.appt), "pallets": t.pallets}
    return out


# ----------------------------------------------------------------------------- slotting
def _trips(w: World, days: int = 7) -> tuple[dict[str, list[list[int]]], float]:
    """Products on each pick trip of the last days. Before there is history, the open orders stand in for it."""
    out: dict[str, list[list[int]]] = {"case": [], "each": []}
    a = w.now - timedelta(days=days)
    first = w.now
    for t in w.db.scalars(select(M.Task).where(M.Task.kind.in_(("case", "each")), M.Task.status == "done", M.Task.end >= a)):
        out[t.kind].append([s["sku_id"] for s in t.data.get("stops", [])])
        first = min(first, t.end)
    span = max(0.5, (w.now - first).total_seconds() / 86400)
    if len(out["case"]) + len(out["each"]) < 60:
        out = {"case": [], "each": []}
        span = 1.0
        cart: list[int] = []
        n = 0
        rows = w.db.execute(select(M.OrderLine.order_id, M.OrderLine.sku_id).join(M.Order, M.Order.id == M.OrderLine.order_id).where(M.Order.status.not_in(("future", "cancelled"))).order_by(M.Order.due, M.OrderLine.order_id)).all()
        by: dict[int, list[int]] = defaultdict(list)
        for o, k in rows:
            by[o].append(k)
        for ks in by.values():
            c = [k for k in ks if w.skus[k].kind == "case"]
            if c:
                out["case"].append(c)
            cart += [k for k in ks if w.skus[k].kind == "each"]
            n += 1
            if n % 12 == 0 and cart:
                out["each"].append(cart)
                cart = []
        if cart:
            out["each"].append(cart)
    return out, span


@router.get("/api/slotting")
def slotting(db: Session = Depends(dbm.get_db), fresh: bool = False):
    """Which products should change pick location, best payback first."""
    w = World(db)
    hit = derived.get((w.st.company_id, "slotting"))
    if hit and not fresh and time.monotonic() - hit[0] < 600 and hit[1] == w.now.date():
        out = hit[2]
    else:
        trips, days = _trips(w)
        out = {"moves": [], "kinds": {}, "days": round(days, 1), "at": iso(w.now)}
        at = {k.id: k.face_id for k in w.skus.values() if k.face_id}
        for kind in ("case", "each"):
            lay = replace(w.lay, home=w.places["case_start" if kind == "case" else "each_start"])
            faces = [L.Face(l.id, l.pt, l.height_in, l.zone, l.kind, 9999.0 if kind == "case" else l.max_lb, l.hazmat) for l in w.locs.values() if l.kind == kind and not l.blocked]
            items = [L.Item(k.id, k.kind, k.lines_day, k.units_day, k.lb, k.zone, k.hazmat, max(1, k.face_max), k.name) for k in w.skus.values() if k.kind == kind and k.face_id]
            p = L.optimize(items, faces, at, trips[kind], days, lay, w.std, max_moves=30, budget_s=1.5)
            per = w.cfg.wage / 3600 / (w.cfg.utilization / 100) * 300  # a year of working days
            out["kinds"][kind] = {"walk_before": round(p.walk_before_ft), "walk_after": round(p.walk_after_ft), "hours_before": round(p.before_s / 3600, 2), "hours_after": round(p.after_s / 3600, 2), "year": round((p.before_s - p.after_s) * per), "moves": len(p.moves)}
            for m in p.moves:
                k, b = w.skus[m.item], w.skus[m.swap] if m.swap else None
                out["moves"].append({"sku_id": k.id, "sku": k.code, "name": k.name, "kind": kind, "abc": k.abc, "lines_day": round(k.lines_day, 1), "from": w.locs[m.frm].code, "to": w.locs[m.to].code, "from_id": m.frm, "to_id": m.to, "swap_id": m.swap, "swap": b.code if b else None, "swap_name": b.name if b else None,
                                     "minutes": m.minutes, "saves_min_day": round(m.saves_s / 60, 1), "year": round(m.saves_s * per), "payback_days": m.payback_days if m.payback_days < 9999 else None})
        out["moves"].sort(key=lambda m: -m["saves_min_day"] / m["minutes"])
        no_face = [k for k in w.skus.values() if not k.face_id and k.active]
        taken = {k.face_id for k in w.skus.values() if k.face_id}
        out["new"] = []
        for k in no_face[:20]:
            faces = [L.Face(l.id, l.pt, l.height_in, l.zone, l.kind, 9999.0 if k.kind == "case" else l.max_lb, l.hazmat) for l in w.locs.values() if l.kind == k.kind and not l.blocked]
            opts = L.best_faces(L.Item(k.id, k.kind, k.lines_day, k.units_day, k.lb, k.zone, k.hazmat), faces, taken, w.lay, w.std)
            out["new"].append({"sku_id": k.id, "sku": k.code, "name": k.name, "options": [{"loc_id": i, "loc": w.locs[i].code, "why": why} for i, _c, why in opts]})
        derived[w.st.company_id, "slotting"] = (time.monotonic(), w.now.date(), out)
    busy = {}
    for t in w.tasks.values():
        if t.kind == "move":
            busy[t.data["sku_id"]] = t.status
    return {**out, "under_way": len(busy), "moves": [{**m, "status": busy.get(m["sku_id"])} for m in out["moves"] if w.skus[m["sku_id"]].face_id == m["from_id"] and (not m["swap_id"] or w.skus[m["swap_id"]].face_id == m["to_id"])],
            "free": sum(1 for l in w.locs.values() if l.kind in ("case", "each") and not l.blocked) - sum(1 for k in w.skus.values() if k.face_id)}


def start_moves(w: World, moves: list[dict]) -> int:
    n = 0
    busy = {t.data["sku_id"] for t in w.tasks.values() if t.kind == "move"} | {t.data.get("swap_id") for t in w.tasks.values() if t.kind == "move"}
    holder = {k.face_id: k for k in w.skus.values() if k.face_id}
    for m in moves:
        k, to = w.skus.get(int(m["sku_id"])), w.locs.get(int(m["to_id"]))
        if k is None or to is None or not k.face_id or k.id in busy:
            continue
        if to.kind != k.kind or to.zone != k.zone or to.hazmat != k.hazmat or to.blocked:
            bad(f"{k.name} may not go to {to.code}.")
        b = holder.get(to.id)
        if b is not None and (b.id in busy or b.id == k.id):
            continue
        frm = w.locs[k.face_id]
        mins = 9.0 if k.kind == "case" else 5.0
        t = new_task(w, "move", status="released", released_at=w.now, std_s=mins * 60 * (2 if b else 1), lines=1, units=w.on_face(k.id), why=f"{k.name} is ordered {k.lines_day:.0f} times a day. {to.code} is closer to where trips start.",
                     data={"sku_id": k.id, "sku": k.code, "name": k.name, "from": frm.code, "from_id": frm.id, "to": to.code, "to_id": to.id, "swap_id": b.id if b else None, "swap": b.code if b else None})
        w.db.flush()
        w.tasks[t.id] = t
        busy |= {k.id, b.id if b else 0}
        n += 1
    return n


@router.post("/api/slotting")
def apply_slotting(body: dict = Body(...)):
    """Send moves to the floor. They are done when nothing more urgent is waiting."""
    with change() as w:
        n = start_moves(w, body.get("moves") or [])
        if not n:
            bad("These moves are already on the floor or no longer apply.")
        w.log("slotting", f"{n} product{'s' if n > 1 else ''} will move to a better pick location.", "", None, who())
        w.dirty("Re-slotting was started")
    return {"started": n}


@router.post("/api/skus/{sid}/face")
def set_face(sid: int, body: dict = Body(...)):
    """Give a product without a pick location one."""
    with change("A product got a pick location") as w:
        k, l = w.db.get(M.Sku, sid), w.locs.get(int(body.get("loc_id") or 0))
        if k is None or l is None or k.face_id:
            bad("Choose a product without a pick location, and a free location.")
        if l.kind != k.kind or l.zone != k.zone or l.hazmat != k.hazmat:
            bad(f"{k.name} may not go to {l.code}.")
        if any(x.face_id == l.id for x in w.skus.values()):
            bad(f"{l.code} already has a product.")
        k.face_id = l.id
        k.face_max = k.face_max or (int(1.5 * k.per_pallet) if k.kind == "case" else 6 * k.per_case)
        k.face_min = k.face_min or max(k.per_case, k.face_max // 3)
        for f in ("face_id", "face_max", "face_min"):
            setattr(w.skus[sid], f, getattr(k, f))
        w.log("slotting", f"{k.name} gets {l.code} as its pick location.", "sku", sid, who())
        w.db.flush()
        forget(w.st.company_id)
    return {"ok": True}


__all__ = ["router", "date"]
