"use client";
import { useEffect, useState } from "react";
import NewOrder from "@/components/NewOrder";
import OrderFile from "@/components/OrderFile";
import { useDetail } from "@/components/detailctx";
import { Chip, Head, Loading, Risk, useAct, useLiveApi } from "@/components/ui";
import { CHANNEL, PRIORITY, download, fmtT, num } from "@/lib/api";
import { useLive } from "@/lib/live";

const STAGES: [string, string][] = [["active", "Not shipped"], ["open", "Open"], ["working", "Being picked"], ["packed", "Packed"], ["loaded", "Loaded"], ["hold", "On hold"], ["shipped", "Shipped"], ["all", "All"]];
const PAGE = 100;

export default function Orders() {
  const { meta, toast } = useLive();
  const { open } = useDetail();
  const [f, setF] = useState({ status: "active", q: "", channel: "", route: "", risk: "", sort: "due" });
  const [page, setPage] = useState(0);
  const [adding, setAdding] = useState(false);
  const [filing, setFiling] = useState(false);
  const [sel, setSel] = useState<Set<number>>(new Set());
  const { run, busy } = useAct();
  useEffect(() => {
    const p = new URLSearchParams(window.location.search);
    if (p.get("q")) setF((x) => ({ ...x, q: p.get("q")!, status: "all" }));
    if (p.get("new")) setAdding(true);
  }, []);
  const set = (k: keyof typeof f, v: string) => { setF({ ...f, [k]: v }); setPage(0); setSel(new Set()); };
  const toggle = (id: number) => { const s = new Set(sel); if (!s.delete(id)) s.add(id); setSel(s); };
  const qs = Object.entries(f).filter(([, v]) => v).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");
  const { data, error } = useLiveApi<any>(`/api/orders?${qs}&limit=${PAGE}&offset=${page * PAGE}`);
  const c = data?.counts || {};
  const n = (s: string) => (s === "all" ? Object.values(c as Record<string, number>).reduce((a, b) => a + b, 0) : s === "active" ? ["open", "working", "packed", "loaded", "hold"].reduce((a, k) => a + (c[k] || 0), 0) : c[s] || 0);
  return (
    <div className="page">
      <Head title="Orders" actions={<><button className="btn" onClick={() => download("/api/data/export/orders.csv", "orders.csv").catch((e) => toast(e.message, true))}>Download as CSV</button><button className="btn" onClick={() => setFiling(true)}>From a file</button><button className="btn primary" onClick={() => setAdding(true)}>New order</button></>}>
        Every order with the truck it goes on and when it will be ready. Adding, rushing or cancelling one plans the floor again at once.</Head>
      <div className="tabs" role="tablist">{STAGES.map(([k, l]) => <button key={k} role="tab" aria-selected={f.status === k} className={"pill" + (f.status === k ? " on" : "")} onClick={() => set("status", k)}>{l}<span className="filters count" style={{ margin: 0 }}>{num(n(k))}</span></button>)}</div>
      <div className="filters">
        <input type="search" placeholder="Order, customer or reference" value={f.q} onChange={(e) => set("q", e.target.value)} />
        <select className="pillsel" aria-label="Kind of customer" value={f.channel} onChange={(e) => set("channel", e.target.value)}><option value="">All customers</option>{Object.entries(CHANNEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <select className="pillsel" aria-label="Route" value={f.route} onChange={(e) => set("route", e.target.value)}><option value="">All routes</option>{meta?.routes.map((r: any) => <option key={r.route}>{r.route}</option>)}</select>
        <select className="pillsel" aria-label="Problems" value={f.risk} onChange={(e) => set("risk", e.target.value)}><option value="">With and without problems</option><option value="late">Late</option><option value="short">Stock missing</option></select>
        <select className="pillsel" aria-label="Sort" value={f.sort} onChange={(e) => set("sort", e.target.value)}><option value="due">First to leave</option><option value="priority">Priority first</option><option value="newest">Newest first</option></select>
      </div>
      <div className="panel"><div className="scroll">
        {!data ? <Loading error={error} what="orders" /> :
          <table>
            <thead><tr><th style={{ width: 36 }}><input type="checkbox" aria-label="Choose all on this page" checked={data.orders.length > 0 && data.orders.every((o: any) => sel.has(o.id))} onChange={(e) => setSel(e.target.checked ? new Set(data.orders.map((o: any) => o.id)) : new Set())} /></th><th>Order</th><th>Customer</th><th>Leaves</th><th>Ready</th><th className="num">Lines</th><th className="num">Units</th><th>Status</th><th>On time</th></tr></thead>
            <tbody>
              {data.orders.map((o: any) => (
                <tr key={o.id} className="click" onClick={() => open("order", o.id)} tabIndex={0} onKeyDown={(e) => e.key === "Enter" && e.target === e.currentTarget && open("order", o.id)}>
                  <td onClick={(e) => e.stopPropagation()}><input type="checkbox" aria-label={`Choose ${o.number}`} checked={sel.has(o.id)} onChange={() => toggle(o.id)} /></td>
                  <td className="mono nowrap">{o.number}{o.priority === 3 && <div className="tiny" style={{ color: "var(--warn2)" }}>{PRIORITY[3]}</div>}</td>
                  <td>{o.customer}{o.ship_to && o.ship_to !== o.customer && <div className="muted tiny">{o.ship_to}</div>}</td>
                  <td className="nowrap"><span className="mono">{fmtT(o.due)}</span><div className="muted tiny">{o.route}</div></td>
                  <td className="mono nowrap">{fmtT(o.eta)}</td>
                  <td className="num">{num(o.lines)}</td><td className="num">{num(o.units)}</td>
                  <td><Chip s={o.status} /></td>
                  <td className="nowrap">{o.status === "cancelled" ? "" : <Risk risk={o.status === "shipped" ? (o.missed ? "missed" : "ok") : o.risk} />}{o.short && <> <Risk risk="short" /></>}</td>
                </tr>))}
              {!data.orders.length && <tr><td colSpan={9} className="empty">No orders match. {f.q || f.channel || f.route || f.risk ? "Clear a filter to see more." : "New ones show up here by themselves."}</td></tr>}
            </tbody>
          </table>}
      </div>
        {data && data.total > PAGE && <div className="row pb"><button className="btn sm" disabled={!page} onClick={() => setPage(page - 1)}>Earlier</button><span className="small muted">{num(page * PAGE + 1)} to {num(Math.min(data.total, (page + 1) * PAGE))} of {num(data.total)}</span><button className="btn sm" disabled={(page + 1) * PAGE >= data.total} onClick={() => setPage(page + 1)}>Later</button></div>}
      </div>
      {sel.size > 0 && <div className="savebar wrap"><span>{num(sel.size)} order{sel.size === 1 ? "" : "s"}</span>
        <button className="btn sm primary" disabled={busy} onClick={async () => { if (await run("/api/release", { order_ids: [...sel] }, (r) => `${num(r.trips)} trip${r.trips === 1 ? "" : "s"} released${r.extra ? `, with ${num(r.extra)} more order${r.extra === 1 ? "" : "s"} that share them` : ""}.`)) setSel(new Set()); }}>Release to the floor now</button>
        <a className="btn sm" href={`/print?what=slips&ids=${[...sel].join(",")}`} target="_blank" rel="noreferrer">Packing slips</a>
        <a className="btn sm" href={`/print?what=labels&ids=${[...sel].join(",")}`} target="_blank" rel="noreferrer">Labels</a>
        <button className="btn sm" onClick={() => setSel(new Set())}>Clear</button></div>}
      {adding && <NewOrder onClose={() => setAdding(false)} />}
      {filing && <OrderFile onClose={() => setFiling(false)} />}
    </div>
  );
}
