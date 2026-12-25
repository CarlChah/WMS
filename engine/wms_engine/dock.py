"""Which truck goes to which door, and when.

Trucks are taken in the order that costs least to keep waiting: one that carries stock an order is short of goes before
one that does not, and one that has waited long goes before one that just arrived. Each gets the door where it
finishes first after counting the drive from that door to where its pallets will be stored. A swap search then trades
places between pairs of trucks while that lowers the total.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Truck:
    id: int
    ready: float  # at the gate, seconds
    seconds: float  # to unload
    goal_x: float  # middle of the area its pallets go to
    pallets: int = 0
    weight: float = 1.0  # how much an hour of waiting costs, relative
    door: int | None = None  # already at a door
    chilled: bool = False


@dataclass
class Door:
    id: int
    x: float
    free: float
    chilled: bool = False


@dataclass
class Berth:
    truck: int
    door: int
    start: float
    end: float
    wait: float


FT_COST = 0.5  # seconds of delay that a foot of extra drive per pallet counts for


def _cost(order: list[Truck], doors: list[Door], now: float, turn: float) -> tuple[float, list[Berth]]:
    free = {d.id: max(now, d.free) for d in doors}
    total, out = 0.0, []
    for t in order:
        best = None
        for d in doors:
            if t.door is not None and d.id != t.door:
                continue
            if t.chilled and not d.chilled and any(q.chilled for q in doors):
                continue
            s = max(free[d.id], t.ready)
            c = (s - t.ready) * t.weight + abs(d.x - t.goal_x) * t.pallets * FT_COST + (0 if t.chilled or not d.chilled else 240)
            if best is None or c < best[0]:
                best = (c, d, s)
        if best is None:
            continue
        c, d, s = best
        free[d.id] = s + t.seconds + turn
        total += c
        out.append(Berth(t.id, d.id, s, s + t.seconds, max(0.0, s - t.ready)))
    return total, out


def assign(trucks: list[Truck], doors: list[Door], now: float, turn: float = 600.0) -> list[Berth]:
    order = sorted(trucks, key=lambda t: (t.door is None, t.ready - 1800 * (t.weight - 1), t.id))
    if not doors:
        return []
    best, plan = _cost(order, doors, now, turn)
    better = True
    rounds = 0
    while better and rounds < 6:
        better, rounds = False, rounds + 1
        for i in range(len(order)):
            for j in range(i + 1, min(len(order), i + 6)):
                if order[i].door is not None or order[j].door is not None:
                    continue
                order[i], order[j] = order[j], order[i]
                c, p = _cost(order, doors, now, turn)
                if c < best - 1e-6:
                    best, plan, better = c, p, True
                else:
                    order[i], order[j] = order[j], order[i]
    return plan
