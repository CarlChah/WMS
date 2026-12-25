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
| `web/` | Screens | |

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
- [ ] API routes
- [ ] Screens
- [ ] Your own data by Excel
- [ ] TMS connection
- [ ] Tests, Docker, hosting file, README

## Choices made without asking (all easy to change)

- Name on screen: Gehirn WMS. Sample company: Bayline Supply.
- Roles: owner, manager, associate. An associate only sees the floor screen.
- Simulated clock like the TMS, so the demo is alive; tasks can also be confirmed by real people on the floor screen.
