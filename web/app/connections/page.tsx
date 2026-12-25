"use client";
import { useState } from "react";
import { Chip, Drawer, Head, Loading, Open, Panel, useAct, useLiveApi } from "@/components/ui";
import { apiBase, fmtT, money, num } from "@/lib/api";

function Quote({ order, onClose, onDone }: { order: any; onClose: () => void; onDone: () => void }) {
  const { run, busy } = useAct();
  const [zip, setZip] = useState("");
  const [q, setQ] = useState<any>(null);
  const ask = async () => setQ(await run("/api/tms/quote", { order_id: order.id, zip }));
  const book = async (o: any) => { if (await run("/api/tms/book", { order_id: order.id, quote_id: q.quote_id, option: o.key }, (r) => `Booked as ${r.tms_ref}, ${money(r.price)}.`)) { onDone(); onClose(); } };
  return (
    <Drawer title={`A truck for ${order.number}`} onClose={onClose}>
      <p className="ink2">{order.customer}. Ready {fmtT(order.eta || order.due)}, leaves {fmtT(order.due)}.</p>
      <label className="field"><span>Delivery ZIP code (empty: the customer&apos;s town)</span><input type="text" inputMode="numeric" value={zip} onChange={(e) => setZip(e.target.value)} /></label>
      <div className="mt"><button className="btn primary" disabled={busy} onClick={ask}>{busy ? "Asking the TMS" : "Get prices"}</button></div>
      {q && <><div className="note mt">{num(q.weight)} lb on {q.pallets} pallet{q.pallets > 1 ? "s" : ""}, picked up {fmtT(q.pickup)}.{q.moved && " The carrier needs more notice than this truck allows, so the pickup is later than planned."}</div>
        {q.options.map((o: any) => <div key={o.key} className="row between" style={{ padding: "12px 0", borderBottom: "1px solid var(--line)" }}><div><b>{o.service || o.mode}</b><div className="muted small">Arrives {fmtT(o.delivery_open)} to {fmtT(o.delivery_close)}{o.co2_kg ? ` · ${num(o.co2_kg)} kg CO2` : ""}</div></div><div className="row"><b className="mono">{money(o.total)}</b><button className="btn sm primary" disabled={busy} onClick={() => book(o)}>Book</button></div></div>)}</>}
    </Drawer>
  );
}

function Tms() {
  const { data: t, error, reload } = useLiveApi<any>("/api/tms", 0);
  const ships = useLiveApi<any[]>(t?.connected ? "/api/tms/shipments" : null, 20000);
  const orders = useLiveApi<any>(t?.connected ? "/api/orders?limit=60&status=active" : null, 20000);
  const { run, busy } = useAct();
  const [f, setF] = useState({ link: "", zip: "", api: "" });
  const [quote, setQuote] = useState<any>(null);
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
  const booked = new Set((ships.data || []).map((s) => s.order_id));
  const free = (orders.data?.orders || []).filter((o: any) => o.channel !== "online" && !booked.has(o.id));
  return (
    <div className="grid">
      <Panel title={`Connected to ${t.carrier}`} side={<button className="btn sm" disabled={busy} onClick={() => window.confirm("Disconnect the TMS? Trucks already booked stay booked.") && run("/api/tms", undefined, "Disconnected.", { method: "DELETE" }).then(reload)}>Disconnect</button>}><p className="ink2" style={{ margin: 0 }}>Booking as {t.customer}{t.origin && `, picked up at ZIP ${t.origin.zip}`}.</p></Panel>
      <Panel title="Trucks booked" tight><table><thead><tr><th>Order</th><th>Shipment</th><th>Where it is</th><th>Delivery</th><th className="num">Price</th></tr></thead><tbody>{(ships.data || []).map((s) => <tr key={s.order_id}><td><Open kind="order" id={s.order_id}>{s.order}</Open><div className="muted tiny">{s.customer}</div></td><td className="mono">{s.tms_ref}</td><td>{s.shipment?.phase_label || "Not found in the TMS"}</td><td className="mono small">{fmtT(s.shipment?.delivered_at || s.shipment?.delivery_close)}</td><td className="num">{money(s.shipment?.price)}</td></tr>)}
        {!ships.data?.length && <tr><td colSpan={5} className="empty">{ships.error || "No trucks are booked yet."}</td></tr>}</tbody></table></Panel>
      <Panel title="Orders without a booked truck" tight><table><tbody>{free.map((o: any) => <tr key={o.id}><td><Open kind="order" id={o.id}>{o.number}</Open><div className="muted tiny">{o.customer}</div></td><td className="mono small">{fmtT(o.due)}</td><td><Chip s={o.status} /></td><td className="right"><button className="btn sm" onClick={() => setQuote(o)}>Get prices</button></td></tr>)}{!free.length && <tr><td className="empty">None right now.</td></tr>}</tbody></table></Panel>
      {quote && <Quote order={quote} onClose={() => setQuote(null)} onDone={() => ships.reload()} />}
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
