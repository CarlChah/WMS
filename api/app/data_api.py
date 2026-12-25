"""The Your data screen: download the template, check a workbook, load it, and go back to the sample. Also CSV exports."""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timedelta
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import auth, config, warehouse, workbook
from . import models as M
from . import services as S
from .core import bad, iso
from .db import get_db
from .services import LOCK, utcnow

router = APIRouter(prefix="/api/data", tags=["data"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _file(data: bytes, name: str, mime: str = XLSX) -> Response:
    return Response(content=data, media_type=mime, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


def _state(db: Session) -> dict:
    co, st = S.company(db), S.sim(db)

    def n(model, *where) -> int:
        return db.scalar(select(func.count()).select_from(model).where(*where)) or 0

    row = warehouse.stored(db)
    return {"source": warehouse.source(db), "live": S.live(st), "company": co.name, "sample_company": config.DEMO_COMPANY,
            "loaded": {"products": n(M.Sku), "locations": n(M.Location, M.Location.kind != "dock"), "stock": n(M.Stock), "customers": n(M.Customer), "people": n(M.Worker, M.Worker.active.is_(True)), "orders": n(M.Order), "start": iso(st.start)},
            "upload": None if row is None else {"company": row.name, "filename": row.filename, "saved": iso(row.created), "summary": row.summary}, "limits": {**workbook.LIMITS, "megabytes": workbook.MAX_BYTES // (1024 * 1024)}}


@router.get("")
def data_state(db: Session = Depends(get_db)):
    return _state(db)


@router.get("/format")
def data_format():
    return workbook.spec()


@router.get("/template.xlsx")
def template():
    return _file(workbook.template_bytes(), "wms-template.xlsx")


@router.get("/sample.xlsx")
def sample():
    from .link_api import sample_dataset

    ds, orders = sample_dataset()
    return _file(workbook.write_workbook(ds, orders, f"This is the sample warehouse, {config.DEMO_COMPANY}, in the upload format: a full-size example to copy from."), "wms-sample-data.xlsx")


async def _body(request: Request) -> bytes:
    too_big = HTTPException(413, f"The file is larger than {workbook.MAX_BYTES // (1024 * 1024)} MB, the most one upload can be.")
    size = request.headers.get("content-length")
    if size and size.isdigit() and int(size) > workbook.MAX_BYTES:
        raise too_big
    chunks, total = [], 0
    async for c in request.stream():
        total += len(c)
        if total > workbook.MAX_BYTES:
            raise too_big
        chunks.append(c)
    return b"".join(chunks)


def _name(db: Session) -> str:
    """What the warehouse is called when the file does not say: the company of the account."""
    co = S.company(db)
    return co.account_name if co.kind == "account" else ""


def _json(text: str, kind: type):
    try:
        v = json.loads(text) if text else None
    except ValueError:
        v = 0
    if v is not None and not isinstance(v, kind):
        bad("The upload is not complete. Choose the files again.")
    return v


def _parts(text: str) -> list[dict] | None:
    """Name and size of every file, when several are sent as one body."""
    v = _json(text, list)
    if v is not None and not (0 < len(v) <= 20 and all(isinstance(p, dict) and isinstance(p.get("name"), str) and isinstance(p.get("size"), int) and p["size"] >= 0 for p in v)):
        bad("Send 20 files at a time at most.")
    return v


@router.post("/check")
async def check(request: Request, filename: str = Query("", max_length=200), parts: str = Query("", max_length=6000), match: str = Query("", max_length=8000), db: Session = Depends(get_db)):
    """Read the files and report every problem and how they were understood. Nothing is saved."""
    from starlette.concurrency import run_in_threadpool

    return (await run_in_threadpool(workbook.read_workbook, await _body(request), filename, _parts(parts), _json(match, dict), _name(db)))[1]


def _not_live(db: Session) -> None:
    if S.live(S.sim(db)):
        bad("The warehouse runs for real, and this would erase its records. Leave live mode first.", 409)


def _load(ds: dict, filename: str, report: dict, db: Session) -> dict:
    with LOCK:
        _not_live(db)
        try:
            warehouse.replace(db, ds)
            for old in db.scalars(select(M.StoredDataset)):
                db.delete(old)
            db.add(M.StoredDataset(name=ds["company"], filename=filename, payload={k: v for k, v in ds.items() if k != "source"}, summary=report["summary"], created=utcnow()))
            S.sim(db).running = False
            db.commit()
        except Exception:
            db.rollback()
            raise
        return {**report, "loaded": True, "state": _state(db)}


@router.post("/upload")
async def upload(request: Request, filename: str = Query("", max_length=200), parts: str = Query("", max_length=6000), match: str = Query("", max_length=8000), db: Session = Depends(get_db)):
    """Check a workbook and, if it is clean, load it in place of the current warehouse."""
    from starlette.concurrency import run_in_threadpool

    ds, report = await run_in_threadpool(workbook.read_workbook, await _body(request), filename, _parts(parts), _json(match, dict), _name(db))
    if ds is None:
        return {**report, "loaded": False}
    return await run_in_threadpool(_load, ds, filename, report, db)


@router.post("/orders")
async def import_orders(request: Request, save: bool = Query(False)):
    """More orders for the warehouse that is running, from a CSV or Excel file with the columns of the Orders sheet. Without ``save``: what they would do."""
    from starlette.concurrency import run_in_threadpool

    from . import orders

    def work(data: bytes) -> dict:
        rows, rep = workbook.read_orders(data)
        whole = [r for r in rows if all(k in r for k in ("number", "customer", "sku", "qty"))]  # rows with a bad cell are reported already
        return orders.bring_in(whole, rep, save) if whole else rep.out()

    return await run_in_threadpool(work, await _body(request))


@router.post("/activate")
def activate(body: dict = Body(...), db: Session = Depends(get_db)):
    """Switch between the sample and the saved upload. Either one starts from its first morning."""
    want = body.get("source")
    if want not in ("sample", "upload"):
        bad("source is sample or upload.")
    with LOCK:
        _not_live(db)
        try:
            warehouse.restart(db, want=want)
            S.sim(db).running = False
            db.commit()
        except LookupError as e:
            db.rollback()
            raise HTTPException(404, str(e)) from None
        except Exception:
            db.rollback()
            raise
        return _state(db)


@router.post("/live")
def go_live(body: dict = Body(...), db: Session = Depends(get_db)):
    """``{on: true, tz}`` starts the uploaded warehouse for real: on the wall clock of ``tz``, with people confirming their own work.
    ``{on: false}`` goes back to practice, from the upload's first morning."""
    if auth.principal().role != "owner":
        bad("Only the account owner can switch live mode.", 403)
    on = bool(body.get("on"))
    if on and S.company(db).kind == "guest":
        bad("Save this demo to an account first. A demo is deleted after a day.", 403)
    if on:
        try:
            now = S.wall(str(body.get("tz") or "")).replace(second=0)
        except Exception:
            bad("That time zone is not known.")
    with LOCK:
        if on == bool(S.live(S.sim(db))):
            bad("Live mode is already on." if on else "Live mode is already off.", 409)
        try:
            if on:
                if warehouse.source(db) != "upload":
                    bad("Load your own workbook first. The sample warehouse is for practice.", 409)
                warehouse.go_live(db, now, str(body["tz"]))
            else:
                warehouse.restart(db, want="upload")
                S.sim(db).running = False
            db.commit()
        except HTTPException:
            raise
        except Exception:
            db.rollback()
            raise
        return _state(db)


# ----------------------------------------------------------------------------- exports
def _csv(rows: list[dict], name: str) -> Response:
    f = io.StringIO()
    if rows:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        for r in rows:  # a cell that starts like a formula is kept as text
            w.writerow({k: "'" + v if isinstance(v, str) and v[:1] in "=+-@" and v else v for k, v in r.items()})
    return _file(f.getvalue().encode("utf-8-sig"), name, "text/csv")


@router.get("/export/{what}.csv")
def export(what: str, db: Session = Depends(get_db), days: int = Query(7, ge=1, le=60)):
    now = S.sim(db).now
    a = datetime(now.year, now.month, now.day) - timedelta(days=days - 1)
    if what == "orders":
        rows = [{"order": o.number, "customer": c, "status": o.status, "priority": o.priority, "created": iso(o.created), "due": iso(o.due), "promised": iso(o.promised), "shipped": iso(o.shipped_at), "missed_truck": o.missed, "short": o.short, "pallets": o.pallets, "cartons": len(o.cartons or [])}
                for o, c in db.execute(select(M.Order, M.Customer.name).join(M.Customer, M.Customer.id == M.Order.customer_id).where(M.Order.status != "future", M.Order.created >= a).order_by(M.Order.id))]
    elif what == "tasks":
        names = dict(db.execute(select(M.Worker.id, M.Worker.name)).all())
        rows = [{"task": t.number, "kind": t.kind, "person": names.get(t.worker_id, ""), "start": iso(t.start), "end": iso(t.end), "standard_s": round(t.std_s), "actual_s": round(t.actual_s), "feet": round(t.feet), "empty_ft": round(t.empty_ft), "units": t.units, "lines": t.lines} for t in db.scalars(select(M.Task).where(M.Task.status == "done", M.Task.end >= a).order_by(M.Task.end))]
    elif what == "stock":
        rows = [{"product": k.code, "name": k.name, "location": l, "pallet": s.lpn, "quantity": s.qty, "lot": s.lot, "expires": iso(s.expiry), "status": s.status} for s, k, l in db.execute(select(M.Stock, M.Sku, M.Location.code).join(M.Sku, M.Sku.id == M.Stock.sku_id).join(M.Location, M.Location.id == M.Stock.location_id).order_by(M.Sku.code, M.Location.code))]
    elif what == "history":
        names = dict(db.execute(select(M.Sku.id, M.Sku.code)).all())
        rows = [{"time": iso(t.ts), "kind": t.kind, "product": names.get(t.sku_id, ""), "quantity": t.qty, "from": t.frm, "to": t.to, "reference": t.ref, "by": t.actor} for t in db.scalars(select(M.Txn).where(M.Txn.ts >= a).order_by(M.Txn.id).limit(100000))]
    elif what == "invoices":  # every one, a row for each line: the shape accounting programs import
        rows = [{"invoice": v.number, "client": v.bill_to.get("name", ""), "date": iso(v.made), "due": iso(v.due), "from": iso(v.start), "to": iso(v.end), "status": v.status, "item": l["label"], "quantity": l["qty"], "unit": l["unit"], "price": l["price"], "amount": l["amount"]}
                for v in db.scalars(select(M.Invoice).where(M.Invoice.status != "void").order_by(M.Invoice.id)) for l in [*v.lines, *([{"label": "Sales tax", "qty": 1, "unit": "", "price": v.tax, "amount": v.tax}] if v.tax else [])]]
    else:
        bad("There is no such export.", 404)
    return _csv(rows, f"wms-{what}-{now:%Y-%m-%d}.csv")


__all__ = ["router", "auth"]
