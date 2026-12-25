"""Tables. Every record carries ``company_id``; see ``db.py`` for how companies are kept apart.

Times are naive datetimes on the site's own clock, except the account tables, which use UTC.
Quantities are in the product's pick unit: a case for case-picked products, a piece for piece-picked ones.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, Owned


def _id() -> Mapped[int]:
    return mapped_column(Integer, primary_key=True, autoincrement=True)


def _s(n: int, default: str = "", **kw) -> Mapped[str]:
    return mapped_column(String(n), default=default, **kw)


def _i(default: int = 0) -> Mapped[int]:
    return mapped_column(Integer, default=default)


def _f(default: float = 0.0) -> Mapped[float]:
    return mapped_column(Float, default=default)


def _b(default: bool = False) -> Mapped[bool]:
    return mapped_column(Boolean, default=default)


def _t() -> Mapped[datetime | None]:
    return mapped_column(DateTime, nullable=True)


# ------------------------------------------------------------------ accounts (the same shape as the TMS)
class Company(Base):
    __tablename__ = "company"
    id: Mapped[int] = _id()
    name: Mapped[str] = mapped_column(String(120))  # the warehouse that is loaded
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    public_id: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    account_name: Mapped[str] = _s(120)
    kind: Mapped[str] = _s(12, "account")  # account | guest
    created: Mapped[datetime] = mapped_column(DateTime)
    last_seen: Mapped[datetime] = mapped_column(DateTime)


class User(Owned, Base):
    __tablename__ = "user"
    id: Mapped[int] = _id()
    email: Mapped[str | None] = mapped_column(String(254), unique=True, index=True, nullable=True)
    name: Mapped[str] = _s(120)
    password_hash: Mapped[str] = _s(200)
    role: Mapped[str] = _s(12, "manager")  # owner | manager | associate
    worker_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    active: Mapped[bool] = _b(True)
    created: Mapped[datetime] = mapped_column(DateTime)
    last_login: Mapped[datetime | None] = _t()


class AuthSession(Base):
    __tablename__ = "auth_session"
    id: Mapped[int] = _id()
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"), index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("company.id"), index=True)
    label: Mapped[str] = _s(80)
    created: Mapped[datetime] = mapped_column(DateTime)
    expires: Mapped[datetime] = mapped_column(DateTime)


class Invite(Owned, Base):
    __tablename__ = "invite"
    id: Mapped[int] = _id()
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    role: Mapped[str] = mapped_column(String(12))
    worker_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    label: Mapped[str] = _s(120)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created: Mapped[datetime] = mapped_column(DateTime)
    expires: Mapped[datetime] = mapped_column(DateTime)
    used_by: Mapped[int | None] = mapped_column(Integer, nullable=True)


class StoredDataset(Owned, Base):
    """A company's own data as it was uploaded, so it can be started over."""

    __tablename__ = "dataset"
    id: Mapped[int] = _id()
    name: Mapped[str] = _s(120)
    filename: Mapped[str] = _s(200)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    created: Mapped[datetime] = mapped_column(DateTime)


class ApiKey(Owned, Base):
    """Lets another system (the TMS, an online shop) send orders and read shipments."""

    __tablename__ = "api_key"
    id: Mapped[int] = _id()
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    label: Mapped[str] = _s(80)
    hint: Mapped[str] = _s(12)
    created: Mapped[datetime] = mapped_column(DateTime)
    last_used: Mapped[datetime | None] = _t()


# ------------------------------------------------------------------ the clock and the audit trail
class SimState(Owned, Base):
    __tablename__ = "sim_state"
    id: Mapped[int] = _id()
    now: Mapped[datetime] = mapped_column(DateTime)
    start: Mapped[datetime] = mapped_column(DateTime)
    speed: Mapped[float] = _f(60.0)
    running: Mapped[bool] = _b(False)
    seed: Mapped[int] = _i(7)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    counters: Mapped[dict] = mapped_column(JSON, default=dict)
    next_event: Mapped[datetime | None] = _t()  # nothing happens before this moment
    dirty: Mapped[str] = _s(200)  # why the plan should be made again, if it should


class Event(Owned, Base):
    __tablename__ = "event"
    id: Mapped[int] = _id()
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    kind: Mapped[str] = _s(32)
    entity: Mapped[str] = _s(16)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    actor: Mapped[str] = _s(120, "system")
    message: Mapped[str] = mapped_column(Text, default="")


class Alert(Owned, Base):
    __tablename__ = "alert"
    id: Mapped[int] = _id()
    ts: Mapped[datetime] = mapped_column(DateTime)
    kind: Mapped[str] = _s(24)
    severity: Mapped[str] = _s(8, "amber")  # amber | red
    entity: Mapped[str] = _s(16)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    message: Mapped[str] = mapped_column(Text, default="")
    options: Mapped[list] = mapped_column(JSON, default=list)  # [{key, label, effect}]
    status: Mapped[str] = _s(10, "open", index=True)  # open | done | gone
    outcome: Mapped[str] = _s(200)


# ------------------------------------------------------------------ the building, products and stock
class Location(Owned, Base):
    __tablename__ = "location"
    id: Mapped[int] = _id()
    code: Mapped[str] = mapped_column(String(20), index=True)
    kind: Mapped[str] = _s(10)  # case | each (pick locations), reserve, dock, stage
    zone: Mapped[str] = _s(12, "ambient")  # ambient | chilled
    hazmat: Mapped[bool] = _b()
    aisle: Mapped[int] = _i()
    bay: Mapped[int] = _i()
    level: Mapped[int] = _i(1)
    x: Mapped[float] = _f()
    y: Mapped[float] = _f()
    height_in: Mapped[float] = _f()  # floor to the shelf or beam
    clear_in: Mapped[float] = _f(60)
    max_lb: Mapped[float] = _f(2500)
    last_count: Mapped[datetime | None] = _t()
    shorts: Mapped[int] = _i()
    touches: Mapped[int] = _i()
    blocked: Mapped[bool] = _b()


class Door(Owned, Base):
    __tablename__ = "door"
    id: Mapped[int] = _id()
    name: Mapped[str] = _s(12)
    kind: Mapped[str] = _s(8, "in")  # in | out
    x: Mapped[float] = _f()
    y: Mapped[float] = _f()
    chilled: Mapped[bool] = _b()
    active: Mapped[bool] = _b(True)


class Client(Owned, Base):
    """A company whose goods this warehouse stores and ships, and what it pays. Not the same as a customer, who receives orders."""

    __tablename__ = "client"
    id: Mapped[int] = _id()
    code: Mapped[str] = mapped_column(String(20), index=True)
    name: Mapped[str] = _s(120)
    contact: Mapped[str] = _s(120)
    email: Mapped[str] = _s(254)
    street: Mapped[str] = _s(160)
    city: Mapped[str] = _s(80)
    state: Mapped[str] = _s(4)
    zip: Mapped[str] = _s(10)
    terms_days: Mapped[int] = _i(30)
    tax_pct: Mapped[float] = _f()
    rates: Mapped[dict] = mapped_column(JSON, default=dict)  # price by key, see rates.py
    active: Mapped[bool] = _b(True)
    since: Mapped[date] = mapped_column(Date)


class Sku(Owned, Base):
    __tablename__ = "sku"
    id: Mapped[int] = _id()
    code: Mapped[str] = mapped_column(String(40), index=True)
    name: Mapped[str] = _s(120)
    family: Mapped[str] = _s(60)
    kind: Mapped[str] = _s(6, "case")  # how it is picked: case | each
    zone: Mapped[str] = _s(12, "ambient")
    hazmat: Mapped[bool] = _b()
    per_case: Mapped[int] = _i(1)  # pick units in a case
    per_pallet: Mapped[int] = _i(48)  # pick units on a pallet
    l_in: Mapped[float] = _f(12)
    w_in: Mapped[float] = _f(10)
    h_in: Mapped[float] = _f(8)
    lb: Mapped[float] = _f(10)
    pallet_in: Mapped[float] = _f(50)  # height of a full pallet
    value: Mapped[float] = _f(10)
    shelf_days: Mapped[int] = _i()  # 0: does not expire
    abc: Mapped[str] = _s(1, "C")
    lines_day: Mapped[float] = _f()
    units_day: Mapped[float] = _f()
    history: Mapped[list] = mapped_column(JSON, default=list)  # units a day, oldest first
    supplier: Mapped[str] = _s(80)
    lead_days: Mapped[float] = _f(3)
    face_id: Mapped[int | None] = mapped_column(ForeignKey("location.id"), nullable=True, index=True)
    face_min: Mapped[int] = _i()
    face_max: Mapped[int] = _i()
    active: Mapped[bool] = _b(True)
    client_id: Mapped[int | None] = mapped_column(ForeignKey("client.id"), nullable=True, index=True)  # whose goods; none: the warehouse's own


class Kit(Owned, Base):
    """Sold under one code, put together at the packing table from products in stock."""

    __tablename__ = "kit"
    id: Mapped[int] = _id()
    code: Mapped[str] = mapped_column(String(40), index=True)
    name: Mapped[str] = _s(120)
    parts: Mapped[list] = mapped_column(JSON, default=list)  # [{sku_id, qty}]
    active: Mapped[bool] = _b(True)


class Stock(Owned, Base):
    """Some of one product, of one lot, in one place. On a pallet it is one license plate."""

    __tablename__ = "stock"
    id: Mapped[int] = _id()
    lpn: Mapped[str] = _s(24, index=True)
    sku_id: Mapped[int] = mapped_column(ForeignKey("sku.id"), index=True)
    location_id: Mapped[int] = mapped_column(ForeignKey("location.id"), index=True)
    qty: Mapped[int] = _i()
    real_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)  # what is really there when the record is wrong; only the simulation knows
    lot: Mapped[str] = _s(24)
    expiry: Mapped[date | None] = mapped_column(Date, nullable=True)
    received: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = _s(10, "available")  # available | hold | damaged | expired
    note: Mapped[str] = _s(200)


class Txn(Owned, Base):
    """Every change of stock: what, how many, where, who and why."""

    __tablename__ = "txn"
    id: Mapped[int] = _id()
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    kind: Mapped[str] = _s(12)  # receive | putaway | replen | pick | move | adjust | hold | ship | return
    sku_id: Mapped[int] = mapped_column(Integer, index=True)
    qty: Mapped[int] = _i()
    frm: Mapped[str] = _s(20)
    to: Mapped[str] = _s(20)
    ref: Mapped[str] = _s(40)
    actor: Mapped[str] = _s(120)
    lot: Mapped[str] = _s(24)  # for picks: which lot went into the order, so that a recall finds its customers


# ------------------------------------------------------------------ orders and trucks
class Customer(Owned, Base):
    __tablename__ = "customer"
    id: Mapped[int] = _id()
    code: Mapped[str] = mapped_column(String(20), index=True)
    name: Mapped[str] = _s(120)
    channel: Mapped[str] = _s(10, "store")  # store | wholesale | online
    priority: Mapped[int] = _i(1)  # 1 standard, 2 preferred, 3 key account
    min_shelf_days: Mapped[int] = _i()  # refuses stock with fewer days left
    route: Mapped[str] = _s(40)  # the truck it usually ships on
    street: Mapped[str] = _s(160)
    city: Mapped[str] = _s(80)
    state: Mapped[str] = _s(4)
    zip: Mapped[str] = _s(10)  # where it is delivered: the TMS prices by ZIP code


class Departure(Owned, Base):
    """One truck leaving at one time."""

    __tablename__ = "departure"
    id: Mapped[int] = _id()
    route: Mapped[str] = _s(40, index=True)
    carrier: Mapped[str] = _s(80)
    kind: Mapped[str] = _s(8, "truck")  # truck | parcel
    leaves: Mapped[datetime] = mapped_column(DateTime, index=True)
    door_id: Mapped[int | None] = mapped_column(ForeignKey("door.id"), nullable=True)
    status: Mapped[str] = _s(10, "open")  # open | departed
    left_at: Mapped[datetime | None] = _t()
    pallets: Mapped[int] = _i()
    tms_ref: Mapped[str] = _s(40)  # the load in the TMS, when connected
    held_min: Mapped[int] = _i()


class Order(Owned, Base):
    __tablename__ = "order"
    __table_args__ = (Index("ix_order_status", "company_id", "status"),)
    id: Mapped[int] = _id()
    number: Mapped[str] = mapped_column(String(40), index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customer.id"), index=True)
    ship_to: Mapped[str] = _s(120)
    address: Mapped[dict] = mapped_column(JSON, default=dict)  # street, city, state, zip when it is not the customer's own
    priority: Mapped[int] = _i(1)
    # future (not known yet) | open | working (released to the floor) | packed | shipped | hold | cancelled
    status: Mapped[str] = _s(10, "open")
    created: Mapped[datetime] = mapped_column(DateTime)
    departure_id: Mapped[int | None] = mapped_column(ForeignKey("departure.id"), nullable=True, index=True)
    due: Mapped[datetime] = mapped_column(DateTime, index=True)  # when its truck leaves
    promised: Mapped[datetime] = mapped_column(DateTime)  # the first truck it was meant for
    eta: Mapped[datetime | None] = _t()  # when the plan says it is ready to go
    released_at: Mapped[datetime | None] = _t()
    picked_at: Mapped[datetime | None] = _t()
    packed_at: Mapped[datetime | None] = _t()
    shipped_at: Mapped[datetime | None] = _t()
    missed: Mapped[bool] = _b()  # its truck left without it
    short: Mapped[bool] = _b()  # shipped, or will ship, with less than ordered
    pallets: Mapped[int] = _i()  # pallets staged
    cartons: Mapped[list] = mapped_column(JSON, default=list)
    kits: Mapped[list] = mapped_column(JSON, default=list)  # [{code, name, qty, parts}]; the parts are among the lines
    source: Mapped[str] = _s(10, "sample")  # sample | manual | upload | link
    ref: Mapped[str] = _s(60)
    note: Mapped[str] = _s(300)
    tms_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the shipment booked for it in the TMS
    tms_ref: Mapped[str] = _s(40)


class OrderLine(Owned, Base):
    __tablename__ = "order_line"
    id: Mapped[int] = _id()
    order_id: Mapped[int] = mapped_column(ForeignKey("order.id"), index=True)
    sku_id: Mapped[int] = mapped_column(ForeignKey("sku.id"), index=True)
    qty: Mapped[int] = _i()
    face_qty: Mapped[int] = _i()  # planned from the pick location
    pallet_qty: Mapped[int] = _i()  # planned as whole pallets
    short: Mapped[int] = _i()  # no stock for these now
    firm: Mapped[int] = _i()  # in tasks that are released, under way or done
    picked: Mapped[int] = _i()


class Inbound(Owned, Base):
    __tablename__ = "inbound"
    id: Mapped[int] = _id()
    number: Mapped[str] = mapped_column(String(40), index=True)
    supplier: Mapped[str] = _s(80)
    kind: Mapped[str] = _s(8, "po")  # po | return
    appt: Mapped[datetime] = mapped_column(DateTime, index=True)
    arrives: Mapped[datetime] = mapped_column(DateTime)  # when it really shows up; only the simulation knows
    arrived: Mapped[datetime | None] = _t()
    door_id: Mapped[int | None] = mapped_column(ForeignKey("door.id"), nullable=True)
    docked: Mapped[datetime | None] = _t()
    done: Mapped[datetime | None] = _t()
    status: Mapped[str] = _s(10, "due")  # due | waiting | unloading | received | cancelled
    lines: Mapped[list] = mapped_column(JSON, default=list)  # [{sku_id, qty, pallets, lot, expiry}]
    pallets: Mapped[int] = _i()
    left: Mapped[int] = _i()  # pallets still on the trailer
    chilled: Mapped[bool] = _b()
    source: Mapped[str] = _s(10, "sample")


# ------------------------------------------------------------------ people and work
class Worker(Owned, Base):
    __tablename__ = "worker"
    id: Mapped[int] = _id()
    code: Mapped[str] = mapped_column(String(20), index=True)
    name: Mapped[str] = _s(120)
    skills: Mapped[list] = mapped_column(JSON, default=list)  # best first
    shift_start: Mapped[int] = _i(360)  # minutes after midnight
    shift_end: Mapped[int] = _i(870)
    wage: Mapped[float] = _f(27)
    pace: Mapped[float] = _f(1.0)  # learned from finished work
    true_pace: Mapped[float] = _f(1.0)  # only the simulation knows
    x: Mapped[float] = _f()
    y: Mapped[float] = _f()
    aisle: Mapped[int] = _i()
    task_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    free_at: Mapped[datetime | None] = _t()
    off_on: Mapped[date | None] = mapped_column(Date, nullable=True)  # called in sick on this day
    extra_min: Mapped[int] = _i()  # overtime agreed for ``extra_on``
    extra_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    manual: Mapped[bool] = _b()  # a real person confirms this worker's tasks on the floor screen
    active: Mapped[bool] = _b(True)
    temp: Mapped[bool] = _b()


class Task(Owned, Base):
    __tablename__ = "task"
    __table_args__ = (Index("ix_task_status", "company_id", "status"),)
    id: Mapped[int] = _id()
    number: Mapped[str] = _s(16, index=True)
    kind: Mapped[str] = _s(12)  # receive | putaway | replen | pallet | case | each | pack | load | count | move
    skill: Mapped[str] = _s(8)
    status: Mapped[str] = _s(10, "planned")  # planned (may still change) | released | active | done | cancelled
    worker_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    fixed: Mapped[bool] = _b()  # a supervisor gave it to this person
    boost: Mapped[int] = _i()  # a supervisor moved it up (1) or down (-1)
    priority: Mapped[int] = _i(1)
    created: Mapped[datetime] = mapped_column(DateTime)
    due: Mapped[datetime | None] = _t()
    plan_start: Mapped[datetime | None] = _t()
    plan_end: Mapped[datetime | None] = _t()
    released_at: Mapped[datetime | None] = _t()
    start: Mapped[datetime | None] = _t()
    end: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    std_s: Mapped[float] = _f()  # what it should take, travel included
    actual_s: Mapped[float] = _f()
    feet: Mapped[float] = _f()  # walked during the task
    empty_ft: Mapped[float] = _f()  # walked to get to it
    units: Mapped[int] = _i()
    lines: Mapped[int] = _i()
    after: Mapped[list] = mapped_column(JSON, default=list)  # task ids that must finish first
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    why: Mapped[str] = mapped_column(Text, default="")


class Plan(Owned, Base):
    """One run of the planner: what set it off, what it changed and what that is worth."""

    __tablename__ = "plan"
    id: Mapped[int] = _id()
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    trigger: Mapped[str] = _s(200)
    auto: Mapped[bool] = _b(True)
    kpis: Mapped[dict] = mapped_column(JSON, default=dict)
    before: Mapped[dict] = mapped_column(JSON, default=dict)
    changes: Mapped[list] = mapped_column(JSON, default=list)  # [{kind, text, entity, entity_id}]
    seconds: Mapped[float] = _f()


class DayStat(Owned, Base):
    """One closed day, kept after its tasks are cleared."""

    __tablename__ = "day_stat"
    id: Mapped[int] = _id()
    day: Mapped[date] = mapped_column(Date, index=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)


# ------------------------------------------------------------------ billing the clients
class Invoice(Owned, Base):
    __tablename__ = "invoice"
    id: Mapped[int] = _id()
    number: Mapped[str] = mapped_column(String(24), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("client.id"), index=True)
    start: Mapped[date] = mapped_column(Date)
    end: Mapped[date] = mapped_column(Date)
    made: Mapped[date] = mapped_column(Date)
    due: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = _s(8, "draft", index=True)  # draft (follows its days and charges) | sent (fixed) | paid | void
    lines: Mapped[list] = mapped_column(JSON, default=list)  # [{key, label, unit, qty, price, amount, note}]
    subtotal: Mapped[float] = _f()
    tax: Mapped[float] = _f()
    total: Mapped[float] = _f()
    bill_to: Mapped[dict] = mapped_column(JSON, default=dict)  # the client as it was then
    sent_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    paid_on: Mapped[date | None] = mapped_column(Date, nullable=True)


class ClientDay(Owned, Base):
    """What was done and stored for one client on one closed day. Kept for good; see billing.py."""

    __tablename__ = "client_day"
    __table_args__ = (Index("ix_client_day", "company_id", "client_id", "day", unique=True),)
    id: Mapped[int] = _id()
    client_id: Mapped[int] = mapped_column(ForeignKey("client.id"))
    day: Mapped[date] = mapped_column(Date)
    qty: Mapped[dict] = mapped_column(JSON, default=dict)  # rate key -> how many
    prices: Mapped[dict] = mapped_column(JSON, default=dict)  # the price list of that day
    labor: Mapped[float] = _f()  # what the work cost, in dollars
    boxes: Mapped[float] = _f()  # and the boxes
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("invoice.id"), nullable=True, index=True)


class Charge(Owned, Base):
    """Extra work or a credit, typed in by hand."""

    __tablename__ = "charge"
    id: Mapped[int] = _id()
    client_id: Mapped[int] = mapped_column(ForeignKey("client.id"), index=True)
    day: Mapped[date] = mapped_column(Date)
    text: Mapped[str] = _s(200)
    qty: Mapped[float] = _f(1)
    unit: Mapped[str] = _s(20)
    price: Mapped[float] = _f()
    actor: Mapped[str] = _s(120)
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("invoice.id"), nullable=True, index=True)
