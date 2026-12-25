import itertools
import math
import random
from datetime import date

import pytest

from wms_engine import allocation as A
from wms_engine import batching as B
from wms_engine import cartonize as C
from wms_engine import dock, labor, putaway, routing, schedule, slotting, stock
from wms_engine.layout import Layout, Pt
from wms_engine.standards import merged

LAY = Layout(front=40, back=160, xs={i: 20.0 * i for i in range(1, 9)}, home=Pt(90, 20))
STD = merged(None)


def rand_stops(r, n):
    out = []
    for _ in range(n):
        a = r.randint(1, 8)
        out.append(Pt(LAY.xs[a], r.uniform(42, 158), a))
    return out


def walked(stops, seq, s, e):
    p = [s, *(stops[i] for i in seq), e]
    return sum(LAY.dist(a, b) for a, b in zip(p, p[1:]))


def test_best_route_is_optimal_on_small_trips():
    r = random.Random(1)
    gaps = []
    for _ in range(25):
        st = rand_stops(r, 6)
        seq, ft = routing.route(LAY, st)
        assert sorted(seq) == list(range(6))
        assert ft == pytest.approx(walked(st, seq, LAY.home, LAY.home), abs=0.1)
        opt = min(walked(st, p, LAY.home, LAY.home) for p in itertools.permutations(range(6)))
        gaps.append(ft / opt - 1)
    assert max(gaps) < 0.08 and sum(gaps) / len(gaps) < 0.01


def test_every_policy_visits_everything_and_best_is_never_longer():
    r = random.Random(2)
    for n in (1, 2, 9, 30):
        st = rand_stops(r, n)
        best = routing.route(LAY, st)[1]
        for p in ("sshape", "return", "gap"):
            seq, ft = routing.route(LAY, st, policy=p)
            assert sorted(seq) == list(range(n))
            assert best <= ft + 0.5
        assert best <= routing.feet(LAY, st, LAY.home, LAY.home) + 0.5


def jobs(r, n, due=lambda i: 7200.0):
    return [B.Job(i, [B.Stop(p, i * 100 + k, 0, 15, 0.5, 4) for k, p in enumerate(rand_stops(r, r.randint(1, 4)))], due(i)) for i in range(n)]


def test_batching_walks_less_and_keeps_every_line():
    js = jobs(random.Random(3), 40)
    cart = B.Cart(totes=10)
    keys = sorted(s.key for j in js for s in j.stops)
    ft = {}
    for m in B.METHODS:
        trips = B.build(LAY, js, cart, method=m)
        assert sorted(s.key for t in trips for s in t.stops) == keys
        assert all(sum(j.totes for j in t.jobs) <= 10 for t in trips)
        ft[m] = sum(t.feet for t in trips)
    assert ft["batch"] < 0.45 * ft["single"]


def test_big_order_is_split_to_fit():
    st = [B.Stop(p, k, 0, 20, 10, 100) for k, p in enumerate(rand_stops(random.Random(4), 20))]
    trips = B.build(LAY, [B.Job(1, st, 9999)], B.Cart(totes=4, cube=60, lb=2000))
    assert len(trips) == 4 and all(sum(s.cube for s in t.stops) <= 60 for t in trips)


def test_allocation_priority_fefo_and_full_pallets():
    P = A.Pallet
    st = [P(1, 7, 50, 1, date(2027, 3, 1)), P(2, 7, 50, 0, date(2027, 2, 1)), P(3, 7, 30, 0, date(2027, 1, 20), face=True)]
    got = A.allocate([A.Need(1, 1, 7, 60, 1, 5), A.Need(2, 2, 7, 80, 3, 9)], st, {7: 50})
    low, high = got
    assert high.pallets == [(2, 50)] and high.face == 30 and high.short == 0  # the urgent order first, oldest stock first
    assert low.pallets == [(1, 50)] and low.face == 0 and low.short == 10
    fresh = A.allocate([A.Need(1, 1, 7, 50, min_expiry=date(2027, 2, 15))], st, {7: 50})[0]
    assert fresh.pallets == [(1, 50)]


def test_allocation_never_promises_more_than_there_is():
    r = random.Random(5)
    for _ in range(60):
        st = [A.Pallet(i, r.randint(1, 4), r.choice((20, 40, 40)), i, face=r.random() < 0.3) for i in range(12)]
        needs = [A.Need(i, i, r.randint(1, 4), r.randint(1, 120), r.randint(1, 3)) for i in range(12)]
        taken = {k: r.randint(0, 15) for k in range(1, 5) if sum(p.qty for p in st if p.sku == k) >= 15}
        res = A.allocate(needs, st, {k: 40 for k in range(1, 5)}, taken)
        ids = [i for f in res for i, _ in f.pallets]
        assert len(ids) == len(set(ids))
        for k in range(1, 5):
            have = sum(p.qty for p in st if p.sku == k)
            assert sum(f.face + sum(q for _, q in f.pallets) for f in res if f.sku == k) + taken.get(k, 0) <= have
        for n, f in zip(needs, res):
            assert f.face + f.short + sum(q for _, q in f.pallets) == n.qty


def test_cartons_hold_everything_and_shrink_to_fit():
    c = C.cartonize([(1, 2, (6, 4, 2), 0.5)])
    assert len(c) == 1 and c[0].box.name == "Mailer"
    c = C.cartonize([(1, 30, (10, 8, 6), 4.0), (2, 1, (40, 10, 10), 12)])
    assert sum(k.items.get(1, 0) for k in c) == 30
    assert all(k.weight <= k.box.max_lb for k in c)
    assert any(k.box.name == "Own packaging" for k in c)


def crew(n, skills=("case", "each")):
    return [schedule.Worker(i, skills, LAY.home, 0, 8 * 3600) for i in range(n)]


def test_schedule_beats_first_come_first_served_and_respects_rules():
    r = random.Random(6)
    ts = []
    for i in range(60):
        a, b = rand_stops(r, 2)
        ts.append(schedule.Task(i, r.choice(("case", "each")), r.uniform(200, 900), a, b, due=r.uniform(1800, 14000), ready=i * 5.0, miss_cost=25,
                                after=(i - 1,) if i % 10 == 9 else ()))
    ws = crew(5)
    smart, plain = schedule.solve(ts, ws, LAY, 0, budget_s=0.4), schedule.fifo(ts, ws, LAY, 0)
    assert smart.cost < plain.cost and smart.late <= plain.late
    when = {s.task: s for s in smart.slots}
    assert len(when) == 60
    for t in ts:
        assert when[t.id].start >= t.ready - 30.01
        for k in t.after:
            assert when[t.id].start >= when[k].end - 30.01
    for w in ws:
        mine = sorted((s for s in smart.slots if s.worker == w.id), key=lambda s: s.start)
        assert all(b.start >= a.end - 1e-6 for a, b in zip(mine, mine[1:]))


def test_schedule_waits_for_a_later_shift():
    """Packing waits for picking and for the only packer, who starts hours after everybody else has run out of work."""
    early = [schedule.Worker(i, ("case",), LAY.home, 0, 20 * 3600) for i in range(6)]
    late = schedule.Worker(9, ("pack",), LAY.home, 12 * 3600, 20 * 3600)
    ts = [schedule.Task(1, "case", 300, LAY.home, LAY.home), schedule.Task(2, "pack", 300, LAY.home, LAY.home, after=(1,))]
    s = schedule.solve(ts, [*early, late], LAY, 0, budget_s=0.02)
    assert not s.unplanned and next(x for x in s.slots if x.task == 2).start == 12 * 3600


def test_schedule_fixed_worker_skill_and_shift_end():
    ts = [schedule.Task(1, "lift", 100, LAY.home, LAY.home), schedule.Task(2, "case", 100, LAY.home, LAY.home, worker=1)]
    s = schedule.solve(ts, crew(2), LAY, 0, budget_s=0.02)
    assert s.unplanned == [1] and s.slots[0].worker == 1


def test_putaway_rules_and_speed():
    spots = [putaway.Spot(i, Pt(LAY.xs[a], y, a), h, z, lb, 60, False, 1 if h == 0 else 3) for i, (a, y, h, z, lb) in enumerate(
        [(1, 50, 0, "ambient", 3000), (8, 150, 180, "ambient", 3000), (2, 50, 0, "chilled", 3000), (1, 45, 0, "ambient", 500)])]
    load = putaway.Load(1, 1200, 50)
    got = putaway.rank_spots(load, spots, Pt(20, 5), Pt(LAY.xs[1], 60, 1), LAY, STD)
    assert [c.spot for c in got] == [0, 1]
    slow = putaway.rank_spots(putaway.Load(1, 1200, 50, rank=1.0, days_until_needed=90), spots, Pt(20, 5), None, LAY, STD)
    assert slow[0].dollars > 0 and slow[0].reasons


def test_slotting_moves_fast_sellers_forward():
    faces = [slotting.Face(i, Pt(LAY.xs[1 + i % 8], 45 + 12 * (i // 8), 1 + i % 8), 40, "ambient", "each", 50) for i in range(64)]
    items = [slotting.Item(i, "each", 1 if i < 58 else 60, 5, 2) for i in range(64)]
    r = random.Random(7)
    trips = [r.sample(range(58, 64), 3) + r.sample(range(58), 1) for _ in range(120)]
    p = slotting.optimize(items, faces, {i: i for i in range(64)}, trips, 1, LAY, STD, budget_s=2)
    assert p.moves and p.after_s < 0.9 * p.before_s
    assert len(set(p.assignment.values())) == 64
    assert all(m.saves_s > 0 for m in p.moves)


def test_staffing_covers_the_need_when_it_can():
    people = [labor.Person(i, ("case", "each") if i < 3 else ("each", "case"), tuple(range(6, 14))) for i in range(6)]
    need = {("case", h): 2.0 for h in range(6, 14)} | {("each", h): 1.5 for h in range(6, 14)}
    s = labor.staff(people, need, list(range(6, 14)), ["case", "each"])
    assert not s.short
    s = labor.staff(people[:2], need, list(range(6, 14)), ["case", "each"])
    assert sum(s.short.values()) > 5


def test_need_and_forecast():
    n = labor.need_by_hour([("case", 4, 8, 11), ("pack", 1, 3, 4)], [6, 7, 8, 9, 10, 11])
    assert n[("case", 8)] == 1 and n[("pack", 6)] == 1
    assert labor.forecast([10, 0, 0, 0, 0, 0, 0] * 3) == pytest.approx(10)


def test_dock_urgent_truck_first():
    t = [dock.Truck(1, 0, 3600, 10, 10), dock.Truck(2, 60, 3600, 10, 10, weight=6)]
    got = {b.truck: b for b in dock.assign(t, [dock.Door(1, 10, 0)], 0)}
    assert got[2].start < got[1].start
    one = dock.assign([dock.Truck(1, 0, 100, 90, 10)], [dock.Door(1, 10, 0), dock.Door(2, 90, 0)], 0)
    assert one[0].door == 2


def test_stock_policy_abc_and_counts():
    p = stock.reorder([10, 12, 8, 10] * 7, 30, 3)
    assert p.days_left == pytest.approx(3) and p.reorder_at > 40 and p.order_qty > 0
    assert math.isinf(stock.reorder([0] * 28, 5, 3).days_left)
    assert stock.abc({1: 80, 2: 15, 3: 5}) == {1: "A", 2: "B", 3: "C"}
    assert stock.count_score("A", 40, 2, 30, 100, True)[0] > stock.count_score("C", 10, 0, 0, 100, False)[0]
