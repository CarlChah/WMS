"""Kits: something sold under one code that is put together at the packing table from products in stock.

A kit has no stock of its own. When an order asks for one, its parts become lines of the order, so they are reserved, picked and
refilled like everything else, and the packing work says what to put together.
"""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Body, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import db as dbm
from . import models as M
from . import services as S
from .core import bad, who, write

router = APIRouter(tags=["kits"])


def by_code(db: Session) -> dict[str, M.Kit]:
    return {k.code.lower(): k for k in db.scalars(select(M.Kit).where(M.Kit.active.is_(True)).order_by(M.Kit.code))}


def add(lines: dict[int, int], kits: dict[str, dict], kit: M.Kit, n: int) -> None:
    """Put ``n`` of a kit on an order: its parts on ``lines`` (product -> units), and what to put together on ``kits``."""
    for p in kit.parts:
        lines[p["sku_id"]] = lines.get(p["sku_id"], 0) + p["qty"] * n
    row = kits.setdefault(kit.code, {"code": kit.code, "name": kit.name, "qty": 0, "parts": kit.parts})
    row["qty"] += n


def free(db: Session) -> dict[int, int]:
    """Units of each product that no open order needs yet."""
    have = dict(db.execute(select(M.Stock.sku_id, func.sum(M.Stock.qty)).where(M.Stock.status == "available").group_by(M.Stock.sku_id)).all())
    want = dict(db.execute(select(M.OrderLine.sku_id, func.sum(M.OrderLine.qty - M.OrderLine.picked)).join(M.Order, M.Order.id == M.OrderLine.order_id).where(M.Order.status.in_(("open", "working", "hold"))).group_by(M.OrderLine.sku_id)).all())
    return {k: max(0, int(n) - int(want.get(k) or 0)) for k, n in have.items()}


def can_make(kit: M.Kit, left: dict[int, int]) -> int:
    return min((left.get(p["sku_id"], 0) // p["qty"] for p in kit.parts), default=0)


def shown(o: M.Order, skus: dict) -> list[dict]:
    """The kits of an order with the names of their parts."""
    return [{"code": k["code"], "name": k["name"], "qty": k["qty"], "parts": [{"sku": skus[p["sku_id"]].code, "name": skus[p["sku_id"]].name, "qty": p["qty"]} for p in k["parts"] if p["sku_id"] in skus]} for k in o.kits or []]


@router.get("/api/kits")
def kits(db: Session = Depends(dbm.get_db)):
    now, left = S.sim(db).now, free(db)
    skus = {s.id: s for s in db.scalars(select(M.Sku))}
    sold: dict[str, int] = {}
    for (ks,) in db.execute(select(M.Order.kits).where(M.Order.status.not_in(("future", "cancelled")), M.Order.created >= now - timedelta(days=30))):
        for k in ks or []:
            sold[k["code"]] = sold.get(k["code"], 0) + k["qty"]
    out = []
    for k in by_code(db).values():
        n = can_make(k, left)
        parts = [{"sku_id": p["sku_id"], "qty": p["qty"], "code": skus[p["sku_id"]].code, "name": skus[p["sku_id"]].name, "kind": skus[p["sku_id"]].kind, "per_pallet": skus[p["sku_id"]].per_pallet, "per_case": skus[p["sku_id"]].per_case,
                  "free": left.get(p["sku_id"], 0), "limit": left.get(p["sku_id"], 0) // p["qty"] == n} for p in k.parts]
        out.append({"id": k.id, "code": k.code, "name": k.name, "parts": parts, "can_make": n, "sold": sold.get(k.code, 0), "value": round(sum(skus[p["sku_id"]].value * p["qty"] for p in k.parts), 2)})
    return out


def _fill(db: Session, k: M.Kit, body: dict) -> None:
    k.name = " ".join(str(body.get("name") or k.name or "").split())[:120]
    if not k.name:
        bad("Enter a name.")
    if "parts" in body or not k.parts:
        got: dict[int, int] = {}
        for p in body.get("parts") or []:
            s = db.get(M.Sku, int(p.get("sku_id") or 0)) if p.get("sku_id") else db.scalars(select(M.Sku).where(func.lower(M.Sku.code) == str(p.get("sku") or "").strip().lower())).first()
            if s is None:
                bad(f"There is no product {p.get('sku') or p.get('sku_id')}.")
            if s.kind != "each":
                bad(f"{s.name} is picked by the case. A kit is put together at the packing table, from products picked by the piece.")
            n = int(p.get("qty") or 0)
            if not 0 < n <= 1000:
                bad(f"Enter how many of {s.name} go into one kit.")
            got[s.id] = got.get(s.id, 0) + n
        if not got or sum(got.values()) < 2:
            bad("A kit has at least two pieces in it.")
        if len(got) > 50:
            bad("A kit can have at most 50 different products.")
        k.parts = [{"sku_id": i, "qty": n} for i, n in got.items()]


def saved(db: Session, k: M.Kit) -> dict:
    code = dict(db.execute(select(M.Sku.id, M.Sku.code).where(M.Sku.id.in_([p["sku_id"] for p in k.parts]))).all())
    return {"code": k.code, "name": k.name, "active": k.active, "parts": [[code[p["sku_id"]], p["qty"]] for p in k.parts]}


@router.post("/api/kits")
def add_kit(body: dict = Body(...)):
    from .records import remember

    code = " ".join(str(body.get("code") or "").split())[:40]
    if not code:
        bad("Enter a code. Orders ask for the kit by this code.")
    with write() as db:
        if db.scalar(select(M.Sku.id).where(func.lower(M.Sku.code) == code.lower())):
            bad(f"{code} is already the code of a product.")
        k = db.scalars(select(M.Kit).where(func.lower(M.Kit.code) == code.lower())).first()
        if k is not None and k.active:
            bad(f"There is a kit with the code {code} already.")
        k = k or M.Kit(code=code, name="", parts=[])
        k.active = True
        _fill(db, k, {**body, "parts": body.get("parts") or []})
        db.add(k)
        db.flush()
        S.log(db, S.sim(db).now, "product", f"The kit {k.name} ({k.code}) was added.", "", None, who())
        remember(db, "kits", [saved(db, k)])
        return {"id": k.id, "code": k.code, "name": k.name}


@router.patch("/api/kits/{kid}")
def edit_kit(kid: int, body: dict = Body(...)):
    """Name and parts, for orders that come in from now on."""
    from .records import remember

    with write() as db:
        k = db.get(M.Kit, kid)
        if k is None:
            bad("No such kit.", 404)
        _fill(db, k, body)
        db.flush()
        remember(db, "kits", [saved(db, k)])
    return {"ok": True}


@router.delete("/api/kits/{kid}")
def drop_kit(kid: int):
    from .records import remember

    with write() as db:
        k = db.get(M.Kit, kid)
        if k is None:
            bad("No such kit.", 404)
        k.active = False
        S.log(db, S.sim(db).now, "product", f"The kit {k.name} ({k.code}) is no longer sold.", "", None, who())
        remember(db, "kits", [saved(db, k)])
    return {"ok": True}
