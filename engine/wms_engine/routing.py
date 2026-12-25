"""The order in which one trip visits its stops.

Four policies, as used on real floors:

    sshape   walk every aisle with a pick from end to end, changing direction each time
    return   go into each aisle and come back out the same end
    gap      skip the widest stretch without a pick (largest gap)
    best     the shortest path found: the best mix of walking through and turning back, then improved
             by reversing and moving stretches of the path (2-opt and Or-opt)

``feet`` is a fast estimate used while orders are grouped into trips. It is the exact shortest path among those that
either walk through an aisle or turn back in it, found by dynamic programming over the aisles (Ratliff and Rosenthal's
idea, reduced to two states). Ported from Pre-Slot's router and the Warehouse Simulator's ``routeStops``.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

from .layout import Layout, Pt

POLICIES = {"best": "Shortest path", "sshape": "S-shape", "return": "Return", "gap": "Largest gap"}


def feet(lay: Layout, stops: Iterable[Pt], start: Pt, end: Pt) -> float:
    """Shortest walk that leaves ``start``, visits all stops and ends at ``end``, by aisle dynamic programming."""
    lo: dict[int, float] = {}
    hi: dict[int, float] = {}
    for p in stops:
        a = p[2]
        y = p[1]
        if a not in lo:
            lo[a] = hi[a] = y
        elif y < lo[a]:
            lo[a] = y
        elif y > hi[a]:
            hi[a] = y
    if not lo:
        return lay.dist(start, end)
    F, B, xs = lay.front, lay.back, lay.xs
    through = B - F
    best = math.inf
    order = sorted(lo, key=xs.__getitem__)
    for seq in (order, order[::-1]) if len(order) > 1 else (order,):
        front, back, x = 0.0, math.inf, start.x
        for a in seq:
            side = abs(xs[a] - x)
            x = xs[a]
            f, b = front + side, back + side
            front = min(f + 2 * (hi[a] - F), b + through)
            back = min(b + 2 * (B - lo[a]), f + through)
        v = front + abs(x - end.x)
        if v < best:
            best = v
    return best + abs(start.y - F) + abs(end.y - F)


def _by_aisle(stops: Sequence[Pt]) -> dict[int, list[int]]:
    out: dict[int, list[int]] = {}
    for i, p in enumerate(stops):
        out.setdefault(p.aisle, []).append(i)
    for a in out:
        out[a].sort(key=lambda i: stops[i].y)
    return out


def _dp_sequence(lay: Layout, stops: Sequence[Pt], start: Pt, end: Pt) -> list[int]:
    by = _by_aisle(stops)
    order = sorted(by, key=lay.xs.__getitem__)
    F, B = lay.front, lay.back
    best: tuple[float, list[int]] | None = None
    for seq in (order, order[::-1]):
        front, back, x = 0.0, math.inf, start.x
        trace = []
        for a in seq:
            lo, hi = stops[by[a][0]].y, stops[by[a][-1]].y
            side = abs(lay.xs[a] - x)
            x = lay.xs[a]
            f, b = front + side, back + side
            fr, ft, br, bt = f + 2 * (hi - F), b + (B - F), b + 2 * (B - lo), f + (B - F)
            trace.append((fr <= ft, br < bt))  # was this end reached by turning back?
            front, back = min(fr, ft), min(br, bt)
        total = front + abs(x - end.x)
        # read the decisions backwards from the front cross-aisle
        at_front, legs = True, []
        for (f_turn, b_turn) in reversed(trace):
            turn = f_turn if at_front else b_turn
            came_from_front = at_front if turn else not at_front
            legs.append(came_from_front)
            at_front = came_from_front
        legs.reverse()
        out: list[int] = []
        for a, up in zip(seq, legs):
            out += by[a] if up else by[a][::-1]
        if best is None or total < best[0]:
            best = (total, out)
    return best[1] if best else []


def _fixed(lay: Layout, stops: Sequence[Pt], policy: str, start: Pt, end: Pt) -> tuple[list[int], float]:
    """A fixed policy's sequence and the feet it takes, including walking aisles to the end when the rule says so."""
    by = _by_aisle(stops)
    A = sorted(by, key=lay.xs.__getitem__)
    X = lay.xs
    if abs(start.x - X[A[0]]) + abs(X[A[-1]] - end.x) > abs(start.x - X[A[-1]]) + abs(X[A[0]] - end.x) + 1:
        A.reverse()
    F, B = lay.front, lay.back
    path: list[tuple[float, float, int, int]] = []  # x, y, aisle, stop index or -1 for a turning point

    def turn(a: int, rear: bool) -> None:
        path.append((X[a], B if rear else F, a, -1))

    def go(a: int, idx: list[int]) -> None:
        path.extend((X[a], stops[i].y, a, i) for i in idx)

    if policy == "gap" and len(A) > 2:
        def split(a: int) -> tuple[list[int], list[int]]:
            ys = [F, *(stops[i].y for i in by[a]), B]
            k = max(range(len(ys) - 1), key=lambda j: ys[j + 1] - ys[j])
            return by[a][:k], by[a][k:][::-1]

        turn(A[0], False), go(A[0], by[A[0]]), turn(A[0], True)
        for a in A[1:-1]:
            rear = split(a)[1]
            if rear:
                turn(a, True), go(a, rear), turn(a, True)
        last = A[-1]
        turn(last, True), go(last, by[last][::-1]), turn(last, False)
        for a in reversed(A[1:-1]):
            fr = split(a)[0]
            if fr:
                turn(a, False), go(a, fr), turn(a, False)
    elif policy == "sshape":
        for i, a in enumerate(A):
            up = i % 2 == 0
            turn(a, not up), go(a, by[a] if up else by[a][::-1])
            turn(a, up and i < len(A) - 1)
    else:  # return
        for a in A:
            turn(a, False), go(a, by[a]), turn(a, False)
    ft, x, y = 0.0, start.x, start.y
    for (px, py, _a, _i) in path:
        ft += abs(px - x) + abs(py - y)
        x, y = px, py
    ft += abs(end.x - x) + abs(end.y - y)
    return [i for *_xy, i in path if i >= 0], ft


def _improve(lay: Layout, stops: Sequence[Pt], seq: list[int], start: Pt, end: Pt, rounds: int = 12) -> tuple[list[int], float]:
    P = [start, *(stops[i] for i in seq), end]
    n = len(P)
    dist = lay.dist
    D = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            D[i][j] = D[j][i] = dist(P[i], P[j])
    T = list(range(n))
    better, guard = n > 3, 0
    while better and guard < rounds:
        better, guard = False, guard + 1
        for i in range(1, n - 2):
            for j in range(i + 1, n - 1):
                a, b, c, d = T[i - 1], T[i], T[j], T[j + 1]
                if D[a][c] + D[b][d] < D[a][b] + D[c][d] - 0.01:
                    T[i:j + 1] = T[i:j + 1][::-1]
                    better = True
        for size in (1, 2, 3):
            i = 1
            while i + size < n:
                a, b, c, d = T[i - 1], T[i], T[i + size - 1], T[i + size]
                gain = D[a][b] + D[c][d] - D[a][d]
                if gain > 0.01:
                    bk, bg = -1, 0.01
                    for k in range(n - 1):
                        if i - 1 <= k < i + size:
                            continue
                        u, v = T[k], T[k + 1]
                        g = gain - (D[u][b] + D[c][v] - D[u][v])
                        if g > bg:
                            bk, bg = k, g
                    if bk >= 0:
                        seg = T[i:i + size]
                        del T[i:i + size]
                        at = bk + 1 if bk < i else bk + 1 - size
                        T[at:at] = seg
                        better = True
                i += 1
    ft = sum(D[T[i - 1]][T[i]] for i in range(1, n))
    return [seq[i - 1] for i in T[1:-1]], ft


def route(lay: Layout, stops: Sequence[Pt], start: Pt | None = None, end: Pt | None = None, policy: str = "best") -> tuple[list[int], float]:
    """The visiting order (indexes into ``stops``) and the feet walked."""
    start = start or lay.home
    end = end or start
    if not stops:
        return [], lay.dist(start, end)
    if policy != "best":
        return _fixed(lay, stops, policy, start, end)
    first = _dp_sequence(lay, stops, start, end)
    best = _improve(lay, stops, first, start, end)
    if len(stops) > 3:
        other = _improve(lay, stops, _fixed(lay, stops, "gap", start, end)[0], start, end)
        if other[1] < best[1] - 0.01:
            best = other
    return best
