"""The sample warehouse: a regional distributor that ships to stores, wholesalers and online shoppers from one building.

``generate`` returns a dataset in the same shape an uploaded workbook is read into, so both enter the database the same
way (``warehouse.load``). Everything comes from a seed: the same seed gives the same warehouse and the same days.
"""
from __future__ import annotations

import math
import random
from datetime import date, datetime, timedelta

from . import config

# ---------------------------------------------------------------- the building
PALLET_AISLES, CHILLED_AISLES, SHELF_AISLES, BAYS = 8, 2, 4, 14  # bays on each side of an aisle
FRONT, BAY_FT = 46.0, 9.0


def site(pallet_aisles: int = PALLET_AISLES, chilled: int = CHILLED_AISLES, shelves: int = SHELF_AISLES, bays: int = BAYS, doors: tuple[int, int] = (6, 8),
         hazmat_bays: int = 3) -> dict:
    """Locations, doors and walking layout of a simple building: pallet racks, a chilled room, then shelving for pieces."""
    xs, x = {}, 14.0
    kinds = ["ambient"] * pallet_aisles + ["chilled"] * chilled + ["shelf"] * shelves
    for n, k in enumerate(kinds, 1):
        xs[n] = round(x, 1)
        nxt = kinds[n] if n < len(kinds) else k
        x += 11.0 if k == "shelf" else 22.0 if nxt != "shelf" else 18.0
    back = FRONT + bays * BAY_FT
    locs = []
    for n, k in enumerate(kinds, 1):
        for b in range(1, 2 * bays + 1):  # odd bays on the left, even on the right
            y = round(FRONT + ((b - 1) // 2 + 0.5) * BAY_FT, 1)
            haz = k == "ambient" and n == pallet_aisles and (b - 1) // 2 >= bays - hazmat_bays
            for lv in range(1, 4 if k == "shelf" else 5):
                base = dict(code=f"{'S' if k == 'shelf' else 'C' if k == 'chilled' else 'A'}{n:02d}-{b:02d}-{lv}", aisle=n, bay=b, level=lv, x=xs[n], y=y,
                            zone="chilled" if k == "chilled" else "ambient", hazmat=haz)
                if k == "shelf":
                    locs.append({**base, "kind": "each", "height_in": (20.0, 42.0, 66.0)[lv - 1], "clear_in": 18.0, "max_lb": 60.0})
                else:
                    locs.append({**base, "kind": "case" if lv == 1 else "reserve", "height_in": (lv - 1) * 64.0 or 30.0, "clear_in": 60.0,
                                 "max_lb": (2800.0, 2800.0, 2500.0, 2200.0)[lv - 1]})
    width = xs[len(kinds)]
    n_in, n_out = doors
    ds = [{"name": f"D{i + 1}", "kind": "in" if i < n_in else "out", "x": round((i + 0.5) * width / (n_in + n_out), 1), "y": 0.0,
           "chilled": False} for i in range(n_in + n_out)]
    if chilled:
        ds[n_in - 1]["chilled"] = True
    mid_case = sum(xs[i] for i in range(1, pallet_aisles + 1)) / max(1, pallet_aisles)
    mid_each = sum(xs[i] for i in range(pallet_aisles + chilled + 1, len(kinds) + 1)) / max(1, shelves) if shelves else mid_case
    out_x = sum(d["x"] for d in ds if d["kind"] == "out") / max(1, n_out)
    in_x = sum(d["x"] for d in ds if d["kind"] == "in") / max(1, n_in)
    locs.append({"code": "DOCK", "kind": "dock", "aisle": 0, "bay": 0, "level": 1, "x": round(in_x, 1), "y": 14.0, "zone": "ambient", "hazmat": False, "height_in": 0.0, "clear_in": 999.0, "max_lb": 99999.0})
    places = {"case_start": [round((mid_case + out_x) / 2, 1), 34.0, 0], "each_start": [round(mid_each, 1), 34.0, 0], "pack": [round(mid_each, 1), 26.0, 0],
              "wrap": [round(out_x - 14, 1), 26.0, 0], "stage": [round(out_x, 1), 16.0, 0]}
    return {"locations": locs, "doors": ds, "layout": {"front": FRONT, "back": back, "xs": {str(k): v for k, v in xs.items()}, "places": places, "bays": bays,
                                                       "width": round(width + 14, 1)}}


# ---------------------------------------------------------------- products
CASE = {  # family: (names, sizes, (l, w, h) of a case, lb, value, cases a pallet, days it keeps, zone, share of volume)
    "Beverages": (["Sparkling water", "Spring water", "Orange juice", "Cola", "Iced tea", "Lemonade", "Sports drink", "Tonic water"], ["24 x 12 oz", "12 x 1 L", "6 x 2 L", "15 x 16 oz"], (16, 11, 9), 27, 11, 60, 240, "ambient", 1.5),
    "Snacks": (["Potato chips", "Tortilla chips", "Pretzels", "Trail mix", "Popcorn", "Granola bars", "Rice cakes", "Salted peanuts"], ["12 x 8 oz", "20 x 2 oz", "8 x 14 oz"], (18, 13, 10), 9, 19, 48, 150, "ambient", 1.3),
    "Pantry": (["Penne pasta", "Tomato sauce", "Olive oil", "Black beans", "Long grain rice", "Chicken broth", "Peanut butter", "Strawberry jam", "Wheat flour"], ["12 x 1 lb", "12 x 24 oz", "6 x 32 oz"], (15, 11, 8), 19, 22, 72, 420, "ambient", 1.2),
    "Paper goods": (["Paper towels", "Bath tissue", "Napkins", "Facial tissue", "Paper plates", "Coffee filters"], ["6 rolls", "12 rolls", "500 count"], (22, 16, 12), 11, 16, 30, 0, "ambient", 1.0),
    "Cleaning": (["Dish soap", "Laundry detergent", "All-purpose cleaner", "Glass cleaner", "Floor cleaner", "Bleach"], ["8 x 28 oz", "4 x 100 oz", "6 x 1 gal"], (16, 12, 11), 31, 24, 48, 0, "ambient", 0.8),
    "Pet food": (["Dry dog food", "Dry cat food", "Cat litter", "Dog treats"], ["30 lb bag", "18 lb bag", "10 x 1 lb"], (24, 15, 6), 38, 26, 40, 300, "ambient", 0.7),
    "Dairy": (["Whole milk yogurt", "Greek yogurt", "Cheddar cheese", "Butter", "Cream cheese", "Oat milk"], ["12 x 6 oz", "12 x 8 oz", "8 x 16 oz"], (14, 10, 8), 12, 28, 80, 38, "chilled", 1.1),
    "Fresh prepared": (["Hummus", "Fresh salsa", "Cut fruit", "Fresh pasta", "Guacamole"], ["8 x 10 oz", "6 x 16 oz"], (13, 10, 6), 8, 31, 90, 24, "chilled", 0.8),
}
EACH = {  # sizes are of one piece; pieces in a case, cases on a pallet
    "Health and beauty": (["Shampoo", "Hand cream", "Toothpaste", "Face wash", "Sunscreen", "Lip balm", "Body lotion", "Vitamin C tablets"], ["travel", "regular", "family"], (7, 2.6, 2.2), 0.7, 6.5, 24, 60, 700, 1.4),
    "Kitchen tools": (["Silicone spatula", "Can opener", "Measuring cups", "Whisk", "Vegetable peeler", "Kitchen shears", "Oven mitt"], ["classic", "steel", "color"], (11, 4, 2), 0.5, 9, 18, 50, 0, 1.0),
    "Office supplies": (["Gel pens", "Sticky notes", "Notebook", "Stapler", "Packing tape", "Index cards", "Highlighters"], ["small", "medium", "large"], (8, 5, 1.5), 0.6, 7, 24, 48, 0, 1.0),
    "Electronics": (["USB-C cable", "Wall charger", "Earbuds", "LED bulb", "Power strip", "AA batteries", "Phone case"], ["basic", "plus", "pro"], (6, 4, 2), 0.5, 16, 20, 40, 0, 1.6),
    "Toys": (["Building blocks", "Card game", "Puzzle", "Plush bear", "Sketch pad", "Modeling clay"], ["mini", "standard", "deluxe"], (9, 7, 3), 1.1, 14, 12, 36, 0, 0.9),
    "Hardware": (["Screwdriver", "Picture hooks", "Duct tape", "Tape measure", "Work gloves", "Wood glue"], ["light", "standard", "heavy"], (9, 4, 2.5), 1.2, 11, 12, 48, 0, 0.7),
}
FIRST = "Maya Luis Priya Dan Aisha Tom Rosa Kofi Lena Marcus Ivy Omar Grace Pavel Nina Theo Ada Hugo Zoe Sam".split()
LAST = "Torres Nguyen Patel Brooks Haddad Murphy Silva Mensah Fischer Reed Chen Farouk Kim Novak Rossi Bell Okafor Lind Park Ortiz".split()
SUPPLIERS = ["Northgate Foods", "Clearbrook Beverages", "Union Paper Works", "Harvest Lane", "Summit Home Goods", "Pioneer Consumer", "Lakeshore Dairy", "Eastway Imports"]
TOWNS = [("Worcester", "MA"), ("Springfield", "MA"), ("Lowell", "MA"), ("Quincy", "MA"), ("Nashua", "NH"), ("Manchester", "NH"), ("Portland", "ME"), ("Providence", "RI"),
         ("Hartford", "CT"), ("New Haven", "CT"), ("Albany", "NY"), ("Burlington", "VT"), ("Framingham", "MA"), ("Salem", "MA"), ("Brockton", "MA"), ("Stamford", "CT"),
         ("Concord", "NH"), ("Newport", "RI")]
ZIPS = {"Worcester": "01608", "Springfield": "01103", "Lowell": "01852", "Quincy": "02169", "Nashua": "03060", "Manchester": "03101", "Portland": "04101", "Providence": "02903", "Hartford": "06103",
        "New Haven": "06510", "Albany": "12207", "Burlington": "05401", "Framingham": "01702", "Salem": "01970", "Brockton": "02301", "Stamford": "06901", "Concord": "03301", "Newport": "02840"}
ROUTES = [  # the trucks of every day
    {"route": "North stores", "carrier": "GehirnTruckOp", "kind": "truck", "times": ["10:30"]}, {"route": "Boston stores", "carrier": "GehirnTruckOp", "kind": "truck", "times": ["12:00"]},
    {"route": "South stores", "carrier": "GehirnTruckOp", "kind": "truck", "times": ["17:00"]}, {"route": "West stores", "carrier": "GehirnTruckOp", "kind": "truck", "times": ["19:00"]},
    {"route": "Wholesale", "carrier": "GehirnTruckOp", "kind": "truck", "times": ["14:30", "19:00"]},
    {"route": "Parcel", "carrier": "Parcel carrier", "kind": "parcel", "times": ["12:30", "16:30", "20:00"]},
]
STORE_ROUTE = {"NH": "North stores", "ME": "North stores", "VT": "North stores", "MA": "Boston stores", "RI": "South stores", "CT": "South stores", "NY": "West stores"}

STREETS = ["Mill Street", "Harbor Road", "Station Avenue", "Orchard Lane", "Commerce Way", "Elm Street", "Bridge Street", "Quarry Road", "Meadow Drive", "Foundry Street", "Park Avenue"]


def _address(n: int, town: str, state: str) -> dict:
    """A made-up street in a real town."""
    return {"street": f"{(n * 37) % 480 + 2} {STREETS[n % len(STREETS)]}", "city": town, "state": state, "zip": ZIPS[town]}


def _products(r: random.Random) -> list[dict]:
    out = []
    for kind, table in (("case", CASE), ("each", EACH)):
        n = 100 if kind == "case" else 500
        for fam, spec in table.items():
            names, sizes, dims, lb, val, a, b = spec[:7]
            keeps, zone, share = spec[7], (spec[8] if kind == "case" else "ambient"), spec[-1]
            if kind == "case":
                per_pallet, keeps = a, b
                zone = spec[7]
            else:
                per_case, cases_pallet, keeps = a, b, spec[7]
            brands = ["Harbor", "Meadow", "Everyday"] if kind == "case" else ["Harbor", "Bright", "Nord"]
            combos = [(nm, sz, br) for nm in names for sz in sizes for br in brands]
            r.shuffle(combos)
            want = {"Beverages": 34, "Snacks": 34, "Pantry": 38, "Paper goods": 24, "Cleaning": 28, "Pet food": 18, "Dairy": 26, "Fresh prepared": 18}.get(fam, 38)
            for nm, sz, br in combos[:want]:
                n += 1
                k = r.uniform(0.85, 1.2)
                d = tuple(round(v * k, 1) for v in dims)
                haz = fam == "Cleaning" and nm == "Bleach"
                p = {"code": f"{'C' if kind == 'case' else 'E'}{n:04d}", "name": f"{br} {nm.lower()}, {sz}", "family": fam, "kind": kind, "zone": zone, "hazmat": haz,
                     "l_in": d[0], "w_in": d[1], "h_in": d[2], "lb": round(lb * k, 1), "value": round(val * r.uniform(0.7, 1.5), 2), "shelf_days": keeps,
                     "supplier": "Lakeshore Dairy" if zone == "chilled" else r.choice([s for s in SUPPLIERS if s != "Lakeshore Dairy"]), "lead_days": float(r.choice((1, 2, 2, 3, 3, 4))),
                     "share": share}
                if kind == "case":
                    p |= {"per_case": 1, "per_pallet": max(20, int(per_pallet / k)), "pallet_in": round(r.uniform(42, 57), 0)}
                else:
                    p |= {"per_case": per_case, "per_pallet": per_case * cases_pallet, "pallet_in": round(r.uniform(38, 56), 0)}
                out.append(p)
    # popularity: a few products make most of the lines
    for kind in ("case", "each"):
        mine = [p for p in out if p["kind"] == kind]
        r.shuffle(mine)
        for i, p in enumerate(mine):
            p["pop"] = p.pop("share") / (i + 3) ** 0.85
        tot = sum(p["pop"] for p in mine)
        for p in mine:
            p["pop"] /= tot
    return out


VOLUME = {"stores": 54, "store_case": 21, "store_each": 8, "wholesale": 22, "wholesale_lines": 8, "online": 760, "online_lines": 1.9}


# three companies store their goods here; everything else is Bayline's own
CLIENTS = [
    {"code": "LAKE", "name": "Lakeshore Dairy", "contact": "Nora Whitfield", "email": "accounts@lakeshoredairy.example", "street": "118 Creamery Road", "city": "Burlington", "state": "VT", "zip": "05401", "terms_days": 30, "tax_pct": 0.0, "families": ("Dairy", "Fresh prepared"),
     "rates": {"store_pallet": 18, "store_chilled": 26, "in_pallet": 14, "order": 2.5, "case": 0.55, "pallet_out": 11, "ship_pallet": 7.5, "return_unit": 1.5, "account": 250, "minimum": 5000}},
    {"code": "PAW", "name": "Pawprint Pet Foods", "contact": "Eli Marsh", "email": "billing@pawprintpets.example", "street": "42 Foundry Street", "city": "Nashua", "state": "NH", "zip": "03060", "terms_days": 30, "tax_pct": 0.0, "families": ("Pet food",),
     "rates": {"store_pallet": 17, "in_pallet": 12, "order": 2, "case": 0.5, "pallet_out": 10, "ship_pallet": 7.5, "account": 150, "minimum": 7500}},
    {"code": "VOLT", "name": "Voltline Electronics", "contact": "Priya Raman", "email": "ap@voltline.example", "street": "9 Harbor Road", "city": "Quincy", "state": "MA", "zip": "02169", "terms_days": 15, "tax_pct": 0.0, "families": ("Electronics",),
     "rates": {"store_pallet": 20, "store_shelf": 4, "in_pallet": 16, "order": 0.75, "piece": 0.15, "box": 0.5, "return_unit": 1, "account": 200}},
]


def past_clients(seed: int, start: date) -> list[dict]:
    """What was done and stored for the clients in the months before the sample starts: the last month is ready to bill, the one before is on
    invoices. Shaped after days this warehouse really runs."""
    r = random.Random(f"clients-{seed}")
    out = []
    y, m = (start.year, start.month - 2) if start.month > 2 else (start.year - 1, start.month + 10)
    day = date(y, m, 1)
    while day < start:
        wd = (1.1, 1.0, 1.0, 1.05, 1.1, 0.8, 0.65)[day.weekday()]
        for c in CLIENTS:
            u = CLIENT_DAY[c["code"]]
            busy = wd * r.uniform(0.93, 1.07)
            qty = {k: max(0, round(v * (r.uniform(0.96, 1.04) if k.startswith("store") else busy))) for k, v in u["qty"].items()}
            out.append({"client": c["code"], "day": day, "qty": {**{k: v for k, v in qty.items() if v}, "account": 1}, "prices": dict(c["rates"]), "labor": round(u["labor"] * busy * r.uniform(0.97, 1.05), 2), "boxes": round(u["boxes"] * busy, 2)})
        day += timedelta(days=1)
    return out


CLIENT_DAY = {  # an ordinary day of each client
    "LAKE": {"qty": {"store_cuft": 4600, "store_chilled": 101, "in_pallet": 11, "in_truck": 1, "case": 1030, "pallet_out": 9, "line": 178, "order": 66, "ship_pallet": 17}, "labor": 178, "boxes": 0},
    "PAW": {"qty": {"store_cuft": 2050, "store_pallet": 46, "in_pallet": 4, "in_truck": 1, "case": 212, "pallet_out": 4, "line": 54, "order": 40, "ship_pallet": 7}, "labor": 50, "boxes": 0},
    "VOLT": {"qty": {"store_cuft": 1060, "store_pallet": 38, "store_shelf": 38, "in_pallet": 1, "piece": 845, "line": 378, "order": 268, "box": 141, "return_unit": 5}, "labor": 205, "boxes": 53},
}


def _expected(p: dict) -> tuple[float, float]:
    """(lines, units) a day this product should see, from the volumes above."""
    v = VOLUME
    if p["kind"] == "case":
        a, b = v["stores"] * v["store_case"] * p["pop"], v["wholesale"] * v["wholesale_lines"] * p["pop"]
        return a + b, a * 3.4 + b * (0.35 * p["per_pallet"] + 0.65 * 14)
    a, b = v["stores"] * v["store_each"] * p["pop"], v["online"] * v["online_lines"] * p["pop"]
    return a + b, a * 6 + b * 1.35


def shelf_units(p: dict) -> int:
    """Pieces that fit in one shelf location, in whole cases."""
    vol = p["l_in"] * p["w_in"] * p["h_in"]
    n = int(40 * 20 * 15 * 0.7 / max(1.0, vol))
    return max(p["per_case"], min(n, 12 * p["per_case"]) // p["per_case"] * p["per_case"])


def _kits(skus: list[dict]) -> list[dict]:
    """Three gift sets from steady sellers of one or two families."""
    each = sorted((s for s in skus if s["kind"] == "each" and not s["hazmat"]), key=lambda s: -s["units_day"])
    fam: dict[str, list[dict]] = {}
    for s in each:
        fam.setdefault(s["family"], []).append(s)
    out = []
    for code, name, take in (("SET-CARE", "Travel care set", ("Health and beauty",) * 3), ("SET-DESK", "New desk set", ("Office supplies",) * 3), ("SET-GIFT", "Kitchen and care gift box", ("Kitchen tools", "Kitchen tools", "Health and beauty"))):
        used = {f: 0 for f in take}
        parts = []
        for f in take:
            pool = fam.get(f, [])
            i = 3 + 2 * used[f]
            used[f] += 1
            if i < len(pool):
                parts.append([pool[i]["code"], 1 if len(parts) else 2])
        if len(parts) > 1:
            out.append({"code": code, "name": name, "parts": parts})
    return out


def generate(seed: int | None = None) -> dict:
    seed = config.SEED if seed is None else seed
    r = random.Random(seed)
    start = config.SIM_START
    b = site()
    prods = _products(r)
    faces = {"case": [l for l in b["locations"] if l["kind"] == "case"], "each": [l for l in b["locations"] if l["kind"] == "each"]}
    front = b["layout"]["front"]
    # Today's pick locations follow last year's sales: fine once, out of date now. That is what slotting repairs.
    skus, stock = [], []
    for kind in ("case", "each"):
        for zone, haz in (("ambient", False), ("ambient", True), ("chilled", False)):
            group = [p for p in prods if p["kind"] == kind and p["zone"] == zone and p["hazmat"] == haz]
            spots = sorted((l for l in faces[kind] if l["zone"] == zone and l["hazmat"] == haz), key=lambda l: abs(l["x"] - b["layout"]["places"]["each_start" if kind == "each" else "case_start"][0]) + l["y"] - front + (12 if l["level"] == 3 else 0))
            group.sort(key=lambda p: -p["pop"] * math.exp(r.gauss(0, 1.15)))
            pick = sorted(r.sample(range(len(spots)), min(len(group), len(spots)))) if group else []
            for p, i in zip(group, pick):
                p["face"] = spots[i]["code"]
    lot = 0
    free = [l for l in b["locations"] if l["kind"] == "reserve"]
    r.shuffle(free)
    pools: dict[tuple, list[dict]] = {}
    for l in free:
        pools.setdefault((l["zone"], l["hazmat"]), []).append(l)
    for p in prods:
        if "face" not in p:
            continue
        lines, units = _expected(p)
        trend = r.uniform(-0.25, 0.35)
        hist = []
        for d in range(28):
            day = start.date() - timedelta(days=28 - d)
            wd = (1.12, 1.05, 1.0, 1.03, 1.1, 0.85, 0.7)[day.weekday()]
            hist.append(max(0, round(units * wd * (1 + trend * (d - 14) / 28) * math.exp(r.gauss(0, 0.28)))))
        cap = int(1.5 * p["per_pallet"]) if p["kind"] == "case" else shelf_units(p)
        s = {k: p[k] for k in ("code", "name", "family", "kind", "zone", "hazmat", "per_case", "per_pallet", "l_in", "w_in", "h_in", "lb", "pallet_in", "value", "shelf_days", "supplier", "lead_days")}
        s |= {"face": p["face"], "face_max": cap, "face_min": max(p["per_case"], int(cap * 0.3)), "lines_day": round(lines, 2), "units_day": round(sum(hist) / 28, 2), "history": hist,
              "pop": round(p["pop"], 7)}
        skus.append(s)

        def lotinfo(age: int) -> dict:
            nonlocal lot
            lot += 1
            exp = (start.date() + timedelta(days=max(3, int(p["shelf_days"] * r.uniform(0.75, 1.0)) - age))).isoformat() if p["shelf_days"] else None
            return {"lot": f"L{26000 + lot}", "expiry": exp, "received": (start - timedelta(days=age, hours=r.randint(0, 9))).isoformat()}

        q = max(1, int(cap * r.uniform(0.25, 1.0)))
        row = {"sku": p["code"], "location": p["face"], "qty": q, **lotinfo(r.randint(6, 14) if p["shelf_days"] and p["shelf_days"] < 60 else r.randint(8, 40))}
        if r.random() < 0.05:
            row["real_qty"] = max(0, q - r.randint(1, max(2, int(q * 0.5))))  # the record is wrong until somebody counts
        stock.append(row)
        cover = r.uniform(2.2, 4.6)
        n = max(1, min(9, math.ceil(cover * units / p["per_pallet"])))
        if r.random() < 0.03:
            n = 0
        pool = pools.get((p["zone"], p["hazmat"]), [])
        for k in range(n):
            if len(pool) < 12:  # leave room for what arrives
                break
            at = pool.pop()
            stock.append({"sku": p["code"], "location": at["code"], "qty": p["per_pallet"], **lotinfo(max(0, (5 if p["shelf_days"] and p["shelf_days"] < 60 else 12) - 2 * k))})
    for row in r.sample([s for s in stock if s["location"][-1] != "1"], 4):
        row["status"], row["note"] = "hold", "Waiting for a quality check"
    whose = {f: c["code"] for c in CLIENTS for f in c["families"]}
    for s in skus:
        s["client"] = whose.get(s["family"])
    customers = []
    chains = ["Corner Pantry", "Greenleaf Market", "Village Grocer", "Daily Goods"]
    for i in range(VOLUME["stores"]):
        town, state = TOWNS[i % len(TOWNS)]
        route = STORE_ROUTE[state]
        if state == "MA" and town in ("Worcester", "Springfield"):
            route = "West stores"
        ch = chains[i % 4]
        customers.append({"code": f"S{i + 1:03d}", "name": f"{ch} {town}{' ' + str(i // len(TOWNS) + 1) if i >= len(TOWNS) else ''}", "channel": "store", "priority": 3 if ch == "Greenleaf Market" else 2 if ch == "Corner Pantry" else 1,
                          "min_shelf_days": 7, "route": route, **_address(i, town, state)})
    for i, nm in enumerate(["Atlantic Foodservice", "Bluebird Hotels", "Campus Dining Group", "Harborview Hospital", "Metro Office Supply", "New England Vending", "Old Mill Restaurants", "Pinecrest Schools"]):
        town, state = TOWNS[(i * 5) % len(TOWNS)]
        customers.append({"code": f"W{i + 1:03d}", "name": nm, "channel": "wholesale", "priority": 3 if i in (0, 3) else 2 if i % 2 else 1, "min_shelf_days": 10, "route": "Wholesale", **_address(i + 60, town, state)})
    customers.append({"code": "WEB", "name": "Online shop", "channel": "online", "priority": 1, "min_shelf_days": 60, "route": "Parcel", "city": "", "state": ""})
    customers.append({"code": "WEBX", "name": "Online shop, express", "channel": "online", "priority": 2, "min_shelf_days": 60, "route": "Parcel", "city": "", "state": ""})
    crew = [(["lift", "dock", "count"], 360, 870), (["lift", "dock", "case"], 360, 870), (["lift", "count", "case"], 660, 1200), (["dock", "lift", "case"], 360, 870), (["dock", "pack", "case"], 660, 1200),
            (["case", "dock", "each"], 360, 870), (["case", "each", "pack"], 360, 870), (["case", "dock", "count"], 420, 930), (["case", "each", "pack"], 600, 1110),
            (["each", "pack", "count"], 360, 870), (["each", "pack", "case"], 660, 1200), (["pack", "each", "count"], 420, 930), (["pack", "each", "dock"], 690, 1200)]
    workers = [{"code": f"W{i + 1:02d}", "name": f"{FIRST[i]} {LAST[i]}", "skills": s, "shift_start": a, "shift_end": z, "wage": 27.0 + (2.0 if s[0] == "lift" else 0.0),
                "true_pace": round(min(1.25, max(0.78, r.gauss(1.0, 0.11))), 3)} for i, (s, a, z) in enumerate(crew)]
    return {"company": config.DEMO_COMPANY, "start": start.isoformat(), "seed": seed, "source": "sample", **b, "kits": _kits(skus), "skus": skus, "stock": stock, "customers": customers, "clients": [{k: v for k, v in c.items() if k != "families"} for c in CLIENTS], "client_days": past_clients(seed, start.date()), "routes": ROUTES,
            "workers": workers, "orders": [], "inbound": [], "settings": {}}


# ---------------------------------------------------------------- the days: orders and deliveries
def _qty(r: random.Random, s, channel: str) -> int:
    if s.kind == "case":
        if channel == "wholesale":
            return s.per_pallet * r.choice((1, 1, 2)) if r.random() < 0.35 else r.randint(6, 22)
        return 1 + min(9, int(r.expovariate(1 / 2.4)))
    return 1 + (r.random() < 0.25) + (r.random() < 0.08) if channel == "online" else 2 * r.randint(1, 5)


HOURS = [1, 1, 1, 1, 1, 2, 3, 5, 7, 9, 10, 9, 8, 7, 7, 6, 6, 5, 5, 6, 5, 4, 3, 2]  # when online shoppers order


def day_orders(seed: int, day: date, skus: list, pop: dict[int, float], customers: list) -> list[dict]:
    """Orders of one day: ``{customer, created, lines: [(sku, qty)]}``. ``skus`` and ``customers`` are database rows."""
    r = random.Random(f"{seed}-{day.isoformat()}")
    wd = (1.1, 1.0, 1.0, 1.05, 1.1, 0.8, 0.65)[day.weekday()]
    mid = datetime(day.year, day.month, day.day)
    by_kind = {k: [s for s in skus if s.kind == k] for k in ("case", "each")}
    w = {k: [pop.get(s.id, 0.001) for s in v] for k, v in by_kind.items()}

    def draw(kind: str, n: int) -> list:
        if not by_kind[kind] or n <= 0:
            return []
        return list({s.id: s for s in r.choices(by_kind[kind], w[kind], k=n)}.values())

    fam: dict[str, list] = {}
    for s in by_kind["each"]:
        fam.setdefault(s.family, []).append(s)
    out = []
    for c in customers:
        if c.channel == "store" and r.random() < min(1.0, 0.92 * wd):
            items = draw("case", max(2, round(r.gauss(VOLUME["store_case"], 4)))) + draw("each", max(0, round(r.gauss(VOLUME["store_each"], 2))))
            a, b = (10, 330) if c.route in ("North stores", "Boston stores") else (330, 870)  # the evening trucks take orders until the middle of the afternoon
            late = r.random() < 0.08
            out.append({"customer": c, "created": mid + timedelta(minutes=r.randint(450, 900) if late else r.randint(a, b)), "lines": [(s, _qty(r, s, "store")) for s in items]})
    whole = [c for c in customers if c.channel == "wholesale"]
    for _ in range(round(VOLUME["wholesale"] * wd) if whole else 0):
        items = draw("case", max(1, round(r.gauss(VOLUME["wholesale_lines"], 3))))
        out.append({"customer": r.choice(whole), "created": mid + timedelta(minutes=r.randint(10, 340) if r.random() < 0.45 else r.randint(400, 960)), "lines": [(s, _qty(r, s, "wholesale")) for s in items]})
    web = [c for c in customers if c.channel == "online"]
    for _ in range(round(VOLUME["online"] * wd) if web else 0):
        h = r.choices(range(24), HOURS)[0]
        items = draw("each", 1)
        while items and len(items) < 5 and r.random() < 0.46:
            nxt = r.choice(fam[items[0].family]) if r.random() < 0.4 else draw("each", 1)[0]
            if nxt not in items:
                items.append(nxt)
        out.append({"customer": web[-1] if len(web) > 1 and r.random() < 0.12 else web[0], "created": mid + timedelta(minutes=h * 60 + r.randint(0, 59)), "lines": [(s, _qty(r, s, "online")) for s in items],
                    "ship_to": f"{r.choice(FIRST)} {r.choice(LAST)}", "address": _address(len(out) * 7 + day.day, *r.choice(TOWNS))})
    out.sort(key=lambda o: o["created"])
    return out


APPTS = [390, 450, 510, 570, 660, 750, 840, 930, 1020]


def day_inbound(seed: int, day: date, wants: list[tuple], limit_pallets: int = 26) -> list[dict]:
    """Deliveries of one day from ``wants``: (sku row, pallets), grouped by supplier onto trucks with an appointment."""
    r = random.Random(f"in-{seed}-{day.isoformat()}")
    mid = datetime(day.year, day.month, day.day)
    by: dict[tuple, list] = {}
    for s, n in wants:
        by.setdefault((s.supplier, s.zone), []).append((s, n))
    trucks = []
    for (sup, zone), items in sorted(by.items()):
        cur, load = [], 0
        for s, n in items:
            while n > 0:
                k = min(n, limit_pallets - load)
                cur.append((s, k))
                load, n = load + k, n - k
                if load >= limit_pallets:
                    trucks.append((sup, zone, cur))
                    cur, load = [], 0
        if cur:
            trucks.append((sup, zone, cur))
    r.shuffle(trucks)
    out = []
    for i, (sup, zone, items) in enumerate(trucks):
        appt = mid + timedelta(minutes=APPTS[i % len(APPTS)] + 15 * (i // len(APPTS)))
        slip = r.gauss(-4, 14) if r.random() < 0.86 else r.uniform(40, 150)  # most are close to their time, some are very late
        lines = []
        for s, k in items:
            exp = (day + timedelta(days=int(s.shelf_days * r.uniform(0.85, 1.0)))).isoformat() if s.shelf_days else None
            lines.append({"sku_id": s.id, "qty": k * s.per_pallet, "pallets": k, "lot": f"L{day.strftime('%y%m%d')}{r.randint(10, 99)}", "expiry": exp})
        out.append({"supplier": sup, "appt": appt, "arrives": max(mid, appt + timedelta(minutes=slip)), "lines": lines, "pallets": sum(k for _, k in items), "chilled": zone == "chilled"})
    return out


def past_days(seed: int, start: date, n: int = 14) -> list[dict]:
    """Results of the two weeks before the sample starts, so the reports have something to compare with. Shaped after days this
    warehouse really runs: busier at the start of the week, and a little better every day as the crew learns the new system."""
    r = random.Random(f"past-{seed}")
    share = {"case": (0.38, 60), "each": (0.21, 88), "replen": (0.09, 160), "pack": (0.18, 88), "receive": (0.04, 20), "putaway": (0.03, 100), "load": (0.035, 78), "pallet": (0.025, 80), "count": (0.01, 14)}
    out = []
    for i in range(n, 0, -1):
        day = start - timedelta(days=i)
        wd = (1.1, 1.0, 1.0, 1.05, 1.1, 0.8, 0.65)[day.weekday()] * r.uniform(0.95, 1.05)
        slow = 1 + 0.012 * i + r.uniform(-0.03, 0.03)
        shipped = round(690 * wd)
        lines, hours = round(3000 * wd), 68 * wd * slow
        missed, short = round(shipped * (0.004 + 0.0012 * i) * r.uniform(0.5, 1.5)), round(shipped * 0.021 * r.uniform(0.6, 1.4))
        cost = hours / 0.88 * 27
        kinds = {k: {"tasks": round(t * wd), "units": 0, "lines": 0, "hours": round(hours * s, 1), "std_hours": round(hours * s / slow, 1), "feet": 0, "empty_ft": 0} for k, (s, t) in share.items()}
        out.append({"day": day, "data": {"shipped": shipped, "on_time": shipped - missed, "full": shipped - short, "perfect": shipped - min(shipped, missed + short), "lines": lines, "hours": round(hours, 1), "labor_cost": round(cost),
                                         "cost_order": round(cost / shipped, 2), "lines_hour": round(lines / (hours * 0.61), 1), "dock_pallets": round(100 * wd), "kinds": kinds}})
    return out
