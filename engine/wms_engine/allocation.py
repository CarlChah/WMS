"""Which stock fills which order line.

Rules, in this order:

1. Stock on hold, damaged or with too little shelf life left for this customer is never used.
2. Orders are served by priority, then by the time their truck leaves, so the most urgent order gets scarce stock.
3. A quantity of whole pallets goes straight from reserve: one touch instead of hundreds. The rest comes from the
   product's pick location, which replenishment keeps filled.
4. Among pallets, the one that expires first goes first (FEFO); without a date, the one received first (FIFO).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class Pallet:
    id: int
    sku: int
    qty: int
    received: float = 0.0
    expiry: date | None = None
    face: bool = False  # it is in the product's pick location, not in reserve
    usable: bool = True


@dataclass
class Need:
    line: int
    order: int
    sku: int
    qty: int
    priority: int = 1
    due: float = 0.0
    min_expiry: date | None = None  # the customer refuses stock that expires before this day


@dataclass
class Fill:
    line: int
    order: int
    sku: int
    pallets: list[tuple[int, int]] = field(default_factory=list)  # (pallet id, qty) shipped whole from reserve
    face: int = 0  # units to pick from the pick location
    short: int = 0


FAR = date(9999, 1, 1)


def fefo(p: Pallet) -> tuple:
    return (p.expiry or FAR, p.received, p.id)


def allocate(needs: list[Need], stock: list[Pallet], per_pallet: dict[int, int], face_taken: dict[int, int] | None = None) -> list[Fill]:
    """``face_taken``: units already promised from each product's loose stock. Returns one Fill per need, in the order given."""
    by_sku: dict[int, list[Pallet]] = {}
    for p in stock:
        if p.usable and p.qty > 0:
            by_sku.setdefault(p.sku, []).append(p)
    for v in by_sku.values():
        v.sort(key=fefo)
    used: set[int] = set()
    loose_used: dict[int, int] = dict(face_taken or {})
    out: dict[int, Fill] = {}
    for n in sorted(needs, key=lambda n: (-n.priority, n.due, n.order, n.line)):
        f = Fill(n.line, n.order, n.sku)
        left = n.qty
        ok = [p for p in by_sku.get(n.sku, []) if p.id not in used and (n.min_expiry is None or p.expiry is None or p.expiry >= n.min_expiry)]
        full = per_pallet.get(n.sku, 0)
        free = sum(p.qty for p in ok) - loose_used.get(n.sku, 0)
        if full:
            for p in ok:
                if left < full or left < p.qty or free < p.qty:
                    break
                if p.face or p.qty < full:
                    continue
                f.pallets.append((p.id, p.qty))
                used.add(p.id)
                left -= p.qty
                free -= p.qty
        take = max(0, min(left, free))
        f.face = take
        loose_used[n.sku] = loose_used.get(n.sku, 0) + take
        f.short = left - take
        out[n.line] = f
    return [out[n.line] for n in needs]
