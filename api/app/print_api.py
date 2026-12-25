"""What goes on paper: work sheets for people without a phone, packing slips, shipping labels and location labels."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import address as A
from . import db as dbm
from . import kits
from . import models as M
from . import services as S
from .core import bad, iso, task_row

router = APIRouter(prefix="/api/print", tags=["print"])
MOST = 300  # documents in one go


def _ids(ids: str) -> list[int]:
    out = [int(x) for x in ids.split(",") if x.strip().isdigit()]
    if len(out) > MOST:
        bad(f"Print {MOST} at a time at most.")
    return out


@router.get("/work")
def work(db: Session = Depends(dbm.get_db), ids: str = "", kind: str = "", worker_id: int | None = None):
    """The sheet somebody carries. Without ids: all released work, which no longer changes."""
    names = dict(db.execute(select(M.Worker.id, M.Worker.name)).all())
    sq = select(M.Task).where(M.Task.id.in_(_ids(ids))) if ids else select(M.Task).where(M.Task.status.in_(("released", "active")))
    if kind:
        sq = sq.where(M.Task.kind == kind)
    if worker_id:
        sq = sq.where(M.Task.worker_id == worker_id)
    tasks = list(db.scalars(sq.order_by(M.Task.worker_id, M.Task.plan_start, M.Task.id).limit(MOST)))
    if ids and not tasks:
        bad("This work was replaced by a newer plan. Open it again from Tasks.", 404)
    order_ids = {i for t in tasks for i in t.data.get("orders", ())}
    orders = {o.id: o for o in db.scalars(select(M.Order).where(M.Order.id.in_(order_ids)))}
    lines: dict[int, list] = {}
    packing = {i for t in tasks if t.kind == "pack" for i in t.data["orders"]}
    for ln, k in db.execute(select(M.OrderLine, M.Sku).join(M.Sku, M.Sku.id == M.OrderLine.sku_id).where(M.OrderLine.order_id.in_(packing), M.Sku.kind == "each").order_by(M.OrderLine.id)):
        lines.setdefault(ln.order_id, []).append({"sku": k.code, "name": k.name, "qty": ln.picked or ln.qty - ln.short})
    skus = {k.id: k for k in db.scalars(select(M.Sku).where(M.Sku.id.in_({p["sku_id"] for t in tasks if t.kind == "receive" for p in t.data["pallets"]})))}
    out = []
    for t in tasks:
        d = t.data
        tote = {o: n for n, o in enumerate(d["orders"], 1)} if t.kind == "each" else {}
        row = {**task_row(t, names), **{k: d[k] for k in ("from", "to", "sku", "name", "qty", "lpn", "loc", "door") if k in d}, "ref": d.get("number") or d.get("order") or ""}
        row["stops"] = [{"loc": s["loc"], "sku": s["sku"], "name": s["name"], "qty": s["qty"], "order": s["order"], "tote": tote.get(s["order_id"])} for s in d.get("stops", ())]
        row["order_list"] = [{"number": o.number, "ship_to": o.ship_to, "pallets": o.pallets, "items": lines.get(i, [])} for i in d.get("orders", ()) if (o := orders.get(i))]
        if t.kind == "receive":
            row["pallets"] = [{"sku": skus[p["sku_id"]].code, "name": skus[p["sku_id"]].name, "qty": p["qty"], "lot": p.get("lot") or "", "expiry": p.get("expiry") or ""} for p in d["pallets"]]
        out.append(row)
    return {"site": S.company(db).name, "now": iso(S.sim(db).now), "items": out}


def _orders(db: Session, ids: str, departure_id: int | None) -> list[M.Order]:
    if not ids and not departure_id:
        bad("Choose an order or a truck.")
    sq = select(M.Order).where(M.Order.status.not_in(("future", "cancelled")))
    sq = sq.where(M.Order.id.in_(_ids(ids))) if ids else sq.where(M.Order.departure_id == departure_id)
    out = list(db.scalars(sq.order_by(M.Order.number).limit(MOST + 1)))
    if not out:
        bad("There is nothing to print here.", 404)
    if len(out) > MOST:
        bad(f"This truck has more than {MOST} orders. Print them from the orders themselves.")
    return out


def _head(db: Session, orders: list[M.Order]) -> dict[int, dict]:
    cust = {c.id: c for c in db.scalars(select(M.Customer).where(M.Customer.id.in_({o.customer_id for o in orders})))}
    dep = {d.id: d for d in db.scalars(select(M.Departure).where(M.Departure.id.in_({o.departure_id for o in orders if o.departure_id})))}
    out = {}
    for o in orders:
        c, d = cust[o.customer_id], dep.get(o.departure_id)
        out[o.id] = {"id": o.id, "number": o.number, "ref": o.ref, "note": o.note, "customer": c.name, "ship_to": o.ship_to or c.name, "address": A.lines(a := A.of(o, c)), "street_missing": not A.complete(a),
                     "route": d.route if d else "", "carrier": d.carrier if d else "", "leaves": iso(o.due), "packed": o.status in ("packed", "loaded", "shipped")}
    return out


@router.get("/invoices")
def invoices(db: Session = Depends(dbm.get_db), ids: str = ""):
    from .billing import invoice_page

    co = S.company(db)
    rows = list(db.scalars(select(M.Invoice).where(M.Invoice.id.in_(_ids(ids))).order_by(M.Invoice.number)))
    if not rows:
        bad("Choose an invoice.", 404)
    return {"site": co.name, "now": iso(S.sim(db).now), "items": [invoice_page(db, v) for v in rows]}


@router.get("/slips")
def slips(db: Session = Depends(dbm.get_db), ids: str = "", departure_id: int | None = None):
    orders = _orders(db, ids, departure_id)
    head = _head(db, orders)
    items: dict[int, list] = {}
    for ln, k in db.execute(select(M.OrderLine, M.Sku).join(M.Sku, M.Sku.id == M.OrderLine.sku_id).where(M.OrderLine.order_id.in_(list(head))).order_by(M.OrderLine.id)):
        items.setdefault(ln.order_id, []).append({"sku": k.code, "name": k.name, "qty": ln.qty, "sent": ln.picked, "unit": "cases" if k.kind == "case" else "pieces"})
    parts = {s.id: s for s in db.scalars(select(M.Sku).where(M.Sku.id.in_({p["sku_id"] for o in orders for k in o.kits or [] for p in k["parts"]})))}
    return {"site": S.company(db).name, "now": iso(S.sim(db).now), "items": [{**head[o.id], "items": items.get(o.id, []), "pallets": o.pallets, "boxes": len(o.cartons or []), "kits": kits.shown(o, parts)} for o in orders]}


@router.get("/labels")
def labels(db: Session = Depends(dbm.get_db), ids: str = "", departure_id: int | None = None):
    """One label per box and one per pallet. An order gets them when it is packed, because its boxes are not known before."""
    orders = _orders(db, ids, departure_id)
    head = _head(db, orders)
    out = []
    for o in orders:
        h = head[o.id]
        if not h["packed"]:
            continue
        boxes = o.cartons or []
        out += [{**h, "what": "Box", "n": i, "of": len(boxes), "code": f"{o.number}-B{i}", "detail": f"{b['box']}, {b['lb']} lb"} for i, b in enumerate(boxes, 1)]
        out += [{**h, "what": "Pallet", "n": i, "of": o.pallets, "code": f"{o.number}-P{i}", "detail": ""} for i in range(1, o.pallets + 1)]
    return {"site": S.company(db).name, "now": iso(S.sim(db).now), "items": out, "waiting": sum(not h["packed"] for h in head.values())}


@router.get("/locations")
def locations(db: Session = Depends(dbm.get_db), q: str = Query("", max_length=40), ids: str = ""):
    sq = select(M.Location).where(M.Location.kind != "dock")
    sq = sq.where(M.Location.id.in_(_ids(ids))) if ids else sq.where(M.Location.code.istartswith(q.strip(), autoescape=True))
    rows = list(db.scalars(sq.order_by(M.Location.code).limit(1001)))
    return {"site": S.company(db).name, "now": iso(S.sim(db).now), "items": [{"code": l.code, "kind": l.kind, "zone": l.zone, "hazmat": l.hazmat} for l in rows[:1000]], "more": len(rows) > 1000}
