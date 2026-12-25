"use client";
import { useState } from "react";
import { Head, Loading, Open, Panel, useAct, useLiveApi } from "@/components/ui";
import { apiBase, fmtT, money, num } from "@/lib/api";

const label = (o: any) => `${o.mode === "FTL" ? "Own truck" : "Shared truck"}${o.service === "expedited" ? ", faster" : ""}`;
const names = (os: any[]) => os[0].number + (os.length > 1 ? ` and ${os.length - 1} more` : "");

/** One outbound truck: price every stop, then book them one by one or all at the lowest price. */
function Departure({ d, onDone }: { d: any; onDone: () => void }) {
  const { run, busy } = useAct();
  const [q, setQ] = useState<Record<number, any>>({});
  const [zip, setZip] = useState<Record<number, string>>({});
  const [step, setStep] = useState("");
  const ids = (s: any) => s.orders.map((o: any) => o.id);
  const price = async (s: any) => { const r = await run("/api/tms/quote", { order_ids: ids(s), zip: zip[s.customer_id] || "" }); if (r) setQ((x) => ({ ...x, [s.customer_id]: { ...r, n: s.orders.length, pick: r.options[0]?.key } })); return r; };
  const book = async (s: any, quiet = false) => { const x = q[s.customer_id]; return run("/api/tms/book", { order_ids: ids(s), quote_id: x.quote_id, option: x.pick }, quiet ? undefined : (r) => `Booked as ${r.tms_ref}, ${money(r.price)}.`); };
  const known = (s: any) => q[s.customer_id]?.n === s.orders.length && q[s.customer_id];
  const ready = d.stops.filter(known);
  const total = ready.reduce((a: number, s: any) => a + (q[s.customer_id].options.find((o: any) => o.key === q[s.customer_id].pick)?.total || 0), 0);
  const all = async (what: string, list: any[], f: (s: any) => Promise<any>) => { for (const [i, s] of list.entries()) { setStep(`${what} ${i + 1} of ${list.length}`); if (!(await f(s))) break; } setStep(""); onDone(); };
  const open = d.stops.filter((s: any) => !known(s) && (s.zip || zip[s.customer_id]));
  return (
    <Panel title={`${d.route}, ${fmtT(d.leaves)}`} tight side={step ? <span className="muted small">{step}</span> : <span className="row">
      {open.length > 0 && <button className="btn sm" disabled={busy} onClick={() => all("Pricing", open, price)}>Price {open.length === 1 ? "the stop" : `all ${open.length} stops`}</button>}
      {ready.length > 0 && <button className="btn sm primary" disabled={busy} onClick={() => window.confirm(`Book ${ready.length} shipment${ready.length > 1 ? "s" : ""} for ${money(total)}?`) && all("Booking", ready, (s) => book(s, true))}>Book {ready.length} for {money(total)}</button>}</span>}>
      <table><thead><tr><th>Stop</th><th>Orders</th><th>Service</th><th className="num">Price</th><th /></tr></thead><tbody>{d.stops.map((s: any) => { const x = known(s); const o = x && x.options.find((k: any) => k.key === x.pick); return (
        <tr key={s.customer_id}><td>{s.customer}<div className="muted tiny">{s.city && `${s.city} ${s.state} `}{s.zip || <input type="text" inputMode="numeric" maxLength={5} placeholder="ZIP code" aria-label={`ZIP code of ${s.customer}`} style={{ width: 100 }} value={zip[s.customer_id] || ""} onChange={(e) => setZip({ ...zip, [s.customer_id]: e.target.value })} />}</div></td>
          <td><Open kind="order" id={s.orders[0].id}>{names(s.orders)}</Open>{x && <div className="muted tiny">{num(x.weight)} lb, {x.pallets} pallet{x.pallets > 1 ? "s" : ""}</div>}</td>
          <td>{x ? <><select className="pillsel" aria-label="Service" value={x.pick} onChange={(e) => setQ({ ...q, [s.customer_id]: { ...x, pick: e.target.value } })}>{x.options.map((k: any) => <option key={k.key} value={k.key}>{label(k)}, {money(k.total)}</option>)}</select><div className="muted tiny">there by {fmtT(o.delivery_close)}{x.moved && `, picked up ${fmtT(x.pickup)}`}</div></> : <span className="muted">not priced</span>}</td>
          <td className="num">{o ? money(o.total) : ""}</td><td className="right">{x ? <button className="btn sm primary" disabled={busy || !!step} onClick={async () => { if (await book(s)) onDone(); }}>Book</button> : <button className="btn sm" disabled={busy || !!step || !(s.zip || zip[s.customer_id])} onClick={() => price(s)}>Price</button>}</td></tr>); })}</tbody></table>
    </Panel>);
}

function Tms() {
  const { data: t, error, reload } = useLiveApi<any>("/api/tms", 0);
  const ships = useLiveApi<any[]>(t?.connected ? "/api/tms/shipments" : null, 20000);
  const stops = useLiveApi<any[]>(t?.connected ? "/api/tms/stops" : null, 20000);
  const { run, busy } = useAct();
  const [f, setF] = useState({ link: "", zip: "", api: "" });
  if (!t) return <Loading error={error} />;
  if (!t.connected) return (
    <Panel title="Your TMS">
      <p className="ink2">Connect GehirnTruckOp and book trucks for finished orders without leaving this screen. The warehouse signs in to the TMS as one of its customers, so it can ask for prices, book and follow shipments, and nothing else.</p>
      <ol className="ink2" style={{ paddingLeft: 20 }}><li>In the TMS, open Customers, choose the customer that stands for this warehouse, and make a portal link.</li><li>Paste the link here with the ZIP code of this warehouse.</li></ol>
      <form style={{ display: "grid", gap: 12, maxWidth: 560 }} onSubmit={async (e) => { e.preventDefault(); if (await run("/api/tms/connect", { link: f.link, zip: f.zip, ...(f.api ? { api: f.api } : {}) }, (r) => `Connected to ${r.carrier}.`)) reload(); }}>
        <label className="field"><span>Portal link</span><input type="text" required placeholder="https://…/portal?key=…" value={f.link} onChange={(e) => setF({ ...f, link: e.target.value })} /></label>
        <label className="field" style={{ maxWidth: 200 }}><span>ZIP code of this warehouse</span><input type="text" required inputMode="numeric" pattern="\d{5}" value={f.zip} onChange={(e) => setF({ ...f, zip: e.target.value })} /></label>
        <details><summary className="small muted" style={{ cursor: "pointer" }}>The TMS server has another address</summary><input type="text" placeholder="https://tms-api.example.com" value={f.api} onChange={(e) => setF({ ...f, api: e.target.value })} style={{ marginTop: 8 }} aria-label="Address of the TMS server" /></details>
        <div><button className="btn primary" disabled={busy}>{busy ? "Connecting" : "Connect"}</button></div>
      </form>
    </Panel>);
  return (
    <div className="grid">
      <Panel title={`Connected to ${t.carrier}`} side={<button className="btn sm" disabled={busy} onClick={() => window.confirm("Disconnect the TMS? Trucks already booked stay booked.") && run("/api/tms", undefined, "Disconnected.", { method: "DELETE" }).then(reload)}>Disconnect</button>}><p className="ink2" style={{ margin: 0 }}>Booking as {t.customer}{t.origin && `, picked up at ZIP ${t.origin.zip}`}.</p></Panel>
      <Panel title="Trucks booked" tight><table><thead><tr><th>Order</th><th>Shipment</th><th>Where it is</th><th>Delivery</th><th className="num">Price</th></tr></thead><tbody>{(ships.data || []).map((s) => <tr key={s.id}><td><Open kind="order" id={s.orders[0].id}>{names(s.orders)}</Open><div className="muted tiny">{s.customer}</div></td><td className="mono">{s.tms_ref}</td><td>{s.shipment?.phase_label || "Not found in the TMS"}</td><td className="mono small">{fmtT(s.shipment?.delivered_at || s.shipment?.delivery_close)}</td><td className="num">{money(s.shipment?.price)}</td></tr>)}
        {!ships.data?.length && <tr><td colSpan={5} className="empty">{ships.error || "No trucks are booked yet."}</td></tr>}</tbody></table></Panel>
      {(stops.data || []).map((d) => <Departure key={d.id} d={d} onDone={() => { ships.reload(); stops.reload(); }} />)}
      {stops.data && !stops.data.length && <Panel title="Stops without a truck"><p className="muted" style={{ margin: 0 }}>None right now. Every order on an outbound truck is booked.</p></Panel>}
    </div>);
}

function Keys() {
  const { data, error, reload } = useLiveApi<any[]>("/api/keys", 0);
  const { run, busy } = useAct();
  const [label, setLabel] = useState("");
  const [made, setMade] = useState<any>(null);
  const base = typeof window === "undefined" ? "" : apiBase();
  return (
    <Panel title="Your shop, ERP or anything else">
      <p className="ink2">Any program can send orders in and read stock and status with an access key. An order sent this way goes through the same planner, and the answer says at once when it will be ready.</p>
      <form className="row" onSubmit={async (e) => { e.preventDefault(); const r = await run("/api/keys", { label }); if (r) { setMade(r); setLabel(""); reload(); } }}><input type="text" required placeholder="What is it for? Such as Shopify" value={label} onChange={(e) => setLabel(e.target.value)} /><button className="btn primary" disabled={busy}>Make a key</button></form>
      {made && <div className="note good mt">Copy this key now. It is not shown again.<div className="linkbox" style={{ marginTop: 8 }}><code>{made.key}</code><button className="btn sm" onClick={() => navigator.clipboard?.writeText(made.key)}>Copy</button></div></div>}
      {!data ? <Loading error={error} /> : data.length > 0 && <table className="mt"><tbody>{data.map((k) => <tr key={k.id}><td>{k.label}<div className="muted tiny mono">…{k.hint}</div></td><td className="small muted">{k.last_used ? `last used ${new Date(k.last_used + "Z").toLocaleString()}` : "never used"}</td><td className="right"><button className="btn sm" disabled={busy} onClick={() => window.confirm(`Switch off the key for ${k.label}? Whatever uses it stops working.`) && run(`/api/keys/${k.id}`, undefined, "Switched off.", { method: "DELETE" }).then(reload)}>Switch off</button></td></tr>)}</tbody></table>}
      <div className="eyebrow section">Send an order</div>
      <pre className="code">{`curl -X POST ${base}/api/link/orders \\
  -H "Authorization: Bearer YOUR_KEY" -H "Content-Type: application/json" \\
  -d '{"ref": "WEB-1001", "customer": "W001",
       "lines": [{"sku": "C0105", "qty": 12}]}'`}</pre>
      <table><tbody>{[["POST /api/link/orders", "Add an order. The same reference twice is taken once."], ["GET /api/link/orders/{ref}", "Where an order stands and what was picked"], ["GET /api/link/stock", "On hand, promised and free for every product"], ["GET /api/link/departures", "Outbound trucks and their load"], ["POST /api/link/inbound", "Announce a delivery"]].map(([a, b]) => <tr key={a}><td className="mono small">{a}</td><td className="small ink2">{b}</td></tr>)}</tbody></table>
    </Panel>
  );
}

export default function Connections() {
  return (
    <div className="page">
      <Head title="Connections">Trucks from your TMS, orders from your shop or ERP.</Head>
      <div className="grid g2 stack" style={{ alignItems: "start" }}><Tms /><Keys /></div>
    </div>
  );
}
