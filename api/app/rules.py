"""Everything a company can tune, in one list: the settings screen, the upload's rules sheet and the planner all read it.

Each rule: key, standard value, group, label, help, and either (lowest, highest) or a tuple of choices.
"""
from __future__ import annotations

RULES: list[tuple] = [
    # -- how to pick
    ("pick_case", "batch", "How to pick", "Case picking", "How full cases are picked.", (("batch", "Batch: small orders share a pallet jack"), ("single", "One order a trip"), ("zone", "Zones: each picker keeps to a few aisles"), ("auto", "Let the planner choose each time"))),
    ("pick_each", "batch", "How to pick", "Piece picking", "How single pieces are picked.", (("batch", "Cluster: a cart carries many orders"), ("single", "One order a trip"), ("zone", "Zones: each picker keeps to a few aisles"), ("auto", "Let the planner choose each time"))),
    ("route", "best", "How to pick", "Walking route", "The path through the aisles.", (("best", "Shortest path"), ("sshape", "S-shape"), ("return", "Return"), ("gap", "Largest gap"))),
    ("case_orders", 4, "How to pick", "Orders on one case trip", "How many small orders may share one pallet jack.", (1, 8)),
    ("each_orders", 12, "How to pick", "Totes on one cart", "How many orders one cart carries.", (1, 40)),
    ("jack_pallets", 2, "How to pick", "Pallets on a pallet jack", "1, or 2 with a double-length jack.", (1, 3)),
    ("zones", 3, "How to pick", "Picking zones", "Used when zones are switched on.", (2, 6)),
    ("spread_min", 120, "How to pick", "Due times in one trip, minutes apart", "Orders whose trucks leave further apart than this are not mixed.", (15, 480)),
    # -- when to pick
    ("release", "stream", "When to pick", "Releasing work", "Streaming hands work to the floor bit by bit, so late orders can still join a trip. Waves release a block at a time.", (("stream", "Order streaming"), ("wave", "Waves"))),
    ("ahead_min", 20, "When to pick", "Release ahead, minutes", "How early a trip is handed to the floor before it should start. Shorter keeps more room to change the plan.", (5, 120)),
    ("wave_min", 120, "When to pick", "Wave length, minutes", "Used when waves are switched on.", (30, 480)),
    ("load_min", 45, "When to pick", "Time to wrap, stage and load, minutes", "Picking must finish this long before a truck leaves.", (10, 240)),
    ("auto_replan", True, "When to pick", "Re-plan by itself", "Work out the plan again whenever something changes: a new order, a late truck, someone going home.", None),
    ("replan_min", 10, "When to pick", "At most every, minutes", "The shortest time between two automatic re-plans.", (2, 120)),
    # -- what matters
    ("w_late", 1.0, "What matters", "Weight of being on time", "Above 1 spends more labor to catch every truck.", (0.1, 5)),
    ("w_walk", 1.0, "What matters", "Weight of empty walking", "Above 1 keeps people close to where they are.", (0, 5)),
    ("interleave", True, "What matters", "Task interleaving", "Give a lift driver the task closest to where the last one ended.", None),
    ("miss_1", 25.0, "What matters", "Cost of a missed truck, standard customer", "Dollars for each order that misses its truck.", (0, 5000)),
    ("miss_2", 60.0, "What matters", "Cost of a missed truck, preferred customer", "Dollars for each order that misses its truck.", (0, 5000)),
    ("miss_3", 150.0, "What matters", "Cost of a missed truck, key account", "Dollars for each order that misses its truck.", (0, 5000)),
    # -- people
    ("wage", 27.0, "People", "Labor cost, dollars an hour", "Pay and benefits.", (5, 200)),
    ("overtime", 1.5, "People", "Overtime pay, times the wage", "", (1, 3)),
    ("utilization", 88.0, "People", "Share of a shift spent working, %", "The rest is breaks, talks and waiting.", (50, 100)),
    ("lift_trucks", 6, "People", "Lift trucks", "The most people who can do lift truck work at once.", (1, 100)),
    # -- stock
    ("service", 98.0, "Stock", "Availability target, %", "How often stock should cover demand until the next delivery. Drives safety stock.", (80, 99.9)),
    ("counts_day", 14, "Stock", "Cycle counts a day", "Locations counted every day, the ones most likely to be wrong first.", (0, 500)),
    ("crossdock", True, "Stock", "Cross-docking", "Send a received pallet straight to its truck when an order is waiting for it.", None),
    # -- running it
    ("autopilot", True, "Running", "Autopilot", "Handle routine decisions without asking: counts, refills, overtime of up to an hour, holding a truck a few minutes.", None),
    ("surprises", True, "Running", "Surprises", "Let the simulation make things go wrong: missing stock, late trucks, people calling in sick.", None),
    ("sample_feed", True, "Running", "Sample orders", "Keep making up new orders and deliveries every day.", None),
]
BY_KEY = {r[0]: r for r in RULES}
DEFAULTS = {r[0]: r[1] for r in RULES}


def check(key: str, value):
    """The value in its right type, or ValueError in plain words."""
    r = BY_KEY.get(key)
    if r is None:
        raise ValueError(f"There is no setting called {key}.")
    _k, std, _g, label, _h, lim = r
    if isinstance(std, bool):
        if isinstance(value, bool):
            return value
        s = str(value).strip().lower()
        if s in ("yes", "true", "1", "on", "y"):
            return True
        if s in ("no", "false", "0", "off", "n"):
            return False
        raise ValueError(f"{label} is yes or no.")
    if isinstance(std, str):
        s = str(value).strip().lower()
        if s not in {c for c, _ in lim}:
            raise ValueError(f"{label} is one of: {', '.join(c for c, _ in lim)}.")
        return s
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} is a number.") from None
    if not lim[0] <= v <= lim[1]:
        raise ValueError(f"{label} is between {lim[0]} and {lim[1]}.")
    if isinstance(std, int):
        if v != int(v):
            raise ValueError(f"{label} is a whole number.")
        return int(v)
    return v


def spec(settings: dict | None = None) -> list[dict]:
    s = settings or {}
    out = []
    for k, std, group, label, help_, lim in RULES:
        kind = "bool" if isinstance(std, bool) else "choice" if isinstance(std, str) else "int" if isinstance(std, int) else "number"
        out.append({"key": k, "standard": std, "value": s.get(k, std), "group": group, "label": label, "help": help_, "kind": kind,
                    "choices": [{"value": c, "label": t} for c, t in lim] if kind == "choice" else None,
                    "min": lim[0] if lim and kind in ("int", "number") else None, "max": lim[1] if lim and kind in ("int", "number") else None})
    return out
