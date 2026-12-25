/**
 * The staff menu, in one place. The top bar, the phone menu and the search box all read this list,
 * so a new screen needs one line here: put it in the group a warehouse manager would look under.
 */
export type NavItem = { href: string; label: string; hint: string; words?: string };
export type NavGroup = { id: string; label: string; items: NavItem[] };

export const MENU: NavGroup[] = [
  {
    id: "operations", label: "Operations", items: [
      { href: "/", label: "Control tower", hint: "The floor right now, and what needs you", words: "home map live alerts dashboard kpi" },
      { href: "/orders", label: "Orders", hint: "Every order, and what a new one does to the plan", words: "customers sales add new order rush hold cancel" },
      { href: "/customers", label: "Customers", hint: "Who you ship to: address, truck route, priority and shelf life", words: "accounts ship to address stores buyers route" },
      { href: "/plan", label: "Picking plan", hint: "When to pick, how to pick, and who picks what", words: "schedule gantt wave batch zone release streaming optimizer" },
      { href: "/trial", label: "Try a day", hint: "Run the rest of the day with other rules, people or orders, and compare", words: "what-if simulation scenario compare experiment lab" },
      { href: "/tasks", label: "Tasks", hint: "Every job on the floor: assign, move up, cancel", words: "work queue refill putaway pack load" },
    ],
  },
  {
    id: "docks", label: "Docks", items: [
      { href: "/inbound", label: "Receiving", hint: "Deliveries, doors, putaway and cross-docking", words: "inbound po purchase order appointment unload returns" },
      { href: "/shipping", label: "Shipping", hint: "Outbound trucks, what is on them, and boxes", words: "outbound departures loads cartons parcel carrier" },
    ],
  },
  {
    id: "stock", label: "Stock", items: [
      { href: "/stock", label: "Inventory", hint: "What you have, where it is and when it runs out", words: "products sku lot expiry adjust reorder" },
      { href: "/storage", label: "Where to store", hint: "Which product belongs in which location, and what a move saves", words: "slotting locations heat map pick face putaway" },
      { href: "/kits", label: "Kits", hint: "Sets put together at packing, and how many can be made now", words: "kitting bundle set gift assembly bom" },
      { href: "/inspect", label: "Inspect and recall", hint: "Returns and held stock to decide on, and where a lot went", words: "returns quarantine hold damaged expired recall lot trace quality" },
      { href: "/counts", label: "Counting", hint: "Cycle counts, and how right the records are", words: "accuracy cycle count audit" },
      { href: "/reorder", label: "Reordering", hint: "What to buy today, from whom, and how much", words: "replenishment purchase supplier safety stock" },
    ],
  },
  {
    id: "people", label: "People", items: [
      { href: "/labor", label: "Labor plan", hint: "Work against people for today and the week ahead", words: "staffing shift overtime forecast what-if call out" },
      { href: "/performance", label: "Performance", hint: "Actual against standard time, person by person", words: "productivity engineered standards utilization" },
    ],
  },
  {
    id: "reports", label: "Reports", items: [
      { href: "/reports", label: "Results", hint: "Service, cost and labor, day by day", words: "kpi on time cost per order trend export csv" },
      { href: "/billing", label: "Client billing", hint: "What companies pay you for storing and handling their goods, and their invoices", words: "3pl clients invoice rates prices storage fees charge accounts receivable minimum" },
      { href: "/activity", label: "Activity log", hint: "Everything that happened, and who did it", words: "events history audit" },
    ],
  },
  {
    id: "setup", label: "Setup", items: [
      { href: "/data", label: "Your data", hint: "Load your own products, stock and orders from Excel", words: "upload excel template import csv" },
      { href: "/rules", label: "Rules and standards", hint: "How the planner decides, and how long work should take", words: "settings weights costs wage labor standards" },
      { href: "/connections", label: "Connections", hint: "Your TMS, online shop or ERP", words: "api key integration tms transport carrier" },
      { href: "/team", label: "Team", hint: "Invite people and open floor screens", words: "users invite access roles account phone scanner" },
      { href: "/learn", label: "How it works", hint: "The decisions explained, and warehouse terms in plain words", words: "help glossary guide" },
    ],
  },
];

export const menuFor = (_guest: boolean): NavGroup[] => MENU;
export const groupOf = (path: string) => MENU.find((g) => g.items.some((i) => i.href === path));
