# Plan

What this project is, what is done, and what comes next. Keep it current: whoever picks the work up reads this first.

## Goal

A warehouse management system for a business that wants better warehouse decisions: when to pick, how to pick, where to
store, who does what next, how many people to have in. It works like the big suites (Manhattan and the like) but leaves
out warehouse design. When anything changes, for example a new order, everything not yet on the floor is planned again
and the screen says what moved and why.

Same recipe as the TMS (github.com/CarlChah/TMS): a pure Python engine, a FastAPI service, a Next.js site, a live
simulated warehouse with sample data, a guest demo and company accounts, upload of your own data by Excel.

## Layout

| Folder | What | Notes |
| --- | --- | --- |
| `engine/` | Decision logic, no web or database code | `routing` `batching` `allocation` `schedule` `putaway` `slotting` `labor` `dock` `cartonize` `stock` `standards` |
| `api/app/` | Service | `planner.py` makes the plan, `floor.py` runs the clock and does the tasks, `ops.py` opens days and orders, `world.py` holds live state |
| `web/` | Screens | menu in `lib/nav.ts`, side panels in `components/details.tsx` |

## Where the ideas came from

| Source | Used for |
| --- | --- |
| TMS | sign-in, companies kept apart, database helpers, look and feel, Excel upload pattern |
| Warehouse-Simulator- | walking routes, batch and zone picking, labor standards, slotting method |
| Automated-Trucking-Inbound-Dock | door choice for inbound trucks, unloading times |
| Pre-Slot | sending arriving pallets straight across the dock when an order needs them |

## Status

- [x] Engine with tests
- [x] Data model, sign-in, sample warehouse
- [x] Live clock and planner: releases, replans, joins new orders to trips under way
- [x] API routes
- [x] 25 office screens, desktop and phone, and the floor screen
- [x] Your own data by Excel: template, check, upload, go back to the sample
- [x] Live mode: real clock, people confirm their own work (`services.live`, `floor.catch_up`)
- [x] Silent floor phones: the simulation takes over after 5 minutes; for real, the office is asked and nothing is taken away
- [x] Inspection of returns and held stock, lot tracing and recalls (`/inspect`, `Txn.lot`). A held pallet is not taken even if its task was already released
- [x] Release by hand: a whole truck (Picking plan) or chosen orders (Orders)
- [x] Audit test: every unit of a day balances (`test_a_day_adds_up`). It found and now guards against orders opened twice
- [x] On paper (`print_api.py`, `/print`): work sheets, packing slips, 4 x 6 shipping labels, location labels. Code 128 checked with a separate reader at 203 and 300 dpi
- [x] Orders from a CSV or Excel file during the day (`orders.bring_in`)
- [x] Uploads understand ordinary exports: several files, other sheet and column names, products made from the orders (`intake.py`); a wrong column is corrected on the Data screen
- [x] Orders wait for the truck of their own day, and orders without stock stay on the alert list until solved
- [x] Try a day: the rest of the day run twice in an in-memory copy (`trial.py`)
- [x] TMS connection: price and book stops or whole trucks through a customer portal link, tried against a local copy of the TMS
- [x] API tests on SQLite and PostgreSQL, Docker files, CI (all pass on GitHub), README
- [x] Customers and products added or changed while it runs, one by one or from a file (`records.py`, `/customers`, Inventory). New ones are also kept in the saved upload
- [x] Street addresses on customers and on single orders (`address.py`), on labels and slips, and a stop of their own in TMS booking
- [x] Kits (`kits.py`, `/kits`): parts become order lines when the order comes in, packing gets the time and the instructions
- [x] A person on the floor can report a location: it is counted soon, or the office gets an alert
- [x] Usability review of every screen on desktop and phone, and of the main jobs by keyboard. Rows that open something use `press()`, side panels keep the focus (`ui.tsx`), charts draw at their real width (`useWidth`)
- [x] Reordering suggests no more pallets than reserve has room for
- [x] Client billing for goods stored for others (`billing.py`, `rates.py`, `/billing`): a product belongs to a client; `close_day` at midnight keeps the quantities, prices and labor cost of the day (`ClientDay`); an invoice adds up days that are on no other invoice. Drafts follow price changes, sent invoices are fixed. Nothing is emailed
- [x] `start.sh`: one line in Terminal runs everything on a Mac, tried on GitHub's Macs (`mac.yml`). Carl tries it this way before it goes online
- [ ] Online on Render: `render.yaml` is written (paid database, about $6.30 a month, Carl agreed 2026-12-25) but has not been used yet

## Next, best first

1. A sign-in for clients, who then see only their own stock, orders and invoices. Invoices sent to QuickBooks.
2. Carrier rates and tracking numbers on parcel labels. Needs a carrier account, so Carl decides.
3. Kits with case-picked parts, and kits made ahead into stock. Worth it only if a customer sells many kits.

## Working on it

`make test` runs everything. Anything that changes live data goes through `core.change()`, which locks, plans again and tells
open screens. A database column added to a model is added to an existing database at start (`db.py`).

## Choices made without asking (all easy to change)

- Billing: an order with goods of two clients counts as an order for each. A product that changes hands is billed to the new client from that day. Example prices are only filled in when asked for.
- Name on screen: Gehirn WMS. Sample company: Bayline Supply.
- Roles: owner, manager, associate. An associate only sees the floor screen.
- Simulated clock like the TMS, so the demo is alive; tasks can also be confirmed by real people on the floor screen.
