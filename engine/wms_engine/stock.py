"""Stock decisions: when to reorder, what is going stale, and which locations to count."""
from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import NormalDist


@dataclass
class Policy:
    daily: float
    sd: float
    safety: int
    reorder_at: int
    order_qty: int
    days_left: float


def reorder(history: list[float], on_hand: float, lead_days: float, service: float = 0.98, review_days: float = 1.0,
            unit_value: float = 10.0, per_pallet: int = 0, order_cost: float = 45.0, holding: float = 0.22, max_days: float = 45.0) -> Policy:
    """Reorder point and quantity from the last weeks of demand.

    Safety stock covers the swings over the lead time at the service level asked for. The quantity balances the cost of
    ordering against the cost of holding (economic order quantity), rounded to full pallets.
    """
    n = max(1, len(history))
    mean = sum(history) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in history) / max(1, n - 1)) if n > 1 else mean
    cover = lead_days + review_days
    safety = NormalDist().inv_cdf(min(0.9999, max(0.5, service))) * sd * math.sqrt(cover)
    qty = math.sqrt(2 * mean * 365 * order_cost / max(0.01, unit_value * holding)) if mean > 0 else 0.0
    qty = min(qty, mean * max_days)
    if per_pallet and qty > 0:
        qty = max(1, round(qty / per_pallet)) * per_pallet
    return Policy(mean, sd, math.ceil(safety), math.ceil(mean * cover + safety), int(qty), on_hand / mean if mean > 0 else math.inf)


COUNT_EVERY = {"A": 30, "B": 60, "C": 120}  # days between routine counts


def count_score(cls: str, days_since: float, shorts: int, touches: int, value: float, empty_now: bool) -> tuple[float, list[str]]:
    """How much a location deserves a count today, with the reasons in plain words."""
    score, why = 0.0, []
    overdue = days_since / COUNT_EVERY.get(cls, 120)
    score += min(3.0, overdue)
    if overdue >= 1:
        why.append(f"class {cls}, last counted {days_since:.0f} days ago")
    if shorts:
        score += 4.0 * shorts
        why.append(f"a picker came up short here {shorts} time{'s' if shorts > 1 else ''}")
    if touches > 25:
        score += min(1.5, touches / 60)
        why.append(f"{touches} picks since the last count")
    if value > 4000:
        score += min(1.0, value / 20000)
        why.append(f"${value:,.0f} of stock")
    if empty_now:
        score += 0.8
        why.append("nearly empty, so a count takes seconds")
    return round(score, 2), why


def abc(values: dict[int, float]) -> dict[int, str]:
    """A: the products that make the first 80% of the lines. B: the next 15%. C: the rest."""
    total = sum(values.values()) or 1.0
    acc, out = 0.0, {}
    for k, v in sorted(values.items(), key=lambda t: -t[1]):
        out[k] = "A" if acc < 0.8 * total and v > 0 else "B" if acc < 0.95 * total and v > 0 else "C"
        acc += v
    return out
