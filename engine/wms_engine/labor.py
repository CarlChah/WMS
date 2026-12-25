"""How many people each kind of work needs, hour by hour, and who should do what.

``backward`` spreads the hours of work over the day, as late as the due times allow. ``staff`` then assigns the people
on shift to kinds of work for every hour with an integer program: cover the need with qualified people, keep people on
their usual work, avoid moving them back and forth, and only then call it a shortage.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .lp import Model


@dataclass
class Person:
    id: int
    skills: tuple[str, ...]
    hours: tuple[int, ...]  # the hours they are on shift
    pace: float = 1.0


@dataclass
class Staffing:
    assign: dict[int, dict[int, str]]  # person -> hour -> work
    short: dict[tuple[str, int], float] = field(default_factory=dict)  # (work, hour) -> person-hours missing
    spare: dict[int, float] = field(default_factory=dict)  # hour -> person-hours over
    status: str = "optimal"
    moves: int = 0


def need_by_hour(chunks: list[tuple[str, float, float, float]], hours: list[int], cap: dict[tuple[str, int], float] | None = None) -> dict[tuple[str, int], float]:
    """``chunks``: (kind of work, person-hours, earliest hour, latest hour). Each chunk is spread evenly over the hours it may be done in."""
    out: dict[tuple[str, int], float] = {}
    if not hours:
        return out
    first, last = hours[0], hours[-1]
    for work, amount, lo, hi in chunks:
        a, b = max(first, int(lo)), min(last, int(hi))
        if b < a:
            a = b = min(max(a, first), last)
        span = [h for h in hours if a <= h <= b] or [first]
        for h in span:
            out[(work, h)] = out.get((work, h), 0.0) + amount / len(span)
    return out


def staff(people: list[Person], need: dict[tuple[str, int], float], hours: list[int], works: list[str], utilization: float = 0.88,
          time_limit: float = 4.0) -> Staffing:
    m = Model()
    x: dict[tuple[int, int, str], int] = {}
    change: dict[tuple[int, int], int] = {}
    for p in people:
        for h in p.hours:
            if h not in hours:
                continue
            for r, w in enumerate(s for s in p.skills if s in works):
                x[p.id, h, w] = m.var(cost=0.15 * r, lb=0, ub=1, integer=True)
    short: dict[tuple[str, int], int] = {}
    carry: dict[tuple[str, int], int] = {}
    for w in works:
        for n, h in enumerate(hours):
            short[w, h] = m.var(cost=30.0 if n == len(hours) - 1 else 10.0)
            if n < len(hours) - 1:
                carry[w, h] = m.var(cost=1.5)  # work that waits an hour
    for p in people:
        on = [h for h in p.hours if h in hours]
        for i, h in enumerate(on):
            m.row({x[p.id, h, w]: 1 for w in p.skills if (p.id, h, w) in x}, ub=1)
            if i:
                c = change[p.id, h] = m.var(cost=0.6)
                for w in p.skills:
                    if (p.id, h, w) in x and (p.id, on[i - 1], w) in x:
                        m.row({x[p.id, h, w]: 1, x[p.id, on[i - 1], w]: -1, c: -1}, ub=0)
    for w in works:
        for n, h in enumerate(hours):
            row = {x[p.id, h, w]: utilization * p.pace for p in people if (p.id, h, w) in x}
            row[short[w, h]] = 1.0
            if (w, h) in carry:
                row[carry[w, h]] = 1.0
            if n and (w, hours[n - 1]) in carry:
                row[carry[w, hours[n - 1]]] = -1.0
            m.row(row, lb=need.get((w, h), 0.0))
    r = m.solve(time_limit=time_limit, mip_gap=0.01)
    if not r.ok:
        return Staffing({}, status=r.status)
    assign: dict[int, dict[int, str]] = {}
    for (pid, h, w), v in x.items():
        if r.x[v] > 0.5:
            assign.setdefault(pid, {})[h] = w
    out = Staffing(assign, status=r.status)
    for k, v in short.items():
        if r.x[v] > 0.05:
            out.short[k] = round(r.x[v], 2)
    for h in hours:
        have = sum(utilization * p.pace for p in people if h in p.hours)
        out.spare[h] = round(have - sum(need.get((w, h), 0.0) for w in works), 2)
    out.moves = sum(1 for v in change.values() if r.x[v] > 0.5)
    return out


def forecast(history: list[float], season: int = 7) -> float:
    """Tomorrow's volume: the same weekdays of past weeks, newer weeks counting more, moved with the recent trend."""
    if not history:
        return 0.0
    same = history[-season::-season] if len(history) >= season else history[::-1]
    w = [0.6 ** i for i in range(len(same))]
    base = sum(a * b for a, b in zip(same, w)) / sum(w)
    if len(history) >= 2 * season:
        a, b = sum(history[-season:]), sum(history[-2 * season:-season])
        if b > 0:
            base *= min(1.3, max(0.77, 1 + 0.5 * (a / b - 1)))
    return base
