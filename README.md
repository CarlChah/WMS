# Gehirn WMS

A warehouse management system that decides: when to pick, how to pick, where to store, who does what next, and how many
people to have in. When something changes, such as a new order, a late truck or a call-out, it plans everything that is
not yet on the floor again and says what moved and why.

It comes with a sample company, **Bayline Supply**, on made-up data, so everything runs with one command.

![Control tower](docs/img/control-tower.png)

| Picking plan | Where to store |
|---|---|
| ![Picking plan](docs/img/picking-plan.png) | ![Where to store](docs/img/where-to-store.png) |

| Labor plan | Orders |
|---|---|
| ![Labor plan](docs/img/labor.png) | ![Orders](docs/img/orders.png) |

## What it does

| Area | What you get |
| --- | --- |
| **Control tower** | The floor live on a map, what leaves next, problems with ready-made answers, what the planner just changed |
| **Orders** | Add an order and see, before saving, when it will be ready, whose trip it joins and what it does to every other order. Rush, hold, cancel, move to another truck |
| **Picking plan** | Who picks what and when. Compares picking one order at a time, batches, carts and zones on today's own orders |
| **Try a day** | Runs the rest of the day twice in a private copy, as it is and with other rules, people, volume or truck times, and compares |
| **Release by hand** | Work goes to the floor at the best moment by itself. A whole truck or a few chosen orders can also be released at once |
| **On paper** | Work sheets for people without a phone, packing slips, shipping labels and location labels, with barcodes any warehouse scanner reads |
| **Customers** | Address, truck route, priority and shelf life rule of everyone you ship to, typed in or from a file |
| **Kits** | Sets sold under one code. Their parts are reserved and picked, and the packer is told what to put together |
| **Inspect and recall** | Returns and held stock to decide on, those that orders wait for first. Trace a lot to every customer and stop the rest with one button |
| **Bill clients** | For goods stored for other companies: each client has its own products and prices. Storage is counted every midnight, receiving, picking, packing and shipping as they happen, and every month becomes an invoice to print or save as PDF. Also what each client leaves after labor and boxes |
| **Tasks** | Every job on the floor in the order it will be done. Give one to a person or move it up. Lift drivers get a second job on the way back |
| **Receiving and shipping** | Doors for arriving trucks, putaway locations with reasons, pallets straight across the dock for orders that wait, boxes chosen for the lowest cost |
| **Stock** | Lots, expiry, refills, full history of each product, cycle counts chosen by risk, reorder points and quantities |
| **Where to store** | Which product belongs in which pick location, what the move saves and when it pays back |
| **Labor** | Work against people hour by hour, who should switch jobs and when, what-if for call-outs and volume, performance against standards |
| **Floor screen** | A page for a phone or scanner: one task at a time, confirm, report a shortage |
| **Results** | On time, complete, cost per order, walking saved, all as CSV too |
| **Your data** | Drop in the exports you have, Excel or CSV. Sheets and columns are recognized, and can be corrected on screen. Only orders are needed |
| **Connections** | Books trucks in the GehirnTruckOp TMS, and takes orders from a shop or ERP |

## Run it

On a Mac, with nothing installed first, paste this in Terminal (it is in Applications, Utilities):

```bash
curl -fsSL https://raw.githubusercontent.com/CarlChah/WMS/main/start.sh | bash
```

It sets everything up in one folder, `~/Gehirn-WMS`, and opens the app. The same line starts it again later, brings it up
to date and keeps your data. Press Control and C in that window to stop it. Deleting the folder removes everything.

With Docker:

```bash
docker compose up --build
```

Open <http://localhost:3000> and choose the demo, or create an account. The API describes itself at <http://localhost:8000/docs>.

Without Docker (Python 3.11+ and Node 20+):

```bash
make setup      # once
make api        # terminal 1: API on :8000 with a SQLite file
make web        # terminal 2: web app on :3000
make test
```

To put it online, open Render, choose New, Blueprint, and pick this repository: [`render.yaml`](render.yaml) creates the
API, the web app and the database. It deploys the `main` branch. The comments in that file say what it costs (about $6.30 a month).

## Your own warehouse

Open **Your data** and drop in what you have: the product list and the order lines from your shop, ERP or accounting
program, as Excel or CSV, one file or several. Sheets and columns are recognized by their headings ("Item #", "SKU" and
"Part number" are the same thing), and the screen shows how every column was read so you can correct it. Only orders are
needed. Missing products, pallet sizes, racks, people and trucks are filled in with something sensible, and the check says
which. Nothing is saved until you press Load.

Orders that come in later are added by hand, from a CSV or Excel file on the Orders screen, or by another system.

**Setup, Your data** has a template workbook that is already filled in with a small example.

1. Fill in *Products* and *Orders*. Every other sheet (stock, locations, customers, trucks, people, deliveries, rules) is optional.
   What is left out gets a sensible default, and the screen lists what was assumed.
2. Upload it. Column names from other systems, such as SKU or Qty, are understood. Problems are listed by sheet and row, in plain words.
3. Load it. The sample is kept and you can go back to it.

While you try things out the clock is simulated: people "do" their tasks at the pace of the labor standards unless somebody
confirms them on the floor screen.

**Going live.** Once your workbook is loaded, *Go live now* on the same screen starts it for real: the clock on the wall, nothing
made up, and work only for people who have the floor screen open on their phone. The office can confirm work done from paper on the
Tasks screen, trucks arrive and leave when somebody says so, and the system asks about a truck that should have left. Leaving live
mode erases what was recorded, so export it first.

## The TMS

**Setup, Connections**: paste a customer portal link from the TMS and the ZIP code of the warehouse. All orders for one address
on one truck become one shipment; price a stop or the whole truck, choose the service, book, and follow where it is. The warehouse
acts as one of the TMS's customers, so the TMS needs no change.

Other programs use an access key: `POST /api/link/orders`, `GET /api/link/orders/{ref}`, `GET /api/link/stock`,
`GET /api/link/departures`, `POST /api/link/inbound`.

## Accounts

Each company sees only its own data. The **owner** also manages the team and keys, a **manager** runs the warehouse, an
**associate** sees only the floor screen. The demo makes a private copy that can be saved to an account.

## How it decides

| Decision | Method |
| --- | --- |
| Which orders to pick together | Start each trip from the most urgent order, add the ones that cost the least extra walking and still make their truck, then move orders between trips while the walk gets shorter |
| Walking path | Shortest route through the aisles; S-shape, return and largest gap to compare with |
| When, and who | Whoever becomes free gets the task that matters most: how close it is to missing a truck, how far away, how long. The schedule is then improved while time allows |
| Release | Work goes to the floor in small steps, so most of it can still change |
| Where to put a pallet | The location with the lowest cost of putting away, getting it back, fit, and using up good space |
| Slotting | Tries moves and swaps on the trips real orders make; keeps the ones that save more than they cost |
| Staffing | An integer program (HiGHS) by hour: cover the work with qualified people, then switch people as little as possible |

`engine/` holds this logic with no web or database code, `api/` the service, `web/` the screens. [PLAN.md](PLAN.md) has the
status, the choices made and what comes next.
