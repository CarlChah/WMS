"""Which boxes an order ships in (cubing).

Largest pieces first, each into the first open box where it still fits by size, volume and weight; then every box is
swapped for the smallest one that holds the same pieces. Box volume is only counted up to a fill share, because real
pieces never fill a box completely.
"""
from __future__ import annotations

from dataclasses import dataclass, field

FILL = 0.82
DIM_DIVISOR = 139.0  # cubic inches per billed pound, the usual parcel divisor in the United States


@dataclass(frozen=True)
class Box:
    name: str
    l: float
    w: float
    h: float
    max_lb: float
    cost: float  # material, dollars

    @property
    def volume(self) -> float:
        return self.l * self.w * self.h


BOXES = (
    Box("Mailer", 12, 9, 3, 5, 0.32), Box("Small box", 12, 9, 6, 20, 0.58), Box("Medium box", 16, 12, 8, 35, 0.94),
    Box("Large box", 20, 15, 12, 50, 1.62), Box("Extra large box", 24, 18, 18, 65, 2.75),
)


@dataclass
class Carton:
    box: Box
    items: dict[int, int] = field(default_factory=dict)
    volume: float = 0.0
    weight: float = 0.0

    @property
    def fill(self) -> float:
        return self.volume / self.box.volume

    @property
    def billed_lb(self) -> float:
        return max(self.weight, self.box.volume / DIM_DIVISOR)


def _goes_in(dims: tuple[float, float, float], box: Box) -> bool:
    return all(a <= b for a, b in zip(sorted(dims), sorted((box.l, box.w, box.h))))


def cartonize(items: list[tuple[int, int, tuple[float, float, float], float]], boxes: tuple[Box, ...] = BOXES) -> list[Carton]:
    """``items``: (product, quantity, (length, width, height) inches, pounds each)."""
    boxes = tuple(sorted(boxes, key=lambda b: b.volume))
    pieces = [(d[0] * d[1] * d[2], d, lb, sku) for sku, qty, d, lb in items for _ in range(qty)]
    pieces.sort(key=lambda p: (-max(p[1]), -p[0]))
    out: list[tuple[Carton, list]] = []
    top = boxes[-1]
    for vol, d, lb, sku in pieces:
        for c, inside in out:
            if c.box is top and c.volume + vol <= top.volume * FILL and c.weight + lb <= top.max_lb and _goes_in(d, top):
                break
        else:
            own = not (_goes_in(d, top) and lb <= top.max_lb)  # too big for any box: ships in its own packaging
            c = Carton(Box("Own packaging", d[0], d[1], d[2], max(lb, 1), 0.0) if own else top)
            inside = []
            out.append((c, inside))
        c.items[sku] = c.items.get(sku, 0) + 1
        c.volume += vol
        c.weight += lb
        inside.append(d)
    for c, inside in out:
        if c.box is not top:
            continue
        for b in boxes:
            if c.volume <= b.volume * FILL and c.weight <= b.max_lb and all(_goes_in(d, b) for d in set(inside)):
                c.box = b
                break
    return [c for c, _ in out]
