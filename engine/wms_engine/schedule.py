"""Who does which task, and when.

A schedule is built the way a good supervisor works: whenever somebody becomes free, look at every task they are
qualified for and hand them the one that matters most right now. "Matters" weighs how close the task is to making a
truck late against the time it takes, how far the person has to walk to start it (which is what makes a lift driver
take the replenishment next to the pallet they just put away: task interleaving), and whether it is their usual work.

That gives a good schedule in one pass. It is then improved: nudge the priority of a task that ends up late or causes a
long empty walk, build the schedule again, keep the change when the total cost falls. Every schedule built this way is
feasible, so the search can stop at any moment.
"""
from __future__ import annotations

import heapq
import math
import random
import time
from dataclasses import dataclass, field

from .layout import Layout, Pt


@dataclass
class Task:
    id: int | str
    skill: str
    seconds: float  # at standard pace, once the person is at ``start``
    start: Pt
    end: Pt
    due: float = math.inf  # when it must be finished
    ready: float = 0.0  # cannot start before
    after: tuple = ()  # ids of tasks that must be finished first
    late_cost: float = 1.0  # dollars a minute past ``due``
    miss_cost: float = 0.0  # dollars once, when it is late at all
    worker: int | None = None  # fixed to one person
    boost: float = 0.0  # a supervisor's push, in urgency points
    kind: str = ""


@dataclass
class Worker:
    id: int
    skills: tuple[str, ...]  # the first one is their usual work
    at: Pt
    free: float  # when they can take the next task
    until: float  # end of shift
    pace: float = 1.0  # 1.1 works 10% faster than standard
    fps: float = 4.5
    breaks: tuple = ()  # (start, end) pairs


@dataclass
class Slot:
    task: int | str
    worker: int
    start: float
    end: float
    walk: float  # feet walked empty to reach the task


@dataclass
class Schedule:
    slots: list[Slot] = field(default_factory=list)
    unplanned: list = field(default_factory=list)
    cost: float = 0.0
    late: int = 0
    late_min: float = 0.0
    walk_ft: float = 0.0
    work_s: float = 0.0
    finish: float = 0.0
    tries: int = 0


@dataclass(frozen=True)
class Weights:
    wage_h: float = 27.0
    walk: float = 1.0  # how strongly empty walking counts
    late: float = 1.0
    other_job: float = 0.12  # dollars for sending somebody to work that is not their usual
    interleave: bool = True


def _build(tasks: list[Task], workers: list[Worker], lay: Layout, now: float, w: Weights, bias: dict, rule: str) -> Schedule:
    s = Schedule()
    done: dict = {}
    waiting = {t.id for t in tasks}
    pools: dict[str, list[Task]] = {}
    for t in tasks:
        pools.setdefault(t.skill, []).append(t)
    if rule == "fifo":
        for p in pools.values():
            p.sort(key=lambda t: (t.ready, str(t.id)))
    mean = sum(t.seconds for t in tasks) / max(1, len(tasks)) or 60.0
    heap = [(max(now, x.free), i) for i, x in enumerate(workers) if x.until > now]
    heapq.heapify(heap)
    at = [x.at for x in workers]
    wage_s = w.wage_h / 3600.0
    left = len(tasks)
    unlocks = {k for t in tasks for k in t.after}  # tasks that others wait for
    parked: list[tuple[float, int]] = []  # people with nothing they could do until one of those is given out
    dist = lay.dist
    while left and heap:
        t0, i = heapq.heappop(heap)
        me = workers[i]
        for a, b in me.breaks:
            if a <= t0 < b:
                t0 = b
        if t0 >= me.until:
            continue
        best, best_v, best_walk, soonest = None, -math.inf, 0.0, math.inf
        for rank, skill in enumerate(me.skills):
            pool = pools.get(skill)
            if not pool:
                continue
            for t in pool:
                if t.worker is not None and t.worker != me.id:
                    continue
                ready = t.ready
                if t.after:
                    blocked = False
                    for k in t.after:
                        if k in waiting:
                            blocked = True
                            break
                        e = done.get(k)
                        if e is not None and e > ready:
                            ready = e
                    if blocked:
                        continue
                if ready > t0 + 30:
                    if ready < soonest:
                        soonest = ready
                    continue
                if rule == "fifo":
                    best, best_walk = t, dist(at[i], t.start)
                    break
                p = t.seconds / me.pace
                walk = dist(at[i], t.start)
                slack = t.due - (t0 + p)
                # urgency grows as the slack runs out; a task that is already late stays urgent
                if slack == math.inf:
                    urgent = 0.0
                else:
                    urgent = math.exp(-slack / (6.0 * mean)) if slack > 0 else 1.0 + min(1.0, -slack / 3600.0)
                v = (urgent * (t.late_cost * 60.0 + t.miss_cost) * w.late / (p / 60.0 + 1.0)
                     - (w.walk if w.interleave else 0.0) * walk / me.fps * wage_s * 4.0
                     - (w.other_job * (1 + rank) if rank else 0.0) + t.boost + bias.get(t.id, 0.0))
                if v > best_v:
                    best, best_v, best_walk = t, v, walk
            if best is not None and rule == "fifo":
                break
        if best is None:
            if soonest == math.inf:
                parked.append((t0, i))
            elif soonest < me.until:
                heapq.heappush(heap, (soonest, i))
            continue
        go = best_walk / me.fps
        start = t0
        end = t0 + go + best.seconds / me.pace
        for a, b in me.breaks:
            if start < a < end and end - a > 600:  # a long task pauses for the break
                end += b - a
        s.slots.append(Slot(best.id, me.id, start, end, best_walk))
        s.walk_ft += best_walk
        s.work_s += end - start
        done[best.id] = end
        waiting.discard(best.id)
        pools[best.skill].remove(best)
        left -= 1
        at[i] = best.end
        s.cost += (end - start) * wage_s
        if me.skills and best.skill != me.skills[0]:
            s.cost += w.other_job
        if end > best.due:
            late = (end - best.due) / 60.0
            s.late += 1
            s.late_min += late
            s.cost += (late * best.late_cost + best.miss_cost) * w.late
        if end > me.until:
            s.cost += (end - me.until) * wage_s * 0.5  # overtime premium
        s.finish = max(s.finish, end)
        heapq.heappush(heap, (end, i))
        if best.id in unlocks and parked:
            for x in parked:
                heapq.heappush(heap, x)
            parked.clear()
    horizon = max([x.until for x in workers], default=now)
    for t in tasks:
        if t.id in waiting:
            s.unplanned.append(t.id)
            if t.due < horizon + 3600:  # left undone although it is due: as bad as being an hour late
                s.late += 1
                s.cost += (60 * t.late_cost + t.miss_cost) * w.late
    return s


def solve(tasks: list[Task], workers: list[Worker], lay: Layout, now: float, weights: Weights | None = None, budget_s: float = 0.5,
          seed: int = 7, max_tries: int = 400) -> Schedule:
    """The best schedule found within ``budget_s`` seconds of computing."""
    w = weights or Weights()
    best = _build(tasks, workers, lay, now, w, {}, "smart")
    if not tasks or not workers:
        return best
    rnd = random.Random(seed)
    by_id = {t.id: t for t in tasks}
    bias: dict = {}
    t_end = time.monotonic() + budget_s
    tries = 0
    while time.monotonic() < t_end and tries < max_tries:
        tries += 1
        late = [x.task for x in best.slots if x.end > by_id[x.task].due] + [k for k in best.unplanned if by_id[k].due < math.inf]
        trial = dict(bias)
        if late and rnd.random() < 0.7:
            k = rnd.choice(late)
            trial[k] = trial.get(k, 0.0) + rnd.choice((2.0, 8.0, 30.0))
            for a in by_id[k].after:
                if a in by_id:
                    trial[a] = trial.get(a, 0.0) + 10.0
        else:
            long_walks = sorted(best.slots, key=lambda x: -x.walk)[:12]
            k = rnd.choice(long_walks).task if long_walks and rnd.random() < 0.6 else rnd.choice(tasks).id
            trial[k] = trial.get(k, 0.0) + rnd.gauss(0.0, 1.2)
        s = _build(tasks, workers, lay, now, w, trial, "smart")
        if s.cost < best.cost - 1e-6:
            best, bias = s, trial
    best.tries = tries
    return best


def fifo(tasks: list[Task], workers: list[Worker], lay: Layout, now: float, weights: Weights | None = None) -> Schedule:
    """The yardstick: everybody takes the oldest task of their usual work, in the order the tasks came in."""
    return _build(tasks, workers, lay, now, weights or Weights(), {}, "fifo")
