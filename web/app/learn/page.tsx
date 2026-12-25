"use client";
import Link from "next/link";
import { useState } from "react";
import { Head, Panel } from "@/components/ui";
import { useLive } from "@/lib/live";

const DECISIONS: { q: string; a: string; href: string; go: string }[] = [
  { q: "When to pick", a: "Every order has a cut-off: the time its truck leaves, less the time to wrap, stage and load. The planner works back from there. Trips are handed out about twenty minutes before somebody can start them, so late orders can still join.", href: "/plan?tab=when", go: "See the next releases" },
  { q: "How to pick", a: "Orders that share aisles and leave at about the same time go on one trip. The planner starts from the closest pairs, then keeps moving orders between trips and trying again while there is computing time left. Each trip gets the shortest of five known walking routes.", href: "/plan?tab=how", go: "Compare the methods" },
  { q: "Who picks it", a: "Each trip goes to the person who can do it, is near, and is free in time, at the pace they have really worked. Lift drivers get a refill on the way back from a putaway. The cost of a missed truck is weighed against the cost of a longer walk.", href: "/plan", go: "See the schedule" },
  { q: "Where to store", a: "The real trips of the last days are walked again with products in other places. A swap is kept when the walking it saves over the coming months is worth more than the work of moving.", href: "/storage", go: "See better locations" },
  { q: "When to refill", a: "A pick location is refilled before the planned trips empty it, not after. A refill that a trip waits for goes first; the others are done when a lift driver is near.", href: "/tasks", go: "See the tasks" },
  { q: "Which door, which pallet first", a: "Trucks get the door and time that cost the least waiting and driving. A truck with stock an order waits for comes first, and that pallet skips storage.", href: "/inbound", go: "See the docks" },
  { q: "How many people", a: "The work in the orders and the forecast is turned into hours by kind and by hour. A mathematical model then finds the best place for everybody on shift, and says where hours are missing.", href: "/labor", go: "See the labor plan" },
  { q: "What clients pay", a: "If you store goods for other companies, every pallet location is counted at midnight and every pallet, case and order is counted when the work is done. The invoice adds up days that are on no other invoice, so nothing is billed twice or forgotten.", href: "/billing", go: "See client billing" },
  { q: "What to order", a: "Four weeks of sales set the average and how much it swings. The order point covers the days until delivery plus safety stock for the availability you ask for.", href: "/reorder", go: "See what to order" },
];

export default function Learn() {
  const { meta } = useLive();
  const [q, setQ] = useState("");
  const terms = Object.entries((meta?.glossary || {}) as Record<string, string>).filter(([k, v]) => `${k} ${v}`.toLowerCase().includes(q.toLowerCase()));
  return (
    <div className="page">
      <Head title="How it works">The questions a warehouse answers all day, and how this system answers them.</Head>
      <Panel title="What happens when an order comes in">
        <ol className="ink2" style={{ margin: 0, paddingLeft: 20, display: "grid", gap: 6 }}>
          <li>Stock is promised to it, the soonest to expire first. If something is missing you hear it at once, with the delivery that brings it.</li>
          <li>It gets the next truck on its route that it can make.</li>
          <li>Work that is already in somebody&apos;s hands stays as it is. Everything else is planned again, usually in under half a second. A small order may even join a trip that is under way, if the picker has not passed its aisle yet.</li>
          <li>You see what changed and why: which trip it joined, how much walking that added, and whether any other order became later.</li>
        </ol>
        <div className="mt"><Link className="btn sm primary" href="/orders?new=1">Try it with a new order</Link></div>
      </Panel>
      <div className="grid g2 stack mt">{DECISIONS.map((d) => <section key={d.q} className="panel pb"><h3 style={{ marginBottom: 6 }}>{d.q}</h3><p className="ink2 small">{d.a}</p><Link className="btn sm" href={d.href}>{d.go}</Link></section>)}</div>
      <div className="mt"><Panel title="Warehouse terms in plain words" side={<input type="search" placeholder="Find a term" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 200, height: 32 }} />}><dl className="kv" style={{ gridTemplateColumns: "minmax(120px,200px) 1fr", gap: "10px 16px" }}>{terms.map(([k, v]) => <div key={k} style={{ display: "contents" }}><dt style={{ color: "var(--ink)" }}>{k}</dt><dd className="ink2">{v}</dd></div>)}</dl></Panel></div>
    </div>
  );
}
