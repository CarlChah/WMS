"""Where an order is delivered: the address on the order when it has one, else the address of its customer."""
from __future__ import annotations

import re

from . import models as M

FIELDS = {"street": 160, "city": 80, "state": 20, "zip": 12}

_US = """AL Alabama,AK Alaska,AZ Arizona,AR Arkansas,CA California,CO Colorado,CT Connecticut,DE Delaware,DC District of Columbia,FL Florida,GA Georgia,HI Hawaii,ID Idaho,IL Illinois,IN Indiana,IA Iowa,KS Kansas,
KY Kentucky,LA Louisiana,ME Maine,MD Maryland,MA Massachusetts,MI Michigan,MN Minnesota,MS Mississippi,MO Missouri,MT Montana,NE Nebraska,NV Nevada,NH New Hampshire,NJ New Jersey,NM New Mexico,NY New York,
NC North Carolina,ND North Dakota,OH Ohio,OK Oklahoma,OR Oregon,PA Pennsylvania,RI Rhode Island,SC South Carolina,SD South Dakota,TN Tennessee,TX Texas,UT Utah,VT Vermont,VA Virginia,WA Washington,WV West Virginia,
WI Wisconsin,WY Wyoming"""
STATES = {x.strip()[3:].lower(): x.strip()[:2] for x in _US.split(",")}


def clean(d: dict | None) -> dict:
    """The address in ``d``, trimmed, without empty parts."""
    out = {f: " ".join(str(d.get(f) or "").split())[:n] for f, n in FIELDS.items()} if d else {}
    if out.get("zip"):
        out["zip"] = zip_code(out["zip"])
    s = out.get("state", "")
    out["state"] = STATES.get(s.lower(), s.upper() if len(s) == 2 else s)
    return {f: v for f, v in out.items() if v}


def zip_code(v: object) -> str:
    """Excel turns 01852 into the number 1852, and some exports put an apostrophe in front to stop that."""
    t = str(v or "").strip().lstrip("'").strip()
    t = re.sub(r"\.0$", "", t)
    if re.fullmatch(r"\d{3,4}", t):
        t = t.zfill(5)
    return t[:12]


def of(o: M.Order, c: M.Customer) -> dict:
    return dict(o.address) if o.address else clean({f: getattr(c, f) for f in FIELDS})


def other(d: dict | None, c: M.Customer) -> dict:
    """The address in ``d`` when it is not simply where this customer always gets its goods."""
    a = clean(d)
    return {} if a == clean({f: getattr(c, f) for f in FIELDS}) else a


def lines(a: dict) -> list[str]:
    """As written on a label."""
    town = ", ".join(x for x in (a.get("city"), a.get("state")) if x)
    return [x for x in (a.get("street"), " ".join(y for y in (town, a.get("zip")) if y)) if x]


def complete(a: dict) -> bool:
    return bool(a.get("street") and a.get("city") and a.get("zip"))
