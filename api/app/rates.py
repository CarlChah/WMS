"""What a client can be charged for, in one list: the price screen, the upload, the daily record and the invoice all read it."""
from __future__ import annotations

import math
from typing import NamedTuple


class Rate(NamedTuple):
    key: str
    label: str
    unit: str
    group: str
    example: float  # a starting point for a price list, inside the ranges fulfillment companies publish; not advice
    help: str
    monthly: bool = False  # priced for a month, counted every night


RATES = [
    Rate("store_pallet", "Pallet storage", "pallet", "Storage, a month", 18, "Every pallet location their goods are in at midnight, pick locations included.", True),
    Rate("store_chilled", "Chilled pallet storage", "pallet", "Storage, a month", 24, "Empty: the same as other pallets.", True),
    Rate("store_shelf", "Shelf storage", "shelf location", "Storage, a month", 4, "Every shelf location for single pieces.", True),
    Rate("store_cuft", "Storage by volume", "cubic foot", "Storage, a month", 0, "Use this instead of the prices for pallets and shelves, not on top of them.", True),
    Rate("in_truck", "Delivery received", "delivery", "Receiving", 0, "Once for every truck that brings their goods."),
    Rate("in_pallet", "Pallet received", "pallet", "Receiving", 25, "Unloading, checking and putting away."),
    Rate("return_unit", "Return handled", "unit", "Receiving", 2, "Every unit a customer sends back."),
    Rate("order", "Order shipped", "order", "Orders", 2.5, "Once for every order with their goods, when it leaves."),
    Rate("line", "Order line", "line", "Orders", 0, "Once for every different product on an order."),
    Rate("case", "Case picked", "case", "Orders", 0.65, ""),
    Rate("piece", "Piece picked", "piece", "Orders", 0.6, ""),
    Rate("pallet_out", "Full pallet picked", "pallet", "Orders", 12, "A whole pallet taken from storage. Its cases are not charged one by one."),
    Rate("box", "Box packed", "box", "Orders", 1.1, "The box and what goes in it."),
    Rate("ship_pallet", "Pallet shipped", "pallet", "Orders", 8, "Wrapping and loading a pallet."),
    Rate("kit", "Kit put together", "kit", "Orders", 1.5, ""),
    Rate("account", "Account fee", "month", "Account", 250, "Fixed, every month.", True),
    Rate("minimum", "Monthly minimum", "month", "Account", 500, "When a month's work comes to less, the invoice is raised to this.", True),
]
BY_KEY = {r.key: r for r in RATES}


def spec() -> list[dict]:
    return [r._asdict() for r in RATES]


def clean(d) -> dict[str, float]:
    """A price list with only known, sensible prices; what is not charged is left out."""
    if not isinstance(d, dict):
        raise ValueError("The prices are not complete.")
    out = {}
    for k, v in d.items():
        if k not in BY_KEY:
            raise ValueError(f"There is no price called {k}.")
        if v in (None, ""):
            continue
        try:
            x = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"{BY_KEY[k].label}: {str(v)[:30]} is not a number.") from None
        if not math.isfinite(x) or not 0 <= x <= 1e6:
            raise ValueError(f"{BY_KEY[k].label} must be 0 or more.")
        if x:
            out[k] = round(x, 4)
    return out
