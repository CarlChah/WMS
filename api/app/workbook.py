"""A company's own warehouse from one Excel file.

Only ``Products`` and ``Orders`` are needed. Every other sheet replaces a sensible standard: without a ``Locations``
sheet a building of the right size is laid out, without ``People`` there is a standard crew, and so on. The report says
what was filled in. Problems are told with sheet, row and column, in words the person who made the file understands.
"""
from __future__ import annotations

import io
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from . import address as A
from . import intake, rates, rules, seed

MAX_BYTES = 12 * 1024 * 1024
LIMITS = {"Products": 6000, "Orders": 60000, "Stock": 30000, "Locations": 20000, "Customers": 5000, "Trucks": 200, "People": 400, "Kits": 5000, "Deliveries": 5000, "Rules": 100, "Storage clients": 500}
GUESSED = {("Products", "name"), ("Products", "kind"), ("Products", "per_pallet")}  # wanted, but filled in when missing
SKILL_WORDS = {"receiving": "dock", "loading": "dock", "dock": "dock", "receive": "dock", "lift": "lift", "lift truck": "lift", "forklift": "lift", "reach truck": "lift", "case": "case", "cases": "case", "case picking": "case", "piece": "each", "pieces": "each",
               "piece picking": "each", "each": "each", "eaches": "each", "pack": "pack", "packing": "pack", "count": "count", "counting": "count"}


@dataclass
class Col:
    key: str
    name: str
    kind: str  # text | int | number | date | time | datetime | choice | bool
    need: bool = False
    help: str = ""
    example: object = ""
    choices: tuple = ()
    also: tuple = ()  # other headings that mean the same
    lo: float | None = None
    hi: float | None = None


C = Col
SHEETS: dict[str, tuple[str, list[Col]]] = {
    "Products": ("One row for each product. Leave it out and the products on the orders are used, with standard sizes.", [
        C("code", "Product code", "text", True, "Your own code. Every other sheet uses it.", "A-100", also=("sku", "item", "item number", "product", "code")),
        C("name", "Name", "text", True, "What it is called on screens and labels.", "Sparkling water 24 x 12 oz", also=("description", "product name")),
        C("kind", "Picked by", "choice", True, "case: people pick full cases onto a pallet. piece: people pick single pieces into a tote.", "case", ("case", "piece"), also=("pick unit", "unit", "uom")),
        C("per_pallet", "Units on a pallet", "int", True, "Cases on a full pallet for case products, pieces on a full pallet for piece products.", 60, also=("pallet quantity", "units per pallet", "cases per pallet"), lo=1, hi=1e6),
        C("per_case", "Pieces in a case", "int", False, "Only for piece products. Refills are done in full cases.", 1, also=("case pack", "units per case"), lo=1, hi=1e5),
        C("on_hand", "On hand", "int", False, "Units in the building now. Use the Stock sheet instead if you know the locations and lots.", 420, also=("stock", "qty on hand", "quantity on hand"), lo=0, hi=1e8),
        C("units_day", "Units sold a day", "number", False, "Left empty, it is worked out from the orders.", 45, also=("daily demand", "units per day"), lo=0, hi=1e7),
        C("loc", "Pick location", "text", False, "Where pickers find it. Left empty, the system chooses.", "", also=("location", "pick face", "bin")),
        C("face_min", "Refill at", "int", False, "Refill the pick location when it falls to this many units.", "", also=("min", "minimum"), lo=0, hi=1e6),
        C("face_max", "Pick location holds", "int", False, "The most units that fit in the pick location.", "", also=("max", "maximum"), lo=1, hi=1e6),
        C("client", "Client", "text", False, "Whose goods these are, when you store for other companies. Empty: your own.", "", also=("client code", "client name", "owner", "stored for")),
        C("family", "Family", "text", False, "A product group, for reports.", "Beverages", also=("category", "group")),
        C("zone", "Temperature", "choice", False, "", "ambient", ("ambient", "chilled")),
        C("hazmat", "Hazardous", "bool", False, "Hazardous goods are kept apart.", "no"),
        C("l_in", "Length in", "number", False, "Size of one unit in inches. Used for boxes and carts.", 16, lo=0.1, hi=200), C("w_in", "Width in", "number", False, "", 11, lo=0.1, hi=200), C("h_in", "Height in", "number", False, "", 9, lo=0.1, hi=200),
        C("lb", "Weight lb", "number", False, "Weight of one unit in pounds.", 27, also=("weight",), lo=0.01, hi=5000),
        C("value", "Value", "number", False, "What one unit costs you, in dollars.", 11, also=("cost", "unit cost"), lo=0, hi=1e6),
        C("shelf_days", "Shelf life days", "int", False, "Empty or 0 when it does not expire.", 240, lo=0, hi=5000),
        C("supplier", "Supplier", "text", False, "", "Clearbrook Beverages"), C("lead_days", "Lead time days", "number", False, "Days between ordering and delivery.", 3, lo=0.1, hi=365)]),
    "Orders": ("One row for each line of an order. Rows with the same order number belong together.", [
        C("number", "Order number", "text", True, "", "SO-1001", also=("order", "order no", "order id")), C("customer", "Customer", "text", True, "A name, or a code from the Customers sheet.", "Corner Pantry Lowell", also=("customer code", "customer name", "ship to customer")),
        C("sku", "Product code", "text", True, "", "A-100", also=("sku", "item", "product")), C("qty", "Quantity", "int", True, "In the unit the product is picked by.", 6, also=("qty", "units", "ordered"), lo=1, hi=1e6),
        C("created", "Ordered at", "datetime", False, "When the order came in. Later times show up as the clock gets there. Empty: known from the start.", "2027-01-11 05:30", also=("order date", "created", "date")),
        C("ship_by", "Ship by", "datetime", False, "The latest time it may leave. Empty: the next truck of the customer's route.", "2027-01-11 15:00", also=("due", "ship date", "due date")),
        C("priority", "Priority", "int", False, "1 standard, 2 preferred, 3 key account.", 1, lo=1, hi=3), C("ship_to", "Ship to", "text", False, "Name on the label.", ""),
        C("street", "Street", "text", False, "The address, when it is not the customer's usual one.", "", also=("address", "street address", "address 1", "address line 1")), C("city", "City", "text", False, "", ""), C("state", "State", "text", False, "", ""), C("zip", "ZIP code", "text", False, "", "", also=("zip", "zipcode", "postal code")),
        C("name", "Product name", "text", False, "Only read when the product is not on the Products sheet.", "")]),
    "Kits": ("Sets sold under one code and put together at the packing table. One row for each product in a kit. Leave it out if you have none.", [
        C("code", "Kit code", "text", True, "The code orders use.", "SET-1", also=("kit", "kit sku", "bundle", "bundle sku", "bundle code", "parent sku", "parent item", "parent")), C("name", "Kit name", "text", False, "", "Gift set", also=("name", "bundle name")),
        C("sku", "Product code", "text", True, "A product that is picked by the piece.", "B-201", also=("sku", "component", "component sku", "item", "product")), C("qty", "Quantity in one kit", "int", True, "", 2, also=("quantity", "qty"), lo=1, hi=1000)]),
    "Stock": ("What is in the building now, by location. Leave it out if the Products sheet has the quantities.", [
        C("sku", "Product code", "text", True, "", "A-100", also=("sku", "item", "product")), C("location", "Location", "text", True, "A code from the Locations sheet.", "A01-01-2", also=("bin", "slot")), C("qty", "Quantity", "int", True, "", 60, also=("qty", "units"), lo=0, hi=1e7),
        C("lot", "Lot", "text", False, "", "L2209", also=("batch",)), C("expiry", "Expires", "date", False, "", "2027-08-01", also=("expiry", "expiration", "best before")), C("received", "Received", "date", False, "", "2027-01-04"),
        C("status", "Status", "choice", False, "hold stock is not picked.", "available", ("available", "hold", "damaged"))]),
    "Locations": ("Every place where stock can be. Leave it out and a building of the right size is laid out for you.", [
        C("code", "Location", "text", True, "", "A01-01-1", also=("location code", "bin", "slot")), C("kind", "Use", "choice", True, "case: pick full cases here. piece: pick pieces here. reserve: full pallets.", "case", ("case", "piece", "reserve"), also=("type",)),
        C("aisle", "Aisle", "int", True, "Aisles are numbered from left to right.", 1, lo=1, hi=500), C("bay", "Bay", "int", True, "Counted from the front. Odd bays left, even bays right.", 1, lo=1, hi=2000), C("level", "Level", "int", False, "1 is the floor.", 1, lo=1, hi=20),
        C("zone", "Temperature", "choice", False, "", "ambient", ("ambient", "chilled")), C("hazmat", "Hazardous", "bool", False, "", "no"), C("height_in", "Height in", "number", False, "Inches from the floor to the shelf or beam.", 30, lo=0, hi=1200),
        C("clear_in", "Opening in", "number", False, "Inches between the shelf and the one above.", 60, lo=1, hi=1200), C("max_lb", "Max lb", "number", False, "", 2500, lo=1, hi=50000)]),
    "Customers": ("Who you ship to. Leave it out and the names on the orders are used.", [
        C("code", "Customer code", "text", True, "", "C-01", also=("code", "customer")), C("name", "Name", "text", True, "", "Corner Pantry Lowell", also=("customer name",)), C("channel", "Type", "choice", False, "online orders ship as parcels.", "store", ("store", "wholesale", "online")),
        C("priority", "Priority", "int", False, "1 standard, 2 preferred, 3 key account.", 1, lo=1, hi=3), C("route", "Truck route", "text", False, "A route from the Trucks sheet.", "North", also=("route",)), C("min_shelf_days", "Min days left", "int", False, "Refuses stock with fewer days before it expires.", 10, lo=0, hi=5000),
        C("street", "Street", "text", False, "Printed on shipping labels.", "12 Mill Street", also=("address", "street address", "address 1", "address line 1")), C("city", "City", "text", False, "", "Lowell"), C("state", "State", "text", False, "", "MA"),
        C("zip", "ZIP code", "text", False, "For labels, and to book trucks in the TMS.", "01852", also=("zip", "zipcode", "postal code"))]),
    "Storage clients": ("Companies whose goods you store, and what they pay. Leave it out if everything in the building is yours.", [
        C("code", "Client code", "text", True, "", "BB", also=("code", "client")), C("name", "Name", "text", True, "", "Bright Beauty Co", also=("client name",)), C("contact", "Contact", "text", False, "Who the invoice goes to.", ""), C("email", "Email", "text", False, "", ""),
        C("street", "Street", "text", False, "", "", also=("address", "street address")), C("city", "City", "text", False, "", ""), C("state", "State", "text", False, "", ""), C("zip", "ZIP code", "text", False, "", "", also=("zip",)),
        C("terms_days", "Days to pay", "int", False, "", 30, lo=0, hi=180), C("tax_pct", "Sales tax %", "number", False, "Empty: none.", "", lo=0, hi=30),
        *(C(r.key, r.label, "number", False, f"Dollars a {r.unit}{' for a month' if r.monthly and r.unit != 'month' else ''}. {r.help}".strip(), r.example or "", lo=0, hi=1e6) for r in rates.RATES)]),
    "Trucks": ("When trucks leave. Leave it out for a noon and a five o'clock truck, and a parcel pickup at five.", [
        C("route", "Route", "text", True, "", "North"), C("times", "Leaves at", "text", True, "One or more times, with commas.", "10:30, 15:00", also=("times", "departure", "departure times")), C("carrier", "Carrier", "text", False, "", "GehirnTruckOp"),
        C("kind", "Type", "choice", False, "", "truck", ("truck", "parcel")), C("days", "Days", "text", False, "Empty: every day. Else for example Mon, Tue, Fri.", "")]),
    "People": ("Who works in the warehouse. Leave it out for a standard crew.", [
        C("code", "Code", "text", False, "", "W01"), C("name", "Name", "text", True, "", "Maya Torres"), C("skills", "Can do", "text", True, "Usual work first, with commas: receiving, lift, case, piece, pack, count.", "case, piece", also=("skills", "work")),
        C("shift_start", "Starts", "time", True, "", "06:00", also=("start", "shift start")), C("shift_end", "Ends", "time", True, "", "14:30", also=("end", "shift end")), C("wage", "Cost an hour", "number", False, "", 27, also=("wage", "rate"), lo=0, hi=500)]),
    "Deliveries": ("Trucks from suppliers that are on their way.", [
        C("number", "Delivery number", "text", True, "Rows with the same number are one truck.", "PO-501", also=("po", "po number", "number")), C("supplier", "Supplier", "text", False, "", "Clearbrook Beverages"), C("sku", "Product code", "text", True, "", "A-100", also=("sku", "item", "product")),
        C("qty", "Quantity", "int", True, "", 240, also=("qty", "units"), lo=1, hi=1e7), C("appt", "Appointment", "datetime", True, "", "2027-01-11 09:30", also=("eta", "arrives", "date")), C("lot", "Lot", "text", False, "", ""), C("expiry", "Expires", "date", False, "", "")]),
    "Rules": ("How the warehouse is run. Leave out what should stay standard.", [
        C("key", "Setting", "text", True, "A name from the list on the Read me sheet.", "each_orders"), C("value", "Value", "text", True, "", 12)]),
}
EXTRA_RULES = {"company": "Name of the warehouse", "start": "First morning, for example 2027-01-11 06:00. Empty: the day of the first order."}


ORDER_WIDE = ("customer", "created", "ship_by", "ship_to", *A.FIELDS)  # the same for every line of an order


def spec() -> list[dict]:
    return [{"sheet": s, "help": h, "needed": s == "Orders", "columns": [{"key": c.key, "name": c.name, "needed": c.need and (s, c.key) not in GUESSED, "help": c.help, "example": "" if c.example is None else str(c.example), "choices": list(c.choices)} for c in cols]} for s, (h, cols) in SHEETS.items()]


# ----------------------------------------------------------------------------- reading
@dataclass
class Report:
    errors: list[dict] = field(default_factory=list)
    n: int = 0
    notes: list[str] = field(default_factory=list)
    summary: dict = field(default_factory=dict)
    tables: list[dict] = field(default_factory=list)  # how the file was understood
    labels: dict[str, str] = field(default_factory=dict)  # our sheet -> what the person calls it
    heads: dict[tuple[str, str], str] = field(default_factory=dict)
    shop: bool = False  # the orders come from an online shop

    def err(self, sheet: str, row: int | None, column: str | None, message: str) -> None:
        self.n += 1
        if len(self.errors) < 200:
            self.errors.append({"sheet": sheet, "row": row, "column": column, "message": message})

    def out(self) -> dict:
        told = [{**e, "sheet": self.labels.get(e["sheet"], e["sheet"]), "column": self.heads.get((e["sheet"], e["column"]), e["column"])} for e in self.errors]
        return {"ok": self.n == 0, "error_count": self.n, "errors": told, "notes": self.notes, "summary": self.summary, "tables": self.tables}


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def _dt(v) -> datetime:
    if isinstance(v, datetime):
        return v.replace(tzinfo=None, microsecond=0)
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day)
    s = re.sub(r"(?<=\d)T(?=\d)", " ", str(v).strip())
    s = re.sub(r"(\d:\d\d)(?:\.\d+)?\s*(?:Z|UTC|GMT|[+-]\d\d:?\d\d)$", r"\1", s)  # the time on the warehouse's own clock is what counts
    for f in ("%m/%d/%Y %H:%M:%S", "%m/%d/%Y %I:%M:%S %p", "%Y/%m/%d", "%d-%b-%Y", "%d %b %Y", "%b %d, %Y", "%B %d, %Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%m/%d/%Y %H:%M", "%m/%d/%Y %I:%M %p", "%m/%d/%Y", "%m/%d/%y %H:%M", "%m/%d/%y"):
        try:
            return datetime.strptime(s, f)
        except ValueError:
            pass
    raise ValueError("Use a date like 2027-01-11, or 2027-01-11 09:30 with a time.")


def _minutes(v) -> int:
    if isinstance(v, datetime):
        v = v.time()
    if isinstance(v, time):
        return v.hour * 60 + v.minute
    if isinstance(v, (int, float)) and 0 <= v <= 1:
        return round(v * 1440)
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?(?::\d{2})?\s*([ap])?\.?m?\.?", str(v).strip().lower())
    if not m or int(m[1]) > 24 or int(m[2] or 0) > 59:
        raise ValueError("Use a time like 06:00 or 14:30.")
    h = int(m[1]) % 12 + (12 if m[3] == "p" else 0) if m[3] else int(m[1])
    return h * 60 + int(m[2] or 0)


def _value(c: Col, v):
    if c.kind == "text":
        s = str(int(v)) if isinstance(v, float) and v == int(v) else v.strftime("%H:%M") if isinstance(v, time) else str(v).strip()
        if len(s) > 200:
            raise ValueError("This text is too long.")
        return s
    if c.kind in ("int", "number"):
        try:
            x = float(str(v).replace(",", "").replace("$", "").strip())
        except ValueError:
            raise ValueError(f"'{str(v)[:30]}' is not a number.") from None
        if c.kind == "int" and x != int(x):
            raise ValueError("Use a whole number.")
        if not math.isfinite(x) or (c.lo is not None and x < c.lo) or (c.hi is not None and x > c.hi):
            raise ValueError(f"Must be {c.lo:g} or more." if x < (c.lo or 0) else f"{x:g} is too large.")
        return int(x) if c.kind == "int" else x
    if c.kind == "choice":
        s = str(v).strip().lower()
        s = {"each": "piece", "eaches": "piece", "pieces": "piece", "cases": "case", "ea": "piece", "cs": "case", "dry": "ambient", "refrigerated": "chilled", "cold": "chilled", "pallet": "reserve"}.get(s, s)
        if s not in c.choices:
            raise ValueError(f"Use one of: {', '.join(c.choices)}.")
        return s
    if c.kind == "bool":
        s = str(v).strip().lower()
        if s in ("yes", "y", "true", "1", "x"):
            return True
        if s in ("no", "n", "false", "0", ""):
            return False
        raise ValueError("Use yes or no.")
    if c.kind == "date":
        return _dt(v).date()
    if c.kind == "datetime":
        return _dt(v)
    return _minutes(v)


def _rows(t: intake.Table, rep: Report) -> list[dict]:
    """The rows of one table, by our column names."""
    name, at = t.sheet, t.at
    cols = SHEETS[name][1]
    rep.labels[name] = t.label
    rep.heads.update({(name, c.name): str(t.head[at[c.key]]) for c in cols if c.key in at and at[c.key] < len(t.head)})
    if not at:
        rep.err(name, 1, None, f"No column headings were found. The first row should have: {', '.join(c.name for c in cols if c.need)}.")
        return []
    miss = [c.name for c in cols if c.need and c.key not in at and (name, c.key) not in GUESSED]
    if miss:
        rep.err(name, t.row, None, f"The column {' and '.join(miss)} is missing. If your file has it under another name, choose it below.")
        return []
    it = t.ws.iter_rows(values_only=True)
    first = t.row
    for _ in range(first):
        next(it, None)
    last: dict[str, dict] = {}
    out = []
    for n, r in enumerate(it, first + 1):
        if all(v is None or str(v).strip() == "" for v in r):
            continue
        if len(out) >= LIMITS[name]:
            rep.err(name, n, None, f"This sheet can have at most {LIMITS[name]:,} rows.")
            break
        d: dict = {"_row": n}
        for c in cols:
            v = r[at[c.key]] if c.key in at and at[c.key] < len(r) else None
            if v is None or str(v).strip() == "":
                if name == "Orders" and (up := last.get(str(d.get("number", ""))) or {}).get(c.key) is not None and c.key in ORDER_WIDE:
                    d[c.key] = up[c.key]  # exports often name the customer on the first line of an order only
                elif c.need and (name, c.key) not in GUESSED:
                    rep.err(name, n, c.name, "This cell is empty.")
                continue
            try:
                d[c.key] = _value(c, v)
            except ValueError as e:
                rep.err(name, n, c.name, str(e))
        if name == "Orders" and "number" in d:
            last.setdefault(str(d["number"]), d)
        out.append(d)
    return out


def from_shop(ts: list[intake.Table]) -> bool:
    """Orders exported by an online shop: its customers get parcels."""
    return any(intake.key(h).startswith("lineitem") for t in ts if t.sheet == "Orders" for h in t.head)


def read_orders(data: bytes, filename: str = "") -> tuple[list[dict], Report]:
    """The rows of an order file: CSV, or the sheet of an Excel file that looks like orders."""
    rep = Report()
    try:
        ts = intake.tables(data, None, filename)
        intake.understand(ts, SHEETS, {})
        t = next((t for t in ts if t.sheet == "Orders"), None)
        if t is None:
            t = ts[0]
            intake._take(t, "Orders", SHEETS, None)
        rows = _rows(t, rep)
        rep.shop = from_shop([t])
    except Exception:
        rep.err("file", None, None, "This file cannot be read. Save it as .csv or .xlsx and try again.")
        return [], rep
    if not rows and not rep.n:
        rep.err("Orders", None, None, "There are no orders in this file.")
    return rows, rep


def read_records(data: bytes, filename: str = "", want: str = "") -> tuple[dict[str, list[dict]], Report]:
    """Products or customers from a file, to add to a warehouse that is running."""
    rep = Report()
    try:
        ts = intake.tables(data, None, filename)
        intake.understand(ts, {want: SHEETS[want]}, {})
        if not any(t.sheet for t in ts):
            intake._take(ts[0], want, SHEETS, None)
        got = {t.sheet: _rows(t, rep) for t in ts if t.sheet}
    except Exception:
        rep.err("file", None, None, "This file cannot be read. Save it as .csv or .xlsx and try again.")
        return {}, rep
    if not rep.n and not got.get(want):
        rep.err(want, None, None, "There are no rows in this file.")
    return got, rep


def read_workbook(data: bytes, filename: str = "", parts: list[dict] | None = None, match: dict | None = None, company: str = "") -> tuple[dict | None, dict]:
    """(dataset, report). The dataset is None when there are problems. ``parts``: the files when several came together; ``match``: columns the person chose."""
    rep = Report()
    try:
        ts = intake.tables(data, parts, filename)
    except ValueError as e:
        rep.err("file", None, None, str(e))
        return None, rep.out()
    other = intake.understand(ts, SHEETS, match or {})
    rep.tables = [t.out() for t in ts if t.sheet or t.head]
    got = {t.sheet: _rows(t, rep) for t in ts if t.sheet}
    if other:
        rep.notes.append(f"Not used, because it does not look like any of the tables: {', '.join(other)}.")
    if "Orders" not in got:
        rep.err("file", None, None, "No list of orders was found. It needs an order number, a customer, a product code and a quantity on every row.")
    if rep.n:
        return None, rep.out()
    _fill_in(got, rep)
    ds = build(got, rep, company or filename, from_shop(ts))
    return (ds if rep.n == 0 else None), rep.out()


def _fill_in(got: dict[str, list[dict]], rep: Report) -> None:
    """What small companies seldom have in a file: products that are only on orders, how a product is picked, and how many fit on a pallet."""
    note = rep.notes.append
    listed = "Products" in got
    prods = got.setdefault("Products", [])
    known = {str(p["code"]).lower() for p in prods if "code" in p} | {str(k["code"]).lower() for k in got.get("Kits", []) if "code" in k}
    new: dict[str, dict] = {}
    for r in got["Orders"]:
        k = str(r["sku"]).lower()
        if k not in known and k not in new:
            new[k] = {"_row": r["_row"], "code": r["sku"], "name": r.get("name") or str(r["sku"])}
    if len(new) > LIMITS["Products"]:
        rep.err("Orders", None, None, f"There are more than {LIMITS['Products']:,} different products on the orders.")
        return
    prods += new.values()
    if new and listed:
        names = ", ".join(str(p["code"]) for p in list(new.values())[:5])
        note(f"{len(new)} product{'s' if len(new) != 1 else ''} on the orders {'are' if len(new) != 1 else 'is'} not on your product list and {'were' if len(new) != 1 else 'was'} added with standard sizes: {names}{' and more' if len(new) > 5 else ''}. Check them for typing errors.")
    elif new:
        note(f"No product list was given: the products on the orders are used ({len(new)}), with standard sizes and some stock of each.")
    _complete(prods, note)


def _complete(prods: list[dict], note) -> None:
    """How a product is picked and how many fit on a pallet, when the list does not say."""
    kinds = pallets = 0
    for p in prods:
        if "name" not in p:
            p["name"] = str(p.get("code", ""))
        if "kind" not in p:
            p["kind"] = "piece" if p.get("per_case", 1) > 1 or p.get("lb", 0) < 8 else "case"
            kinds += 1
        if "per_pallet" not in p:
            pack = p.get("per_case", 1) if p["kind"] == "piece" else 1
            size = [p.get(k) for k in ("l_in", "w_in", "h_in")]
            fit = 48 * 40 * 48 * 0.8 / (size[0] * size[1] * size[2]) if all(size) else (60 if p["kind"] == "case" else 1000)
            if p.get("lb"):
                fit = min(fit, 2000 / p["lb"])
            p["per_pallet"] = max(1, int(fit) // pack) * pack
            pallets += 1
    if kinds:
        n = sum(p["kind"] == "piece" for p in prods)
        note(f"Your file does not say how {'the products' if kinds == len(prods) else f'{kinds} products'} are picked. Light ones and ones with a case size are taken as picked by the piece, the others by the case: {n} by the piece, {len(prods) - n} by the case. Add a column 'Picked by' to change it.")
    if pallets:
        note(f"Units on a pallet were estimated for {'all' if pallets == len(prods) else pallets} products from their size and weight, or a usual number where those are missing. Add a column 'Units on a pallet' for better putaway and refills.")


def own_address(o: dict) -> dict:
    """The address on an order, as fields of a customer that is made from it."""
    a = A.clean(o)
    return {"street": a.get("street", ""), "city": a.get("city", ""), "state": a.get("state", "")[:4], "zip": a.get("zip", "").split("-")[0][:10]}


def _codes(rows: list[dict], key: str, sheet: str, label: str, rep: Report) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in rows:
        k = str(r[key]).lower()
        if k in out:
            rep.err(sheet, r["_row"], label, f"{r[key]} is already on row {out[k]['_row']}.")
        else:
            out[k] = r
    return out


def product(p: dict, u: float, ln: float, rep: Report) -> dict:
    """A product as it is stored, from one row of the Products sheet. ``u`` units and ``ln`` order lines a day; what is missing gets a usual value."""
    case = p["kind"] == "case"
    kind = "case" if case else "each"
    per_case = 1 if case else p.get("per_case", 1)
    ln = ln or (min(u, max(0.2, u / (4 if case else 2))) if u else 0.0)
    cap = p.get("face_max") or (max(1, int(1.5 * p["per_pallet"])) if case else max(per_case, min(p["per_pallet"], max(per_case * 4, int(u * 1.5) // per_case * per_case))))
    mn = p.get("face_min", max(per_case, int(cap * 0.3)))
    if mn >= cap:
        rep.err("Products", p.get("_row"), "Refill at", "The refill level must be below what the pick location holds.")
    return {"code": p["code"], "name": p["name"], "family": p.get("family", ""), "kind": kind, "zone": p.get("zone", "ambient"), "hazmat": p.get("hazmat", False), "per_case": per_case, "per_pallet": p["per_pallet"],
            "l_in": p.get("l_in", 15.0 if case else 7.0), "w_in": p.get("w_in", 11.0 if case else 4.0), "h_in": p.get("h_in", 9.0 if case else 2.5), "lb": p.get("lb", 18.0 if case else 0.8), "pallet_in": 52.0,
            "value": p.get("value", 15.0 if case else 8.0), "shelf_days": p.get("shelf_days", 0), "supplier": p.get("supplier", ""), "lead_days": p.get("lead_days", 3.0), "face_min": mn, "face_max": cap,
            "units_day": round(u, 2), "lines_day": round(ln, 2), "history": [round(u)] * 14 if u >= 1 else []}


def build(got: dict[str, list[dict]], rep: Report, filename: str = "", shop: bool = False) -> dict | None:
    """``shop``: the orders come from an online shop, so customers seen only there get parcels."""
    note = rep.notes.append
    # -- rules
    settings, company, start = {"sample_feed": False}, "", None
    for r in got.get("Rules", []):
        k = _norm(r["key"]).replace(" ", "_")
        try:
            if k == "company":
                company = str(r["value"])[:120]
            elif k == "start":
                start = _dt(r["value"])
            else:
                settings[k] = rules.check(k, r["value"])
        except ValueError as e:
            rep.err("Rules", r["_row"], "Value" if k in rules.BY_KEY else "Setting", str(e))
    prods = _codes(got["Products"], "code", "Products", "Product code", rep)
    if not prods:
        rep.err("Products", None, None, "Add at least one product.")
    # -- whose goods
    clients: list[dict] = []
    of: dict[str, str] = {}
    for r in _codes(got.get("Storage clients", []), "code", "Storage clients", "Client code", rep).values():
        clients.append({"code": str(r["code"])[:20], "name": r["name"][:120], "contact": r.get("contact", "")[:120], "email": r.get("email", ""), "street": r.get("street", "")[:160], "city": r.get("city", "")[:80], "state": str(r.get("state", ""))[:4], "zip": A.zip_code(r.get("zip", "")).split("-")[0][:10],
                        "terms_days": r.get("terms_days", 30), "tax_pct": r.get("tax_pct", 0.0), "rates": rates.clean({x.key: r[x.key] for x in rates.RATES if x.key in r}), "active": True})
        of[str(r["code"]).lower()] = of[str(r["name"]).lower()] = clients[-1]["code"]
    unpriced = 0
    for p in prods.values():
        w = str(p.get("client") or "").strip()
        if w and w.lower() not in of:
            unpriced += 1
            code = next(c for c in (f"CL{n:02d}" for n in range(unpriced, 100000)) if c.lower() not in of and c not in {x["code"] for x in clients})
            clients.append({"code": code, "name": w[:120], "contact": "", "email": "", "street": "", "city": "", "state": "", "zip": "", "terms_days": 30, "tax_pct": 0.0, "rates": {}, "active": True})
            of[w.lower()] = code
        p["client"] = of.get(w.lower()) if w else None
    if unpriced and not rep.n:
        note(f"{unpriced} client{'s have' if unpriced != 1 else ' has'} no prices yet. Enter them on the Client billing screen before the first invoice.")
    # -- kits
    sets: dict[str, dict] = {}
    for r in got.get("Kits", []):
        k, p = str(r["code"]).lower(), prods.get(str(r["sku"]).lower())
        if k in prods:
            rep.err("Kits", r["_row"], "Kit code", f"{r['code']} is also on the Products sheet. A kit is not a product with stock of its own.")
        elif p is None:
            rep.err("Kits", r["_row"], "Product code", f"{r['sku']} is not on the Products sheet.")
        elif p["kind"] == "case":
            rep.err("Kits", r["_row"], "Product code", f"{r['sku']} is picked by the case. A kit is put together from products picked by the piece.")
        else:
            s = sets.setdefault(k, {"code": str(r["code"])[:40], "name": str(r.get("name") or r["code"])[:120], "parts": {}})
            s["parts"][p["code"]] = s["parts"].get(p["code"], 0) + r["qty"]
    # -- orders
    orders: dict[str, dict] = {}
    for r in got["Orders"]:
        if str(r["sku"]).lower() not in prods and str(r["sku"]).lower() not in sets:
            rep.err("Orders", r["_row"], "Product code", f"{r['sku']} is not on the Products sheet.")
            continue
        k = str(r["number"]).lower()
        o = orders.setdefault(k, {"number": r["number"], "customer": r["customer"], "created": None, "ship_by": None, "priority": None, "ship_to": "", "lines": {}, "kits": {}, "_row": r["_row"]})
        if str(o["customer"]).lower() != str(r["customer"]).lower():
            rep.err("Orders", r["_row"], "Customer", f"Order {r['number']} has another customer on row {o['_row']}.")
        for f in ("created", "ship_by", "priority", "ship_to", *A.FIELDS):
            o[f] = o.get(f) or r.get(f)
        if kit := sets.get(str(r["sku"]).lower()):
            for c, q in kit["parts"].items():
                o["lines"][c] = o["lines"].get(c, 0) + q * r["qty"]
            o["kits"][kit["code"]] = o["kits"].get(kit["code"], 0) + r["qty"]
            continue
        code = prods[str(r["sku"]).lower()]["code"]
        o["lines"][code] = o["lines"].get(code, 0) + r["qty"]
    if start is None:
        times = [o["created"] or o["ship_by"] for o in orders.values() if o["created"] or o["ship_by"]]
        d = min(times).date() if times else date.today()
        start = datetime(d.year, d.month, d.day, 6)
    for o in orders.values():
        if o["ship_by"] and o["ship_by"].time() == time(0):  # only a day was given
            o["ship_by"] = o["ship_by"].replace(hour=17)
        o["created"] = max(o["created"] or start, start - timedelta(hours=6))
        if o["ship_by"] and o["ship_by"] <= max(start, o["created"]):
            rep.err("Orders", o["_row"], "Ship by", f"Order {o['number']} should ship before {'it was made' if o['ship_by'] <= o['created'] else 'the first morning'}. Check the dates.")
    # -- trucks
    routes = []
    for r in got.get("Trucks", []):
        try:
            tm = [f"{m // 60 % 24:02d}:{m % 60:02d}" for m in (_minutes(t) for t in re.split(r"[,;]+", str(r["times"])) if t.strip())]
        except ValueError as e:
            rep.err("Trucks", r["_row"], "Leaves at", str(e))
            continue
        days = None
        if r.get("days"):
            wd = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
            days = sorted({wd.index(x[:3]) for x in re.split(r"[,;\s]+", str(r["days"]).lower()) if x[:3] in wd}) or None
        old = next((x for x in routes if x["route"].lower() == r["route"].lower()), None)
        if old:
            old["times"] = sorted({*old["times"], *tm})
        else:
            routes.append({"route": r["route"], "carrier": r.get("carrier", ""), "kind": r.get("kind", "truck"), "times": sorted(set(tm)), **({"days": days} if days else {})})
    if not routes:
        routes = [{"route": "Local", "carrier": "", "kind": "truck", "times": ["12:00", "17:00"]}, {"route": "Parcel", "carrier": "Parcel carrier", "kind": "parcel", "times": ["17:00"]}]
        if not rep.n:
            note("No trucks were given: orders leave at 12:00 and 17:00, parcels at 17:00.")
    rname = {r["route"].lower(): r["route"] for r in routes}
    truck, parcel = next((r["route"] for r in routes if r["kind"] == "truck"), routes[0]["route"]), next((r["route"] for r in routes if r["kind"] == "parcel"), routes[0]["route"])
    # -- customers
    custs, by_name = _codes(got.get("Customers", []), "code", "Customers", "Customer code", rep), {}
    clist = []
    for r in custs.values():
        ch = r.get("channel", "store")
        want = str(r.get("route") or "").lower()
        if want and want not in rname:
            rep.err("Customers", r["_row"], "Truck route", f"{r['route']} is not on the Trucks sheet.")
        c = {"code": r["code"], "name": r["name"], "channel": ch, "priority": r.get("priority", 1), "route": rname.get(want) or (parcel if ch == "online" else truck), "min_shelf_days": r.get("min_shelf_days", 0), "street": r.get("street", ""), "city": r.get("city", ""), "state": str(r.get("state", ""))[:4], "zip": A.zip_code(r.get("zip", "")).split("-")[0][:10]}
        clist.append(c)
        by_name[str(r["code"]).lower()] = by_name[str(r["name"]).lower()] = c["code"]
    made = 0
    for o in orders.values():
        k = str(o["customer"]).lower()
        if k not in by_name:
            made += 1
            code = f"C{made:04d}"
            clist.append({"code": code, "name": str(o["customer"])[:120], "channel": "online" if shop else "store", "priority": 1, "route": parcel if shop else truck, "min_shelf_days": 0, **own_address(o)})
            by_name[k] = code
        o["customer"] = by_name[k]
    if made and "Customers" in got:
        note(f"{made} customers on the orders were not on the Customers sheet and were added as standard customers.")
    if len({c["code"].lower() for c in clist}) != len(clist):
        rep.err("Customers", None, "Customer code", "Codes like C0001 clash with ones the system makes for customers that are only on orders. Add those customers to the sheet.")
    # -- people
    workers = []
    for i, r in enumerate(got.get("People", []), 1):
        ks = [SKILL_WORDS.get(x.strip().lower()) for x in re.split(r"[,;/]+", str(r["skills"])) if x.strip()]
        if not ks or None in ks:
            rep.err("People", r["_row"], "Can do", "Use words from this list, with commas: receiving, lift, case, piece, pack, count.")
            continue
        if r["shift_end"] - r["shift_start"] < 60:
            rep.err("People", r["_row"], "Ends", "The shift must be at least an hour long and end on the same day.")
        workers.append({"code": str(r.get("code") or f"W{i:02d}"), "name": r["name"], "skills": list(dict.fromkeys(ks)), "shift_start": r["shift_start"], "shift_end": min(1439, r["shift_end"]), "wage": r.get("wage", settings.get("wage", 27.0)), "true_pace": 1.0})
    if not workers:
        lines = sum(len(o["lines"]) for o in orders.values()) / max(1, len({o["created"].date() for o in orders.values()}))
        k = max(1, round(lines / 350))
        base = [(["lift", "dock", "count"], 360, 870), (["dock", "lift", "case"], 360, 870), (["case", "dock", "each"], 360, 870), (["case", "each", "pack"], 480, 990), (["each", "pack", "case"], 420, 930), (["pack", "each", "count"], 540, 1050)]
        workers = [{"code": f"W{i + 1:02d}", "name": f"{seed.FIRST[i % 20]} {seed.LAST[(i * 7) % 20]}", "skills": s, "shift_start": a, "shift_end": b, "wage": settings.get("wage", 27.0), "true_pace": 1.0} for i, (s, a, b) in enumerate(base * min(k, 6))]
        if not rep.n:
            note(f"No people were given: a crew of {len(workers)} was made up. Replace them on the People sheet or on the Labor screen.")
    if len({w["code"].lower() for w in workers}) != len(workers):
        rep.err("People", None, "Code", "Two people have the same code.")
    works = {s for w in workers for s in w["skills"]}
    if "lift" not in works and "People" in got:
        rep.err("People", None, "Can do", "Nobody can drive a lift truck, so nothing can be stored or refilled. Give somebody 'lift'.")
    if "dock" not in works and "People" in got:
        rep.err("People", None, "Can do", "Nobody does receiving. Give somebody 'receiving'.")
    for kind, s, word in (("case", "case", "case"), ("piece", "each", "piece"), ("piece", "pack", "pack")):
        if "People" in got and s not in works and any(p["kind"] == kind for p in prods.values()):
            rep.err("People", None, "Can do", f"There are products picked by {kind}, but nobody has '{word}'.")
    if rep.n:
        return None
    # -- demand
    days = max(1, len({o["created"].date() for o in orders.values()}))
    units: Counter = Counter()
    lines_: Counter = Counter()
    for o in orders.values():
        for c, q in o["lines"].items():
            units[c] += q
            lines_[c] += 1
    skus = []
    for p in prods.values():
        u = p.get("units_day", units[p["code"]] / days)
        k = product(p, u, lines_[p["code"]] / days, rep)
        skus.append({**k, "client": p["client"], "_loc": p.get("loc"), "_hand": p.get("on_hand"), "_row": p["_row"]})
    # -- building
    stock_in = got.get("Stock", [])
    pallets = sum(math.ceil((s["_hand"] or 0) / s["per_pallet"]) for s in skus) if not stock_in else sum(math.ceil(r["qty"] / prods[str(r["sku"]).lower()]["per_pallet"]) for r in stock_in if str(r["sku"]).lower() in prods)
    if "Locations" in got and got["Locations"]:
        b = _own_site(got["Locations"], rep)
    else:
        if stock_in and any(not re.fullmatch(r"[ACS]\d\d-\d\d-\d", str(r["location"])) for r in stock_in):
            rep.err("Stock", None, "Location", "The Stock sheet uses locations, but there is no Locations sheet that says where they are. Add it, or put the quantities on the Products sheet.")
            return None
        n = Counter((s["kind"], s["zone"], s["hazmat"]) for s in skus)
        chilled = math.ceil(1.25 * sum(v for (k, z, h), v in n.items() if k == "case" and z == "chilled") / 28)
        haz = math.ceil(1.25 * sum(v for (k, z, h), v in n.items() if k == "case" and h) / 2)
        amb = sum(v for (k, z, h), v in n.items() if k == "case" and z == "ambient")
        shelves = math.ceil(1.25 * sum(v for (k, z, h), v in n.items() if k == "each") / 84)
        want = max(pallets or 0, round(sum(s["units_day"] * 6 / s["per_pallet"] for s in skus) + len(skus)))
        aisles = max(2, math.ceil(max(1.25 * amb, 1) / 28) + (1 if haz else 0), math.ceil(want * 1.45 / 84) - chilled)
        b = seed.site(aisles, chilled, shelves, 14, (max(2, min(12, aisles // 2 + 1)), max(2, min(14, len(routes) + 1))), min(14, max(0, haz)))
        if any(s["kind"] == "each" and (s["hazmat"] or s["zone"] == "chilled") for s in skus):
            for s in skus:
                if s["kind"] == "each":
                    s["hazmat"], s["zone"] = False, "ambient"
            note("Piece products share one shelving area in the standard building. Add a Locations sheet to keep chilled or hazardous pieces apart.")
        note(f"No locations were given: a building with {aisles + chilled} pallet aisles{f' ({chilled} of them chilled)' if chilled else ''} and {shelves} shelving aisle{'s' if shelves != 1 else ''} was laid out.")
    loc = {l["code"].lower(): l for l in b["locations"]}
    # -- pick locations
    taken: set[str] = set()
    for s in skus:
        if s["_loc"]:
            l = loc.get(str(s["_loc"]).lower())
            if l is None or l["kind"] != s["kind"]:
                rep.err("Products", s["_row"], "Pick location", f"{s['_loc']} is not a {'case' if s['kind'] == 'case' else 'piece'} pick location.")
            elif l["code"] in taken:
                rep.err("Products", s["_row"], "Pick location", f"{l['code']} already belongs to another product.")
            else:
                s["face"] = l["code"]
                taken.add(l["code"])
    left = 0
    pl = b["layout"]["places"]
    for s in sorted((s for s in skus if "face" not in s), key=lambda s: -s["lines_day"]):
        home = pl["case_start" if s["kind"] == "case" else "each_start"]
        opts = [l for l in b["locations"] if l["kind"] == s["kind"] and l["zone"] == s["zone"] and l["hazmat"] == s["hazmat"] and l["code"] not in taken]
        if not opts:
            left += 1
            continue
        l = min(opts, key=lambda l: abs(l["x"] - home[0]) + l["y"] + (0 if 28 <= l["height_in"] <= 62 else 14))
        s["face"] = l["code"]
        taken.add(l["code"])
    if left:
        note(f"{left} products have no pick location because there is no free one of the right kind. They are picked from reserve. Give them a location on the Storage screen.")
    # -- stock
    stock, used = [], set()
    by_code = {s["code"].lower(): s for s in skus}
    if stock_in:
        for r in stock_in:
            s, l = by_code.get(str(r["sku"]).lower()), loc.get(str(r["location"]).lower())
            if s is None:
                rep.err("Stock", r["_row"], "Product code", f"{r['sku']} is not on the Products sheet.")
            elif l is None:
                rep.err("Stock", r["_row"], "Location", f"{r['location']} is not a known location.")
            elif r["qty"]:
                stock.append({"sku": s["code"], "location": l["code"], "qty": r["qty"], "lot": r.get("lot", ""), "expiry": r["expiry"].isoformat() if r.get("expiry") else None, "received": datetime.combine(r["received"], time(8)).isoformat() if r.get("received") else (start - timedelta(days=7)).isoformat(), "status": r.get("status", "available")})
                used.add(l["code"])
    else:
        free: dict[tuple, list] = defaultdict(list)
        for l in sorted((l for l in b["locations"] if l["kind"] == "reserve"), key=lambda l: (-l["y"], l["code"])):
            free[l["zone"], l["hazmat"]].append(l)
        guess, no_room = 0, 0
        for s in skus:
            q = s["_hand"]
            if q is None:
                q = math.ceil(max(s["units_day"] * 7, units[s["code"]] * 1.1))
                guess += 1
            exp = (start.date() + timedelta(days=max(3, int(s["shelf_days"] * 0.8)))).isoformat() if s["shelf_days"] else None
            base = {"sku": s["code"], "lot": "", "expiry": exp, "received": (start - timedelta(days=5)).isoformat()}
            if s.get("face") and q > 0:
                n = min(q, s["face_max"])
                stock.append({**base, "location": s["face"], "qty": n})
                q -= n
            while q > 0:
                pool = free[s["zone"], s["hazmat"]]
                if not pool:
                    no_room += 1
                    break
                n = min(q, s["per_pallet"])
                stock.append({**base, "location": pool.pop()["code"], "qty": n})
                q -= n
        if guess:
            note(f"{guess} product{'s have' if guess != 1 else ' has'} no quantity on hand and start{'s' if guess == 1 else ''} with a week of sales.")
        if no_room:
            rep.err("Locations" if "Locations" in got else "Products", None, None, f"There are not enough reserve locations for the stock of {no_room} products.")
    # -- deliveries
    inbound: dict[str, dict] = {}
    for r in got.get("Deliveries", []):
        s = by_code.get(str(r["sku"]).lower())
        if s is None:
            rep.err("Deliveries", r["_row"], "Product code", f"{r['sku']} is not on the Products sheet.")
            continue
        if r["appt"] < start:
            rep.err("Deliveries", r["_row"], "Appointment", f"This is before the first morning, {start:%Y-%m-%d %H:%M}.")
            continue
        t = inbound.setdefault(str(r["number"]).lower(), {"number": r["number"], "supplier": r.get("supplier") or s["supplier"] or "Supplier", "appt": r["appt"].isoformat(), "lines": []})
        full, rest = divmod(r["qty"], s["per_pallet"])
        for q, n in ((full * s["per_pallet"], full), (rest, 1)):
            if q:
                t["lines"].append({"sku": s["code"], "qty": q, "pallets": n, "lot": r.get("lot", ""), "expiry": r["expiry"].isoformat() if r.get("expiry") else None})
    if rep.n:
        return None
    klist = {k["code"]: {"code": k["code"], "name": k["name"], "parts": [list(p) for p in k["parts"].items()]} for k in sets.values()}
    os = [{"number": o["number"], "customer": o["customer"], "created": o["created"].isoformat(), "ship_by": o["ship_by"].isoformat() if o["ship_by"] else None, "priority": o["priority"], "ship_to": o["ship_to"] or "", "address": A.clean(o), "lines": [[c, q] for c, q in o["lines"].items()], "kits": [{**klist[c], "qty": q} for c, q in o["kits"].items()]} for o in orders.values()]
    tot = sum(s["lines_day"] for s in skus) or 1.0
    for s in skus:
        s["pop"] = round(s["lines_day"] / tot, 7)
    company = company or re.sub(r"\.xlsx?$", "", filename, flags=re.I).replace("_", " ").strip()[:120] or "My warehouse"
    rep.summary = {"company": company, "products": len(skus), "locations": len(b["locations"]) - 1, "stock": len(stock), "customers": len(clist), **({"clients": len(clients)} if clients else {}), "people": len(workers), "orders": len(os), "lines": sum(len(o["lines"]) for o in os), "deliveries": len(inbound), "trucks": len(routes), "start": start.isoformat()}
    return {"company": company, "start": start.isoformat(), "seed": 7, "source": "upload", **b, "kits": list(klist.values()), "skus": [{k: v for k, v in s.items() if k[0] != "_"} for s in skus], "stock": stock, "customers": clist, "clients": clients, "routes": routes, "workers": workers,
            "orders": os, "inbound": list(inbound.values()), "settings": settings}


def _own_site(rows: list[dict], rep: Report) -> dict:
    _codes(rows, "code", "Locations", "Location", rep)
    kinds: dict[int, Counter] = defaultdict(Counter)
    for r in rows:
        kinds[r["aisle"]][r["kind"]] += 1
    xs, x = {}, 14.0
    for a in sorted(kinds):
        xs[a] = round(x, 1)
        x += 11.0 if kinds[a].most_common(1)[0][0] == "piece" else 22.0
    deep = max(((r["bay"] - 1) // 2 + 1) for r in rows)
    back = seed.FRONT + deep * seed.BAY_FT
    locs = []
    for r in rows:
        lv = r.get("level", 1)
        k = {"piece": "each"}.get(r["kind"], r["kind"])
        locs.append({"code": r["code"], "aisle": r["aisle"], "bay": r["bay"], "level": lv, "kind": k, "zone": r.get("zone", "ambient"), "hazmat": r.get("hazmat", False), "x": xs[r["aisle"]], "y": round(seed.FRONT + ((r["bay"] - 1) // 2 + 0.5) * seed.BAY_FT, 1),
                     "height_in": r.get("height_in", (lv - 1) * 64.0 or 30.0 if k != "each" else 20.0 + 22.0 * (lv - 1)), "clear_in": r.get("clear_in", 60.0 if k != "each" else 18.0), "max_lb": r.get("max_lb", 2500.0 if k != "each" else 60.0)})
    width = max(xs.values())
    case_x = [xs[a] for a in kinds if kinds[a]["case"]] or list(xs.values())
    each_x = [xs[a] for a in kinds if kinds[a]["piece"]] or case_x
    nin = nout = max(2, min(10, len(xs) // 2 + 1))
    ds = [{"name": f"D{i + 1}", "kind": "in" if i < nin else "out", "x": round((i + 0.5) * width / (nin + nout), 1), "y": 0.0, "chilled": False} for i in range(nin + nout)]
    if any(l["zone"] == "chilled" for l in locs):
        ds[nin - 1]["chilled"] = True
    ox, ix, cx, ex = sum(d["x"] for d in ds[nin:]) / nout, sum(d["x"] for d in ds[:nin]) / nin, sum(case_x) / len(case_x), sum(each_x) / len(each_x)
    locs.append({"code": "DOCK", "kind": "dock", "aisle": 0, "bay": 0, "level": 1, "x": round(ix, 1), "y": 14.0, "zone": "ambient", "hazmat": False, "height_in": 0.0, "clear_in": 999.0, "max_lb": 99999.0})
    places = {"case_start": [round((cx + ox) / 2, 1), 34.0, 0], "each_start": [round(ex, 1), 34.0, 0], "pack": [round(ex, 1), 26.0, 0], "wrap": [round(ox - 14, 1), 26.0, 0], "stage": [round(ox, 1), 16.0, 0]}
    return {"locations": locs, "doors": ds, "layout": {"front": seed.FRONT, "back": back, "xs": {str(k): v for k, v in xs.items()}, "places": places, "bays": deep, "width": round(width + 14, 1)}}


# ----------------------------------------------------------------------------- writing
HEAD = PatternFill("solid", fgColor="1F4E8C")
OPT = PatternFill("solid", fgColor="5B6B7F")


def _sheet(wb: Workbook, name: str, rows: list[dict]) -> None:
    ws = wb.create_sheet(name)
    cols = SHEETS[name][1]
    for i, c in enumerate(cols, 1):
        h = ws.cell(1, i, c.name)
        h.font, h.fill, h.alignment = Font(bold=True, color="FFFFFF"), HEAD if c.need else OPT, Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = max(11, min(34, len(c.name) + 4, ) if c.kind != "text" else 22)
        if c.choices:
            v = DataValidation(type="list", formula1=f'"{",".join(c.choices)}"', allow_blank=not c.need)
            ws.add_data_validation(v)
            v.add(f"{get_column_letter(i)}2:{get_column_letter(i)}{LIMITS[name] + 1}")
    ws.freeze_panes = "A2"
    for r in rows:
        ws.append([r.get(c.key) for c in cols])
    for i, c in enumerate(cols, 1):
        f = {"date": "yyyy-mm-dd", "datetime": "yyyy-mm-dd hh:mm"}.get(c.kind)
        if f:
            for row in range(2, len(rows) + 2):
                ws.cell(row, i).number_format = f


def _bytes(wb: Workbook) -> bytes:
    f = io.BytesIO()
    wb.save(f)
    return f.getvalue()


def _readme(wb: Workbook, intro: str) -> None:
    ws = wb.active
    ws.title = "Read me"
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width, ws.column_dimensions["C"].width, ws.column_dimensions["D"].width = 24, 26, 12, 96
    ws["A1"] = "Your warehouse in Gehirn WMS"
    ws["A1"].font = Font(bold=True, size=16)
    ws["A2"] = intro
    ws["A3"] = "Only Products and Orders are needed. Delete the rows or sheets you do not use: standard values take their place."
    ws["A4"] = "Blue headings must be filled in, grey ones are optional. The order of the columns does not matter."
    n = 6
    for s, (h, cols) in SHEETS.items():
        ws.cell(n, 1, s).font = Font(bold=True, size=12)
        ws.cell(n, 4, h)
        n += 1
        for c in cols:
            ws.cell(n, 2, c.name)
            ws.cell(n, 3, "needed" if c.need else "optional")
            ws.cell(n, 4, (c.help + (f" One of: {', '.join(c.choices)}." if c.choices else "")).strip())
            n += 1
        n += 1
    ws.cell(n, 1, "Settings for the Rules sheet").font = Font(bold=True, size=12)
    n += 1
    for k, h in EXTRA_RULES.items():
        ws.cell(n, 2, k)
        ws.cell(n, 4, h)
        n += 1
    for r in rules.spec():
        ws.cell(n, 2, r["key"])
        ws.cell(n, 3, "yes" if r["standard"] is True else "no" if r["standard"] is False else r["standard"])
        ws.cell(n, 4, f"{r['label']}. {r['help']}" + (f" One of: {', '.join(c['value'] for c in r['choices'])}." if r["choices"] else ""))
        n += 1


def template_bytes() -> bytes:
    """The blank format with a small example that loads as it is."""
    wb = Workbook()
    _readme(wb, "This file has a small example. Replace it with your own data and upload it on the Your data screen.")
    d = datetime(2027, 1, 11)
    prods = [("A-100", "Sparkling water 24 x 12 oz", "case", 60, None, 420, "Beverages", 16, 11, 9, 27, 11, 240, "Clearbrook"), ("A-110", "Cola 24 x 12 oz", "case", 60, None, 600, "Beverages", 16, 11, 9, 28, 12, 240, "Clearbrook"), ("A-200", "Potato chips 12 x 8 oz", "case", 48, None, 380, "Snacks", 18, 13, 10, 9, 19, 120, "Harvest Lane"),
             ("A-210", "Trail mix 12 x 8 oz", "case", 48, None, 200, "Snacks", 14, 10, 8, 8, 31, 180, "Harvest Lane"), ("A-300", "Paper towels 6 rolls", "case", 30, None, 240, "Paper goods", 22, 16, 12, 11, 16, None, "Union Paper"), ("B-100", "USB-C cable", "piece", 800, 20, 640, "Electronics", 6, 4, 1, 0.2, 7, None, "Eastway"),
             ("B-110", "Wall charger", "piece", 600, 20, 480, "Electronics", 4, 3, 2, 0.4, 13, None, "Eastway"), ("B-200", "Hand cream", "piece", 1440, 24, 700, "Beauty", 6, 2, 2, 0.4, 6, 700, "Pioneer")]
    keys = ("code", "name", "kind", "per_pallet", "per_case", "on_hand", "family", "l_in", "w_in", "h_in", "lb", "value", "shelf_days", "supplier")
    _sheet(wb, "Products", [dict(zip(keys, p)) for p in prods])
    lines = [("SO-1001", "C-01", "A-100", 6), ("SO-1001", "C-01", "A-200", 4), ("SO-1001", "C-01", "B-100", 10), ("SO-1002", "C-02", "A-110", 60), ("SO-1002", "C-02", "A-300", 8), ("SO-1003", "C-03", "A-210", 5), ("SO-1003", "C-03", "A-100", 3), ("WEB-1", "C-04", "B-100", 1), ("WEB-1", "C-04", "B-200", 2), ("WEB-2", "C-04", "B-110", 1), ("WEB-3", "C-04", "B-200", 1), ("WEB-3", "C-04", "B-110", 2)]
    _sheet(wb, "Orders", [{"number": n, "customer": c, "sku": s, "qty": q, "created": d + timedelta(hours=8 if n == "WEB-3" else 5)} for n, c, s, q in lines])
    _sheet(wb, "Customers", [{"code": "C-01", "name": "Corner Pantry Lowell", "channel": "store", "priority": 2, "route": "North", "min_shelf_days": 10, "street": "12 Mill Street", "city": "Lowell", "state": "MA", "zip": "01852"}, {"code": "C-02", "name": "Campus Dining", "channel": "wholesale", "priority": 3, "route": "South", "min_shelf_days": 14, "city": "Providence", "state": "RI", "zip": "02903"},
                             {"code": "C-03", "name": "Village Grocer Nashua", "channel": "store", "priority": 1, "route": "North", "street": "301 Station Avenue", "city": "Nashua", "state": "NH", "zip": "03060"}, {"code": "C-04", "name": "Online shop", "channel": "online", "priority": 1, "route": "Parcel"}])
    _sheet(wb, "Trucks", [{"route": "North", "times": "11:00", "carrier": "GehirnTruckOp", "kind": "truck"}, {"route": "South", "times": "13:30", "carrier": "GehirnTruckOp", "kind": "truck"}, {"route": "Parcel", "times": "12:30, 17:00", "carrier": "Parcel carrier", "kind": "parcel"}])
    _sheet(wb, "People", [{"code": "W01", "name": "Maya Torres", "skills": "lift, receiving, count", "shift_start": "06:00", "shift_end": "14:30", "wage": 29}, {"code": "W02", "name": "Dan Brooks", "skills": "receiving, lift, case", "shift_start": "06:00", "shift_end": "14:30", "wage": 27}, {"code": "W03", "name": "Tom Murphy", "skills": "case, piece", "shift_start": "06:00", "shift_end": "14:30", "wage": 26},
                          {"code": "W04", "name": "Ivy Chen", "skills": "piece, pack", "shift_start": "09:00", "shift_end": "17:30", "wage": 26}])
    _sheet(wb, "Deliveries", [{"number": "PO-501", "supplier": "Clearbrook", "sku": "A-100", "qty": 240, "appt": d + timedelta(hours=9, minutes=30), "expiry": date(2027, 9, 1)}])
    _sheet(wb, "Rules", [{"key": "company", "value": "My warehouse"}, {"key": "start", "value": "2027-01-11 06:00"}, {"key": "each_orders", "value": 12}])
    return _bytes(wb)


def write_workbook(ds: dict, orders: list[dict], intro: str) -> bytes:
    """A dataset in the upload format, as a full-size example to copy from."""
    wb = Workbook()
    _readme(wb, intro)
    word = {"each": "piece"}
    hm = lambda m: f"{m // 60:02d}:{m % 60:02d}"  # noqa: E731
    back = {"dock": "receiving", "lift": "lift", "case": "case", "each": "piece", "pack": "pack", "count": "count"}
    _sheet(wb, "Products", [{**s, "kind": word.get(s["kind"], s["kind"]), "loc": s.get("face"), "hazmat": "yes" if s["hazmat"] else "no"} for s in ds["skus"]])
    _sheet(wb, "Orders", orders)
    _sheet(wb, "Stock", [{**s, "expiry": date.fromisoformat(s["expiry"]) if s.get("expiry") else None, "received": datetime.fromisoformat(s["received"]).date() if s.get("received") else None} for s in ds["stock"]])
    _sheet(wb, "Locations", [{**l, "kind": word.get(l["kind"], l["kind"]), "hazmat": "yes" if l["hazmat"] else "no"} for l in ds["locations"] if l["kind"] != "dock"])
    _sheet(wb, "Customers", ds["customers"])
    if ds.get("clients"):
        _sheet(wb, "Storage clients", [{**c, **c["rates"]} for c in ds["clients"]])
    _sheet(wb, "Kits", [{"code": k["code"], "name": k["name"], "sku": c, "qty": q} for k in ds.get("kits") or [] for c, q in k["parts"]])
    _sheet(wb, "Trucks", [{**r, "times": ", ".join(r["times"])} for r in ds["routes"]])
    _sheet(wb, "People", [{**w, "skills": ", ".join(back[s] for s in w["skills"]), "shift_start": hm(w["shift_start"]), "shift_end": hm(w["shift_end"])} for w in ds["workers"]])
    _sheet(wb, "Rules", [{"key": "company", "value": ds["company"]}, {"key": "start", "value": ds["start"].replace("T", " ")[:16]}])
    return _bytes(wb)
