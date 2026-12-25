"""Where a received pallet goes.

Every location that can take the pallet is given a cost in dollars and the cheapest one wins:

    putting it away   travel from the dock and the lift, once
    getting it back   the later trip from there to the pick location (or to the dock for products that ship by the
                      pallet), which matters more the sooner the pallet will be needed
    fit               a pallet that fills the space it takes is better than a short one in a tall opening
    good space        a slow product pays for sitting in a spot that a fast one could use

Two answers skip storage altogether: a pallet that an order is waiting for goes across the dock to its truck, and a
pallet whose pick location is running dry goes straight there.
"""
from __future__ import annotations

from dataclasses import dataclass

from .layout import Layout, Pt
from .standards import pallet_move_s


@dataclass(frozen=True)
class Spot:
    id: int
    pt: Pt
    height_in: float  # floor to beam
    zone: str  # ambient | chilled
    max_lb: float
    clear_in: float  # room between the beams
    hazmat: bool = False
    level: int = 1
    kind: str = "reserve"


@dataclass
class Load:
    sku: int
    lb: float
    height_in: float
    zone: str = "ambient"
    hazmat: bool = False
    days_until_needed: float = 7.0  # how long the stock ahead of it lasts
    rank: float = 0.5  # 0 = fastest mover, 1 = slowest


@dataclass
class Choice:
    spot: int
    dollars: float
    put_ft: float
    get_ft: float
    reasons: list[str]


def allowed(load: Load, spot: Spot) -> str | None:
    """Why the pallet may not go there, or None when it may."""
    if spot.zone != load.zone:
        return "wrong temperature zone"
    if load.hazmat != spot.hazmat:
        return "hazardous goods have their own bays"
    if load.lb > spot.max_lb:
        return "too heavy for the beam"
    if load.height_in > spot.clear_in:
        return "too tall for the opening"
    return None


def rank_spots(load: Load, spots: list[Spot], dock: Pt, face: Pt | None, lay: Layout, std: dict, wage_h: float = 27.0, keep: int = 5) -> list[Choice]:
    out = []
    goal = face or dock
    soon = 1.0 / (1.0 + max(0.0, load.days_until_needed) / 21.0)  # a move far in the future is worth less today
    wage_s = wage_h / 3600.0
    far = max(1.0, lay.dist(dock, Pt(max(lay.xs.values(), default=0), lay.back, max(lay.xs, key=lay.xs.get, default=0))))
    for s in spots:
        if allowed(load, s):
            continue
        put_ft, get_ft = lay.dist(dock, s.pt), lay.dist(s.pt, goal)
        put = pallet_move_s(std, put_ft, 0, s.height_in) * wage_s
        get = pallet_move_s(std, get_ft, s.height_in, 0) * wage_s * soon
        spare = max(0.0, s.clear_in - load.height_in) / 12.0 * 0.02
        near = 1.0 - min(1.0, put_ft / far)
        rent = 0.35 * near * load.rank
        out.append((put + get + spare + rent, put_ft, get_ft, s, rent))
    out.sort(key=lambda c: (c[0], c[3].id))
    res = []
    for total, put_ft, get_ft, s, rent in out[:keep]:
        why = [f"{put_ft:.0f} ft from the dock", f"{get_ft:.0f} ft to {'its pick location' if face else 'the dock when it ships'}"]
        if load.days_until_needed < 3:
            why.append(f"needed again in about {max(1, round(load.days_until_needed * 24))} hours, so close to where it is used")
        elif load.rank > 0.7:
            why.append("a slow mover, kept out of the best spots")
        if s.level == 1:
            why.append("on the floor, no lift needed")
        res.append(Choice(s.id, round(total, 3), round(put_ft), round(get_ft), why))
    return res
