"""Engineered labor standards: how long each kind of work should take at a normal pace.

Seconds and feet per second. The starting values are the Warehouse Simulator's standards. A site can replace any of
them, and the reports compare what people really take against them.
"""
from __future__ import annotations

STANDARDS: dict[str, tuple[float, str, str, str]] = {
    # key: (value, unit, group, plain-language label)
    "unload": (20, "s", "Receiving", "Unload one pallet from the trailer"),
    "set_down": (7, "s", "Receiving", "Set a pallet down"),
    "check": (35, "s", "Receiving", "Count a pallet and check for damage"),
    "label": (14, "s", "Receiving", "Print and apply the pallet label"),
    "truck_open": (240, "s", "Receiving", "Check the seal and paperwork of one truck"),
    "pallet_grab": (12, "s", "Lift trucks", "Pick up a pallet at floor level"),
    "pallet_place": (12, "s", "Lift trucks", "Place a pallet in a location"),
    "lift_fps": (1.1, "ft/s", "Lift trucks", "Raise the forks"),
    "lower_fps": (1.4, "ft/s", "Lift trucks", "Lower the forks"),
    "truck_fps": (6.0, "ft/s", "Lift trucks", "Reach truck travel speed"),
    "replen_case": (6, "s", "Lift trucks", "Cut and stack one case into a shelf location"),
    "trip_case": (45, "s", "Case picking", "Start a trip: pallet, labels, first scan"),
    "line_case": (18, "s", "Case picking", "Find and scan one case line"),
    "case": (10, "s", "Case picking", "Pick one case"),
    "case_heavy": (3, "s", "Case picking", "Extra for a case of 35 lb or more"),
    "wrap_drop": (25, "s", "Case picking", "Drop a finished pallet at the wrapper"),
    "jack_fps": (5.0, "ft/s", "Case picking", "Pallet jack travel speed"),
    "trip_each": (60, "s", "Piece picking", "Start a trip: load the cart with totes"),
    "line_each": (9, "s", "Piece picking", "Find and scan one piece line"),
    "each": (2.5, "s", "Piece picking", "Pick one piece"),
    "put_tote": (3, "s", "Piece picking", "Put a line into the right tote on the cart"),
    "walk_fps": (4.0, "ft/s", "Piece picking", "Walking speed with a cart"),
    "pack_order": (42, "s", "Packing", "Build the box, pack slip, seal and label"),
    "pack_unit": (3.5, "s", "Packing", "Scan and pack one piece"),
    "pack_kit": (25, "s", "Packing", "Put one kit together"),
    "load": (24, "s", "Shipping", "Scan and load one pallet"),
    "seal_out": (150, "s", "Shipping", "Seal the trailer and hand over the bill of lading"),
    "count_loc": (50, "s", "Counting", "Count one location"),
    "reach_low": (3, "s", "All picking", "Extra for a pick below knee height or above the shoulder"),
}
DEFAULTS = {k: v[0] for k, v in STANDARDS.items()}


def merged(overrides: dict | None) -> dict:
    return {**DEFAULTS, **{k: float(v) for k, v in (overrides or {}).items() if k in DEFAULTS}}


GOLDEN = (28.0, 62.0)  # inches off the floor that a person reaches without bending or stretching


def reach_s(std: dict, height_in: float) -> float:
    return 0.0 if GOLDEN[0] <= height_in <= GOLDEN[1] else std["reach_low"]


def lift_s(std: dict, height_in: float) -> float:
    """Up with a load and down without it, or the other way round."""
    ft = height_in / 12.0
    return ft / std["lift_fps"] + ft / std["lower_fps"]


def pick_case_s(std: dict, cases: float, weight: float, height_in: float) -> float:
    return std["line_case"] + cases * (std["case"] + (std["case_heavy"] if weight >= 35 else 0.0)) + reach_s(std, height_in)


def pick_each_s(std: dict, units: float, height_in: float) -> float:
    return std["line_each"] + std["put_tote"] + units * std["each"] + reach_s(std, height_in)


def pallet_move_s(std: dict, feet: float, from_in: float, to_in: float) -> float:
    return std["pallet_grab"] + std["pallet_place"] + lift_s(std, from_in) + lift_s(std, to_in) + feet / std["truck_fps"]


def receive_s(std: dict, pallets: int, first: bool) -> float:
    return pallets * (std["unload"] + std["set_down"] + std["check"] + std["label"]) + (std["truck_open"] if first else 0.0)


def pack_s(std: dict, units: float, cartons: int = 1) -> float:
    return cartons * std["pack_order"] + units * std["pack_unit"]
