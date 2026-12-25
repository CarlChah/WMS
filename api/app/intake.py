"""Makes sense of files nobody prepared for this system: which table is which, and which column is what.

A sheet or a CSV file is recognized by its name, or else by its headings. What was understood goes back to the screen,
where the person can correct it; the corrected match comes with the next check and with the upload.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field

from openpyxl import load_workbook

HEAD_ROWS = 12  # headings may start below a title


def key(s) -> str:
    """A heading without its spelling: 'Item #', 'ITEM NO.' and 'item number' are the same."""
    s = re.sub(r"[^a-z0-9]+", " ", str(s or "").lower().replace("#", " number ")).strip()
    s = re.sub(r"\b(no|num|nbr|nr)\b", "number", s)
    return re.sub(r"\bqty\b", "quantity", re.sub(r"\blbs\b", "lb", s))


SHEET_NAMES = {
    "Products": ("items", "item", "item master", "item list", "product", "product list", "product master", "skus", "sku list", "sku master", "catalog"),
    "Orders": ("order", "sales orders", "sales order", "open orders", "order lines", "customer orders", "orders export"),
    "Stock": ("stock on hand", "inventory", "inventory by location", "on hand"),
    "Locations": ("location", "bins", "bin list", "location list", "slots"),
    "Customers": ("customer", "customer list", "accounts", "clients"),
    "Kits": ("kit list", "bundles", "bill of materials", "bom", "boms", "kit components"),
    "Trucks": ("routes", "departures", "truck routes"),
    "People": ("employees", "staff", "workers", "team"),
    "Deliveries": ("purchase orders", "inbound", "receipts", "pos", "open pos"),
}
ALSO = {
    "Products": {"code": ("sku number", "sku code", "item code", "item id", "product id", "part number", "part", "material", "variant sku", "stock code"),
                 "name": ("item name", "item description", "product description", "title", "desc"), "kind": ("unit of measure", "sales unit", "sell unit", "pick type"),
                 "per_pallet": ("units pallet", "pallet size", "pallet qty", "pieces per pallet", "case per pallet", "ti hi total"), "per_case": ("pack size", "case size", "case quantity", "units case", "pieces per case", "inner pack", "pack"),
                 "on_hand": ("available", "in stock", "quantity in stock", "stock on hand", "stock quantity", "inventory", "inventory quantity", "current stock", "quantity", "qoh", "soh", "variant inventory quantity"),
                 "loc": ("bin location", "warehouse location", "slot"), "family": ("product type", "type", "department", "class", "item group", "collection"), "supplier": ("vendor", "vendor name", "supplier name", "brand"),
                 "l_in": ("length",), "w_in": ("width",), "h_in": ("height",), "lb": ("unit weight", "item weight", "weight each", "gross weight"), "value": ("cost price", "cost per item", "standard cost", "average cost", "unit value"),
                 "lead_days": ("lead time",), "shelf_days": ("shelf life",)},
    "Orders": {"number": ("sales order", "sales order number", "so number", "so", "invoice number", "invoice", "document number", "reference"),
               "customer": ("customer number", "customer id", "sold to", "sold to name", "client", "account", "account name", "company", "store", "shipping name", "billing name", "buyer"),
               "sku": ("item number", "item code", "item id", "sku number", "product number", "product id", "part number", "part", "material", "lineitem sku", "variant sku"),
               "name": ("item description", "item name", "product name", "product description", "description", "lineitem name", "title"), "qty": ("order quantity", "ordered quantity", "quantity ordered", "lineitem quantity", "pieces", "cases", "open quantity"),
               "created": ("created at", "order time", "order placed", "entered", "date ordered"), "ship_by": ("ship by date", "requested ship date", "requested date", "required date", "need by", "delivery date", "promise date", "promised"),
               "ship_to": ("ship to name", "delivery name", "consignee"),
               "street": ("shipping street", "shipping address1", "shipping address 1", "shipping address", "ship to address", "ship to street", "delivery address", "address1"),
               "city": ("shipping city", "ship to city", "delivery city", "town"), "state": ("shipping province", "shipping state", "ship to state", "province", "region"),
               "zip": ("shipping zip", "ship to zip", "ship to zip code", "shipping postcode", "shipping postal code", "postcode")},
    "Stock": {"sku": ("item number", "item code", "sku number", "product number", "part number"), "location": ("location code", "bin location", "warehouse location"), "qty": ("on hand", "quantity on hand", "available", "stock")},
    "Customers": {"code": ("customer number", "customer id", "account number"), "name": ("company", "customer", "account name"), "street": ("address1", "shipping address"), "state": ("province",), "zip": ("postcode",), "channel": ("customer type", "channel")},
    "People": {"name": ("employee", "employee name", "worker"), "code": ("employee id", "employee number", "badge"), "shift_start": ("start time", "from"), "shift_end": ("end time", "to")},
    "Deliveries": {"supplier": ("vendor", "vendor name"), "sku": ("item number", "item code", "sku number", "part number"), "qty": ("quantity ordered", "open quantity"), "appt": ("expected date", "expected", "delivery date", "arrival", "due date")},
}
# what a table must have to be taken for one when its name says nothing
MARKS = {"Products": ("code", "name"), "Orders": ("number", "sku", "qty"), "Stock": ("sku", "location", "qty"), "Locations": ("code", "kind", "aisle"), "Customers": ("code", "name", "city"),
         "Kits": ("code", "sku", "qty"), "Trucks": ("route", "times"), "People": ("name", "shift_start"), "Deliveries": ("sku", "qty", "appt", "supplier")}


class Csv:
    """A text file with the one thing the reader needs of a sheet."""

    def __init__(self, data: bytes):
        text = None
        for enc in ("utf-8-sig", "cp1252"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                pass
        if text is None or "\x00" in text:
            raise ValueError
        head = text.split("\n", 1)[0]
        self.text, self.sep = text, max(",;\t|", key=head.count)

    def iter_rows(self, values_only: bool = True, max_row: int | None = None):
        for n, r in enumerate(csv.reader(io.StringIO(self.text), delimiter=self.sep), 1):
            if max_row and n > max_row:
                return
            yield r


@dataclass
class Table:
    label: str  # the sheet or file name, as the person knows it
    ws: object
    sheet: str = ""  # what it is: a key of workbook.SHEETS, or nothing
    row: int = 1  # the row with the headings
    head: list = field(default_factory=list)
    at: dict[str, int] = field(default_factory=dict)  # our column -> theirs
    peek: list = field(default_factory=list)
    sure: bool = True  # recognized by its own name, not guessed

    def out(self) -> dict:
        def show(v) -> str:
            return "" if v is None else str(v)[:40]

        return {"label": self.label, "sheet": self.sheet, "sure": self.sure, "head": [show(v) for v in self.head[:60]], "at": self.at, "sample": [[show(v) for v in r[:60]] for r in self.peek[self.row:self.row + 3]]}


def columns(head, cols, sheet: str) -> dict[str, int]:
    """Our column -> the place of the heading that means it."""
    names = [key(v) if v is not None else "" for v in head]
    at: dict[str, int] = {}
    for c in cols:
        for i, v in enumerate(names):
            if v and v == key(c.name) and i not in at.values():
                at[c.key] = i
                break
    more = ALSO.get(sheet, {})
    for words in (lambda c: c.also, lambda c: more.get(c.key, ())):
        for c in cols:
            if c.key in at:
                continue
            for w in words(c):  # the first word in the list is the best one
                i = next((i for i, v in enumerate(names) if v and i not in at.values() and v == key(w)), None)
                if i is not None:
                    at[c.key] = i
                    break
    if sheet == "Orders" and "customer" not in at and "ship_to" in at:
        at["customer"] = at.pop("ship_to")
    if sheet == "Orders" and "number" not in at and "lineitem sku" in names and "name" in names:  # a Shopify export calls it Name
        at["number"] = names.index("name")
    return at


def headings(peek: list, cols, sheet: str) -> tuple[int, dict[str, int]]:
    best = (0, {})
    for n, r in enumerate(peek, 1):
        at = columns(r, cols, sheet)
        if len(at) > len(best[1]):
            best = (n, at)
    return best


def tables(data: bytes, parts: list[dict] | None, filename: str = "") -> list[Table]:
    """Every sheet and every CSV file in what was sent. ``parts``: name and size of each file when several came together."""
    out, pos = [], 0
    files = parts or [{"name": filename or "file", "size": len(data)}]
    for p in files:
        blob = data[pos:pos + int(p["size"])]
        pos += int(p["size"])
        name = str(p["name"])[:120]
        try:
            if blob[:2] == b"PK":
                wb = load_workbook(io.BytesIO(blob), read_only=True, data_only=True)
                got = [(s if len(files) == 1 else f"{name}: {s}", s, wb[s]) for s in wb.sheetnames]
            else:
                got = [(name, re.sub(r"\.\w+$", "", name), Csv(blob))]
            for label, own, ws in got:
                t = Table(label, ws, sheet=own)
                t.peek = [list(r) for r in ws.iter_rows(max_row=HEAD_ROWS, values_only=True)]
                out.append(t)
        except Exception:
            raise ValueError(f"{name} cannot be read. Save it as .xlsx or .csv and try again.") from None
    return out


def understand(ts: list[Table], sheets: dict, match: dict) -> list[str]:
    """Say of every table what it is. ``match``: what the person corrected, by table name. Returns remarks."""
    taken: set[str] = set()
    say = []
    left = []
    for t in ts:
        own, known = key(t.sheet), ""
        for s in sheets:
            if own == key(s) or own in map(key, SHEET_NAMES.get(s, ())):
                known = s
                break
        exact = own in map(key, sheets)
        t.sheet = ""
        m = match.get(t.label)
        if m is not None:
            known = str(m.get("sheet") or "")
            if known not in sheets:
                continue
        if known and (m is not None or exact) and known not in taken:
            _take(t, known, sheets, m)
            taken.add(known)
        elif m is None:
            left.append((t, known))
    for t, known in left:
        best = (0, "", 0, {})
        for s in sheets:
            if s in taken or s not in MARKS:
                continue
            row, at = headings(t.peek, sheets[s][1], s)
            n = len(at) + 2 * sum(k in at for k in MARKS[s]) + 3 * (s == known)
            if all(k in at for k in MARKS[s]) or (s == known and len(at) >= 2):
                if s == "Products" and "Orders" in sheets and "number" in headings(t.peek, sheets["Orders"][1], "Orders")[1] and "Orders" not in taken and {"sku", "qty", "customer"} <= set(headings(t.peek, sheets["Orders"][1], "Orders")[1]):
                    continue  # an order list with product names in it
                if n > best[0]:
                    best = (n, s, row, at)
        if best[1]:
            t.sheet, t.row, t.at, t.sure = best[1], best[2], best[3], False
            t.head = t.peek[t.row - 1]
            taken.add(t.sheet)
        elif t.peek and any(any(v not in (None, "") for v in r) for r in t.peek) and key(t.label) not in ("read me", "readme"):
            t.row = next(i for i, r in enumerate(t.peek, 1) if any(v not in (None, "") for v in r))
            t.head = t.peek[t.row - 1]
            say.append(t.label)
    return say


def _take(t: Table, sheet: str, sheets: dict, m: dict | None) -> None:
    t.sheet = sheet
    t.row, t.at = headings(t.peek, sheets[sheet][1], sheet)
    t.row = t.row or 1
    t.head = t.peek[t.row - 1] if len(t.peek) >= t.row else []
    if m and isinstance(m.get("at"), dict):
        good = {c.key for c in sheets[sheet][1]}
        t.at = {k: int(i) for k, i in m["at"].items() if k in good and str(i).isdigit() and int(i) < max(1, len(t.head))}
