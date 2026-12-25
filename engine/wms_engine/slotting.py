"""Which product sits in which pick location.

A plan is judged by the seconds of work a day it causes, on the trips real orders make (the measure Pre-Slot uses):

    walk     the length of every trip, by the same routing the pickers use
    reach    extra time for picks outside easy reach, doubled for heavy products
    refill   trips to restock the location, from how much of the product fits in it

Starting from where everything is today, the search tries giving a product another location, swapping with whatever is
there, and takes the move that saves the most work after paying for the move itself. The result is a ranked list, so a
site can do the best twenty tonight and stop. Rules on temperature, weight, size and hazardous goods are never broken.
"""
from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field

from .layout import Layout, Pt
from .routing import feet
from .standards import reach_s


@dataclass(frozen=True)
class Face:
    id: int
    pt: Pt
    height_in: float
    zone: str
    kind: str  # case | each
    max_lb: float  # one unit
    hazmat: bool = False


@dataclass
class Item:
    id: int
    kind: str
    lines: float  # order lines a day
    units: float  # units a day
    lb: float
    zone: str = "ambient"
    hazmat: bool = False
    capacity: float = 100.0  # units that fit in a pick location
    name: str = ""


@dataclass
class Move:
    item: int
    frm: int
    to: int
    swap: int | None  # the product that goes the other way
    saves_s: float  # seconds a day
    minutes: float  # to carry out
    payback_days: float
    parts: dict = field(default_factory=dict)


@dataclass
class SlotPlan:
    moves: list[Move]
    before_s: float
    after_s: float
    walk_before_ft: float
    walk_after_ft: float
    assignment: dict[int, int]
    days: float
    seconds: float


def fits(i: Item, f: Face) -> bool:
    return i.kind == f.kind and i.zone == f.zone and i.hazmat == f.hazmat and i.lb <= f.max_lb


def optimize(items: list[Item], faces: list[Face], at: dict[int, int], trips: list[list[int]], days: float, lay: Layout, std: dict,
             refill_min: dict[str, float] | None = None, move_min: dict[str, float] | None = None, horizon_days: float = 60.0,
             max_moves: int = 60, budget_s: float = 2.0, seed: int = 7) -> SlotPlan:
    """``at``: product -> location today. ``trips``: products on each past pick trip, over ``days`` days."""
    refill_min = refill_min or {"case": 3.0, "each": 1.6}
    move_min = move_min or {"case": 9.0, "each": 5.0}
    t0 = time.monotonic()
    by_item = {i.id: i for i in items}
    face = {f.id: f for f in faces}
    where = {k: v for k, v in at.items() if k in by_item and v in face}
    holder = {v: k for k, v in where.items()}
    trips = [[k for k in dict.fromkeys(t) if k in where] for t in trips]
    trips = [t for t in trips if t]
    of: dict[int, list[int]] = {}
    for n, t in enumerate(trips):
        for k in t:
            of.setdefault(k, []).append(n)
    fps = {"case": std["jack_fps"], "each": std["walk_fps"]}
    home = lay.home
    days = max(1.0, days)

    def trip_ft(n: int, over: dict[int, int] | None = None) -> float:
        over = over or {}
        return feet(lay, (face[over.get(k, where[k])].pt for k in trips[n]), home, home)

    walk = [trip_ft(n) for n in range(len(trips))]

    def own(i: Item, f: Face) -> float:
        r = reach_s(std, f.height_in) * i.lines * (2.0 if i.lb >= 35 else 1.0)
        return r + i.units / max(1.0, i.capacity) * refill_min[i.kind] * 60.0

    def near(f: Face) -> float:
        return abs(f.pt.x - home.x) + abs(f.pt.y - lay.front)

    def delta(a: int, to: int) -> tuple[float, float, dict[int, float]]:
        """Seconds a day saved (positive is better), feet saved a day, and the new length of every trip touched."""
        frm, b = where[a], holder.get(to)
        over = {a: to}
        touched = set(of.get(a, ()))
        if b is not None:
            over[b] = frm
            touched ^= set(of.get(b, ()))  # a trip with both of them stays the same length
        new, ft = {}, 0.0
        for n in touched:
            v = trip_ft(n, over)
            new[n] = v
            ft += walk[n] - v
        ft /= days
        ia = by_item[a]
        s = ft / fps[ia.kind] + own(ia, face[frm]) - own(ia, face[to])
        if b is not None:
            ib = by_item[b]
            s += own(ib, face[to]) - own(ib, face[frm])
        return s, ft, new

    def total() -> float:
        return sum(own(by_item[k], face[v]) for k, v in where.items()) + sum(
            walk[n] / fps[by_item[trips[n][0]].kind] for n in range(len(trips))) / days

    before, ft_before = total(), sum(walk) / days
    rnd = random.Random(seed)
    options: dict[tuple, list[Face]] = {}

    def places(i: Item) -> list[Face]:
        k = (i.kind, i.zone, i.hazmat, i.lb > 30)
        if k not in options:
            options[k] = sorted((f for f in faces if fits(i, f)), key=lambda f: near(f) + 40 * reach_s(std, f.height_in))
        return options[k]

    moves: list[Move] = []
    movable = sorted((k for k in where if by_item[k].lines > 0), key=lambda k: -by_item[k].lines)
    moved: set[int] = set()
    while len(moves) < max_moves and time.monotonic() - t0 < budget_s and movable:
        best = None
        # fast movers that sit far away are looked at first, each with the good places near the start and a few at random
        pool = sorted((k for k in movable if k not in moved), key=lambda k: -by_item[k].lines * (near(face[where[k]]) + 20 * reach_s(std, face[where[k]].height_in)))
        for k in pool[:14]:
            spots = places(by_item[k])
            here = near(face[where[k]])
            cand = [f for f in spots[:60] if near(f) < here or f.height_in != face[where[k]].height_in]
            cand = cand[:10] + (rnd.sample(cand[10:], min(4, len(cand) - 10)) if len(cand) > 10 else [])
            for f in cand:
                b = holder.get(f.id)
                if f.id == where[k] or b in moved or (b is not None and not fits(by_item[b], face[where[k]])):
                    continue
                s, ft, new = delta(k, f.id)
                mins = move_min[by_item[k].kind] * (2 if b is not None else 1)
                net = s - mins * 60.0 / horizon_days
                if net > 0 and (best is None or net > best[0]):
                    best = (net, s, ft, new, k, f.id, b, mins)
            if time.monotonic() - t0 > budget_s:
                break
        if best is None:
            break
        _net, s, ft, new, k, to, b, mins = best
        frm = where[k]
        where[k], holder[to] = to, k
        if b is not None:
            where[b], holder[frm] = frm, b
            moved.add(b)
        else:
            holder.pop(frm, None)
        moved.add(k)
        for n, v in new.items():
            walk[n] = v
        moves.append(Move(k, frm, to, b, round(s, 1), mins, round(mins * 60.0 / s, 1) if s > 0 else math.inf, {"walk_ft": round(ft)}))
    moves.sort(key=lambda m: m.payback_days)
    return SlotPlan(moves, before, total(), ft_before, sum(walk) / days, dict(where), days, time.monotonic() - t0)


def best_faces(item: Item, faces: list[Face], taken: set[int], lay: Layout, std: dict, partners: list[Pt] | None = None, keep: int = 3) -> list[tuple[int, float, list[str]]]:
    """Free pick locations for a product that has none yet, best first: (location, cost in seconds a day, reasons)."""
    out = []
    kind_fps = std["jack_fps"] if item.kind == "case" else std["walk_fps"]
    for f in faces:
        if f.id in taken or not fits(item, f):
            continue
        ft = lay.dist(lay.home, f.pt)
        s = item.lines * (0.35 * ft / kind_fps + reach_s(std, f.height_in) * (2 if item.lb >= 35 else 1))
        why = [f"{ft:.0f} ft from where trips start"]
        if partners:
            d = sum(lay.dist(f.pt, p) for p in partners) / len(partners)
            s += item.lines * 0.15 * d / kind_fps
            why.append(f"{d:.0f} ft from the products it is ordered with")
        why.append("within easy reach" if reach_s(std, f.height_in) == 0 else "needs a bend or a stretch")
        out.append((f.id, round(s, 1), why))
    return sorted(out, key=lambda t: t[1])[:keep]
