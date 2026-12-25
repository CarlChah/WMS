"use client";
import { useState } from "react";
import { Head, Loading, Open, Panel, Term, Tile, useAct, useLiveApi } from "@/components/ui";
import { fmtT, money, num } from "@/lib/api";

function Supplier({ s }: { s: any }) {
  const { run, busy } = useAct();
  const [q, setQ] = useState<Record<number, number>>({});
  const [open, setOpen] = useState(false);
  const n = (i: any) => q[i.id] ?? i.pallets;
  const pallets = s.items.reduce((a: number, i: any) => a + n(i), 0);
  const cost = s.items.reduce((a: number, i: any) => a + (i.cost / Math.max(1, i.pallets)) * n(i), 0);
  const rows = open ? s.items : s.items.slice(0, 5);
  return (
    <Panel title={s.supplier} side={<><span className="small muted">{num(pallets)} pallets, {money(cost)}, {num(s.lead_days, 0)} day{s.lead_days === 1 ? "" : "s"}</span>
      <button className="btn sm primary" disabled={busy || !pallets} onClick={() => run("/api/reorder", { supplier: s.supplier, items: s.items.filter((i: any) => n(i) > 0).map((i: any) => ({ sku_id: i.id, pallets: n(i) })) }, (r) => `${r.number} is booked for ${fmtT(r.appt)}, ${r.pallets} pallets.`)}>Order this</button></>} tight>
      <table><thead><tr><th>Product</th><th className="num">On hand</th><th className="num">Coming</th><th className="num">Days left</th><th className="num">Pallets</th></tr></thead><tbody>{rows.map((i: any) => (
        <tr key={i.id}><td><Open kind="sku" id={i.id}>{i.name}</Open><div className="muted tiny">{i.why}</div></td><td className="num">{num(i.on_hand)}</td><td className="num">{num(i.coming)}</td><td className="num" style={{ color: i.days_left != null && i.days_left < i.lead_days ? "var(--bad2)" : undefined }}>{num(i.days_left, 1)}</td>
          <td className="num"><input type="number" min={0} max={999} style={{ width: 76, height: 30, textAlign: "right" }} aria-label={`Pallets of ${i.name}`} value={n(i)} onChange={(e) => setQ({ ...q, [i.id]: Math.max(0, Math.round(Number(e.target.value) || 0)) })} /></td></tr>))}</tbody></table>
      {s.items.length > 5 && <div className="pb"><button className="btn sm" onClick={() => setOpen(!open)}>{open ? "Show fewer" : `Show all ${s.items.length}`}</button></div>}
    </Panel>
  );
}

export default function Reorder() {
  const { data, error } = useLiveApi<any[]>("/api/reorder", 20000);
  if (!data) return <div className="page"><Loading error={error} what="what to order" /></div>;
  const sum = (f: (s: any) => number) => data.reduce((a, s) => a + f(s), 0);
  return (
    <div className="page">
      <Head title="Reordering">What to buy today so nothing runs out before the next delivery. The <Term t="Reorder point">order point</Term> covers sales until the goods arrive plus <Term t="Safety stock">safety stock</Term> for busy days. Ordering here books the delivery at the dock; it does not send anything to the supplier.</Head>
      <div className="grid g4" style={{ marginBottom: 14 }}>
        <Tile label="Products to order" value={num(sum((s) => s.items.length))} /><Tile label="Suppliers" value={num(data.length)} /><Tile label="Pallets" value={num(sum((s) => s.pallets))} /><Tile label="Value" value={money(sum((s) => s.cost))} />
      </div>
      {sum((s) => s.best) > sum((s) => s.pallets) && <div className="note" style={{ marginBottom: 14 }}>{data[0].room >= sum((s) => s.pallets)
        ? <>Fewer, larger deliveries would be cheapest ({num(sum((s) => s.best))} pallets), but <Term t="Reserve">reserve</Term> has room for about {num(data[0].room)} when they arrive. The quantities below fit.</>
        : <><Term t="Reserve">Reserve</Term> has room for about {num(data[0].room)} pallets when these arrive. The quantities below are the least that keeps every product in stock, and that is still more than fits. Order the most urgent ones first, or spread the deliveries.</>}</div>}
      <div className="grid g2 stack" style={{ alignItems: "start" }}>{data.map((s) => <Supplier key={s.supplier} s={s} />)}</div>
      {!data.length && <div className="panel empty">Nothing is below its order point.</div>}
    </div>
  );
}
