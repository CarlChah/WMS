"""Which orders share a pick trip.

    single   one order a trip
    batch    orders that are close together in the building and in time share a cart or a pallet jack
    zone     every picker keeps to a few aisles; parts of an order meet again at packing, which costs a hand-over

``batch`` builds each trip around the most urgent order that is left, adds the order that costs the least extra walking
while the trip has room, then moves single orders between trips as long as the total walk gets shorter. An order may
only join a trip when that trip still makes its own cut-off.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .layout import Layout, Pt
from .routing import feet, route

METHODS = {"single": "One order a trip", "batch": "Batch (cluster) picking", "zone": "Zone picking"}
PASS_S = 14.0  # handing a tote to the next zone, from Pre-Slot


@dataclass
class Stop:
    pt: Pt
    key: int  # the order line
    loc: int
    seconds: float  # handling at the stop, without walking
    cube: float = 0.0
    lb: float = 0.0


@dataclass
class Job:
    """The part of one order that is picked in one way."""

    order: int
    stops: list[Stop]
    due: float  # when picking has to be finished, seconds
    priority: int = 1
    totes: int = 1

    @property
    def cube(self) -> float:
        return sum(s.cube for s in self.stops)

    @property
    def lb(self) -> float:
        return sum(s.lb for s in self.stops)


@dataclass
class Trip:
    jobs: list[Job]
    stops: list[Stop] = field(default_factory=list)  # in walking order
    feet: float = 0.0
    seconds: float = 0.0
    due: float = math.inf
    zone: int = 0

    @property
    def orders(self) -> list[int]:
        return list(dict.fromkeys(j.order for j in self.jobs))

    @property
    def priority(self) -> int:
        return max((j.priority for j in self.jobs), default=1)


@dataclass(frozen=True)
class Cart:
    totes: int = 12  # orders a trip can carry
    cube: float = 40.0  # cubic feet
    lb: float = 500.0
    start_s: float = 60.0
    end_s: float = 0.0
    fps: float = 4.0


def _split(lay: Layout, job: Job, cart: Cart) -> list[Job]:
    """An order that is too big for one trip becomes several, cut along the walk so each part stays in one area."""
    if job.cube <= cart.cube and job.lb <= cart.lb:
        return [job]
    order, _ = route(lay, [s.pt for s in job.stops])
    parts, cur, cube, lb = [], [], 0.0, 0.0
    for i in order:
        s = job.stops[i]
        if cur and (cube + s.cube > cart.cube or lb + s.lb > cart.lb):
            parts.append(cur)
            cur, cube, lb = [], 0.0, 0.0
        cur.append(s)
        cube += s.cube
        lb += s.lb
    parts.append(cur)
    return [Job(job.order, p, job.due, job.priority, job.totes) for p in parts]


def _close(lay: Layout, jobs: list[Job], cart: Cart, policy: str, zone: int, start: Pt, end: Pt) -> Trip:
    stops = [s for j in jobs for s in j.stops]
    seq, ft = route(lay, [s.pt for s in stops], start, end, policy)
    work = sum(s.seconds for s in stops) + cart.start_s + cart.end_s
    return Trip(jobs, [stops[i] for i in seq], ft, work + ft / cart.fps, min(j.due for j in jobs), zone)


def _ends(pts) -> list[Pt]:
    """Only the first and the last stop in every aisle: the length of a walk depends on nothing else."""
    lo: dict[int, Pt] = {}
    hi: dict[int, Pt] = {}
    for p in pts:
        a = p.aisle
        if a not in lo or p.y < lo[a].y:
            lo[a] = p
        if a not in hi or p.y > hi[a].y:
            hi[a] = p
    return [*lo.values(), *(p for a, p in hi.items() if p is not lo[a])]


def _group(lay: Layout, jobs: list[Job], cart: Cart, now: float, start: Pt, end: Pt, spread_s: float) -> list[list[Job]]:
    left = sorted(jobs, key=lambda j: (j.due, -j.priority, j.order))
    groups: list[list[Job]] = []

    slim = {id(j): _ends(s.pt for s in j.stops) for j in jobs}
    alone = {k: feet(lay, v, start, end) for k, v in slim.items()}

    def cost(js: list[Job]) -> float:
        return feet(lay, [p for j in js for p in slim[id(j)]], start, end)

    while left:
        seed = left.pop(0)
        group, cube, lb, totes = [seed], seed.cube, seed.lb, seed.totes
        walk = cost(group)
        work = sum(s.seconds for s in seed.stops) + cart.start_s
        while totes < cart.totes and left:
            here = _ends(p for j in group for p in slim[id(j)])
            best, gain = -1, 1e-6
            tightest = min(j.due for j in group)
            for i, j in enumerate(left):
                if j.due - seed.due > spread_s:
                    break
                if totes + j.totes > cart.totes or cube + j.cube > cart.cube or lb + j.lb > cart.lb:
                    continue
                more = sum(s.seconds for s in j.stops)
                w = feet(lay, here + slim[id(j)], start, end)
                # the trip as a whole must still be done before its most urgent order is due (if it can be at all)
                if now + work + more + w / cart.fps > tightest and now + work + walk / cart.fps <= tightest:
                    continue
                saved = alone[id(j)] + cart.start_s * cart.fps - (w - walk)
                if saved > gain:
                    best, gain = i, saved
            if best < 0:
                break
            j = left.pop(best)
            group.append(j)
            cube, lb, totes = cube + j.cube, lb + j.lb, totes + j.totes
            work += sum(s.seconds for s in j.stops)
            walk = cost(group)
        groups.append(group)

    # move single orders to a trip where they cost less walking
    costs = [cost(g) for g in groups]
    ends = [_ends(p for j in g for p in slim[id(j)]) for g in groups]
    for _ in range(2):
        moved = False
        for a in range(len(groups)):
            for j in list(groups[a]):
                if len(groups[a]) == 1 and len(j.stops) > 6:
                    continue
                rest = [k for k in groups[a] if k is not j]
                off = costs[a] - (cost(rest) if rest else -cart.start_s * cart.fps)
                bb, bg = -1, 1.0
                for b in range(len(groups)):
                    g = groups[b]
                    if b == a or not g or abs(g[0].due - j.due) > spread_s or sum(k.totes for k in g) + j.totes > cart.totes:
                        continue
                    if sum(k.cube for k in g) + j.cube > cart.cube or sum(k.lb for k in g) + j.lb > cart.lb:
                        continue
                    d = off - (feet(lay, ends[b] + slim[id(j)], start, end) - costs[b])
                    if d > bg:
                        bb, bg = b, d
                if bb >= 0:
                    groups[a] = rest
                    groups[bb] = [*groups[bb], j]
                    costs[a] = cost(rest) if rest else 0.0
                    costs[bb] = cost(groups[bb])
                    for i in (a, bb):
                        ends[i] = _ends(p for k in groups[i] for p in slim[id(k)])
                    moved = True
                    if not rest:
                        break
        if not moved:
            break
    return [g for g in groups if g]


def build(lay: Layout, jobs: list[Job], cart: Cart, now: float = 0.0, method: str = "batch", policy: str = "best", zones: int = 3,
          start: Pt | None = None, end: Pt | None = None, spread_s: float = 5400.0) -> list[Trip]:
    """Group the jobs into trips and route each one. ``spread_s``: how far apart the due times in one trip may be."""
    start = start or lay.home
    end = end or start
    jobs = [p for j in jobs if j.stops for p in _split(lay, j, cart)]
    if not jobs:
        return []
    if method == "single":
        return [_close(lay, [j], cart, policy, 0, start, end) for j in jobs]
    if method == "zone":
        aisles = sorted({s.pt.aisle for j in jobs for s in j.stops}, key=lay.xs.__getitem__)
        load = {a: 0.0 for a in aisles}
        for j in jobs:
            for s in j.stops:
                load[s.pt.aisle] += s.seconds
        # cut the aisles into zones with about the same work
        want, zone_of, z, acc = sum(load.values()) / max(1, zones), {}, 0, 0.0
        for a in aisles:
            if acc + load[a] / 2 > want * (z + 1) and z < zones - 1:
                z += 1
            zone_of[a] = z
            acc += load[a]
        trips = []
        for k in range(z + 1):
            part = []
            for j in jobs:
                mine = [s for s in j.stops if zone_of[s.pt.aisle] == k]
                if mine:
                    part.append(Job(j.order, mine, j.due, j.priority, j.totes))
            for g in _group(lay, part, cart, now, start, end, spread_s):
                t = _close(lay, g, cart, policy, k + 1, start, end)
                t.seconds += PASS_S * len(g)
                trips.append(t)
        return trips
    return [_close(lay, g, cart, policy, 0, start, end) for g in _group(lay, jobs, cart, now, start, end, spread_s)]


def reroute(lay: Layout, trips: list[Trip], cart: Cart, policy: str, start: Pt, end: Pt) -> list[Trip]:
    """The same trips walked by another policy."""
    return [_close(lay, t.jobs, cart, policy, t.zone, start, end) for t in trips]


def insert_cost(lay: Layout, remaining: list[Pt], job: Job, at: Pt, end: Pt, fps: float) -> tuple[list[int], float]:
    """Add an order to a trip that is already under way: the new order of its remaining stops and the extra seconds."""
    old = route(lay, remaining, at, end)[1]
    seq, new = route(lay, [*remaining, *(s.pt for s in job.stops)], at, end)
    return seq, max(0.0, new - old) / fps + sum(s.seconds for s in job.stops)
