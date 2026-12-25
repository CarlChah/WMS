"""The building as distances. Lengths are feet.

Pick aisles run front to back between two cross-aisles. The dock doors, staging lanes and pack stations sit in front
of the front cross-aisle, at small ``y``. A point inside an aisle carries its aisle number; a point in the open area in
front carries aisle 0. The distance rules come from the Warehouse Simulator's ``walk``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple


class Pt(NamedTuple):
    x: float
    y: float
    aisle: int = 0


@dataclass(frozen=True)
class Layout:
    front: float  # y of the front cross-aisle
    back: float  # y of the back cross-aisle
    xs: dict[int, float]  # aisle number -> x of its centre line
    home: Pt = Pt(0.0, 0.0)  # where pick trips start and end when nothing more exact is known

    @property
    def depth(self) -> float:
        return self.back - self.front

    def dist(self, p: Pt, q: Pt) -> float:
        """Walking distance, going round through the nearer cross-aisle when the two points are in different aisles."""
        if p.aisle == q.aisle:
            return abs(p.y - q.y) + abs(p.x - q.x) if not p.aisle else abs(p.y - q.y)
        side = abs(p.x - q.x)
        via_front = abs(p.y - self.front) + abs(q.y - self.front)
        if p.aisle and q.aisle:
            return side + min(via_front, (self.back - p.y) + (self.back - q.y))
        return side + via_front
