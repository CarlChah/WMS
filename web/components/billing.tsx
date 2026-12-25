"use client";
import { useEffect, useState } from "react";
import { download, fmtT, money, num, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";
import { LineChart } from "./charts";
import { AddressFields } from "./records";
import { Chip, Drawer, Loading, Tabs, useAct, useLiveApi } from "./ui";

export const dayText = (d?: string | null) => (d ? fmtT(d + "T00:00", "day") : "");
/** "Dec 2026" for a whole month, else the first and last day. */
export function period(a: string, b: string) {
  const [y, m] = a.split("-").map(Number);
  const last = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const whole = a.slice(0, 7) === b.slice(0, 7) && a.endsWith("-01") && Number(b.slice(8)) === last;
  return whole ? new Date(Date.UTC(y, m - 1, 1)).toLocaleString("en-US", { month: "long", year: "numeric", timeZone: "UTC" }) : a === b ? dayText(a) : `${dayText(a)} to ${dayText(b)}`;
}
/** A price can have a part of a cent, a quantity a part of a month. */
export const price = (v: number) => money(v, Math.abs(v * 100 - Math.round(v * 100)) > 1e-6 ? 4 : 2);
export const quantity = (v: number) => v.toLocaleString("en-US", { maximumFractionDigits: 4 });
export const INVOICE: Record<string, [string, string]> = { draft: ["Draft", "acc"], sent: ["Sent", ""], overdue: ["Overdue", "bad"], paid: ["Paid", "good"], void: ["Void", ""] };
export const InvoiceChip = ({ s }: { s: string }) => <Chip label={INVOICE[s]?.[0] || s} tone={INVOICE[s]?.[1]} />;

export function useClients(): any[] {
  return useApi<any[]>("/api/clients").data || [];
}
/** Whose goods a product is. Not shown to a warehouse that has no clients. */
export function ClientSelect({ value, onChange, clients, none = "Our own goods", className = "" }: { value: string; onChange: (code: string) => void; clients: any[]; none?: string; className?: string }) {
  return <select className={className} aria-label="Client" value={value} onChange={(e) => onChange(e.target.value)}><option value="">{none}</option>{clients.map((c) => <option key={c.id} value={c.code}>{c.name}</option>)}</select>;
}

export function BillLines({ bill, tax }: { bill: any; tax?: number }) {
  if (!bill.lines.length) return <div className="empty">Nothing to bill yet.</div>;
  return (
    <div className="scroll"><table>
      <thead><tr><th>For</th><th className="num">Quantity</th><th className="num">Price</th><th className="num">Amount</th></tr></thead>
      <tbody>{bill.lines.map((l: any, i: number) => <tr key={i}><td>{l.label}{l.note && <div className="muted tiny">{l.key === "extra" ? dayText(l.note) : l.note}</div>}</td><td className="num">{quantity(l.qty)}{l.unit && <div className="muted tiny">{l.unit}{MONTHLY.has(l.key) && l.unit !== "month" ? "-months" : ""}</div>}</td><td className="num">{price(l.price)}</td><td className="num">{money(l.amount, 2)}</td></tr>)}
        {bill.tax > 0 && <tr><td colSpan={3}>Sales tax{tax ? `, ${tax}%` : ""}</td><td className="num">{money(bill.tax, 2)}</td></tr>}
        <tr><td colSpan={3}><b>Total</b></td><td className="num"><b>{money(bill.total, 2)}</b></td></tr></tbody>
    </table></div>
  );
}
export const MONTHLY = new Set(["store_pallet", "store_chilled", "store_shelf", "store_cuft", "account"]);

function RateFields({ spec, rates, onChange }: { spec: any[]; rates: any; onChange: (r: any) => void }) {
  const groups = [...new Set(spec.map((r) => r.group))];
  return (
    <div style={{ display: "grid", gap: 16 }}>{groups.map((g) => (
      <div key={g}><div className="eyebrow" style={{ marginBottom: 6 }}>{g}</div>
        <div style={{ display: "grid", gap: 8 }}>{spec.filter((r) => r.group === g).map((r) => (
          <label key={r.key} className="row" style={{ flexWrap: "nowrap", alignItems: "flex-start" }}>
            <span className="grow">{r.label}{r.help && <span className="hint">{r.help}</span>}</span>
            <span className="row" style={{ flexWrap: "nowrap", gap: 6, flex: "none" }}><span className="muted">$</span><input type="number" min={0} step="any" placeholder="none" style={{ width: 90, textAlign: "right" }} value={rates[r.key] ?? ""} onChange={(e) => onChange({ ...rates, [r.key]: e.target.value })} /><span className="muted small" style={{ width: 92 }}>per {r.unit}</span></span>
          </label>))}</div></div>))}</div>
  );
}
const examples = (spec: any[]) => Object.fromEntries(spec.filter((r) => r.example).map((r) => [r.key, r.example]));

function DetailFields({ c, set }: { c: any; set: (c: any) => void }) {
  const text = (k: string, label: string, more: any = {}) => <label className="field"><span>{label}</span><input {...more} type={more.type || "text"} value={c[k] ?? ""} onChange={(e) => set({ ...c, [k]: e.target.value })} /></label>;
  return (
    <div style={{ display: "grid", gap: 14 }}>
      {text("name", "Company", { required: true, maxLength: 120 })}
      <div className="grid g2 stack">{text("contact", "Contact", { maxLength: 120 })}{text("email", "Email", { type: "email", maxLength: 254 })}</div>
      <AddressFields value={c} onChange={(a) => set({ ...c, ...a })} />
      <div className="grid g2">{text("terms_days", "Days to pay", { type: "number", min: 0, max: 180 })}{text("tax_pct", "Sales tax, %", { type: "number", min: 0, max: 30, step: "any" })}</div>
    </div>
  );
}

export function NewClient({ spec, onClose, onMade }: { spec: any[]; onClose: () => void; onMade: (id: number) => void }) {
  const { run, busy } = useAct();
  const [c, set] = useState<any>({ name: "", contact: "", email: "", street: "", city: "", state: "", zip: "", terms_days: 30, tax_pct: "" });
  const [rates, setRates] = useState<any>({});
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const r = await run("/api/clients", { ...c, rates }, (x) => `${x.name} is added. Now choose which products are theirs.`);
    if (r) onMade(r.id);
  };
  return (
    <Drawer title="New client" onClose={onClose} wide>
      <form style={{ display: "grid", gap: 18 }} onSubmit={save}>
        <p className="ink2" style={{ margin: 0 }}>A client is a company whose goods you store and ship for a fee.</p>
        <DetailFields c={c} set={set} />
        <div className="row between wrap"><h3>What they pay</h3><button type="button" className="btn sm" onClick={() => setRates({ ...examples(spec), ...Object.fromEntries(Object.entries(rates).filter(([, v]) => v !== "")) })}>Fill in example prices</button></div>
        <p className="small muted" style={{ margin: 0 }}>Leave out what you do not charge for. The examples are only a place to start: replace them with the prices in your contract.</p>
        <RateFields spec={spec} rates={rates} onChange={setRates} />
        <div className="row"><button className="btn primary" disabled={busy}>{busy ? "Saving" : "Add the client"}</button><button type="button" className="btn" onClick={onClose}>Cancel</button></div>
      </form>
    </Drawer>
  );
}

function ChargeForm({ cid, invoice, onDone }: { cid: number; invoice?: number; onDone: () => void }) {
  const { run, busy } = useAct();
  const blank = { text: "", qty: "1", unit: "", price: "", credit: false };
  const [x, set] = useState<any>(blank);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const r = await run(`/api/clients/${cid}/charges`, { text: x.text, qty: Number(x.qty), unit: x.unit, price: (x.credit ? -1 : 1) * Math.abs(Number(x.price)), invoice_id: invoice }, x.credit ? "The credit is added." : "The charge is added.");
    if (r) { set(blank); onDone(); }
  };
  return (
    <form className="note" style={{ display: "grid", gap: 10 }} onSubmit={save}>
      <label className="field"><span>For</span><input type="text" required maxLength={200} placeholder="Relabeling 400 cartons" value={x.text} onChange={(e) => set({ ...x, text: e.target.value })} /></label>
      <div className="row" style={{ alignItems: "flex-end" }}>
        <label className="field" style={{ width: 90 }}><span>Quantity</span><input type="number" required min={0.01} step="any" value={x.qty} onChange={(e) => set({ ...x, qty: e.target.value })} /></label>
        <label className="field" style={{ width: 100 }}><span>Unit</span><input type="text" maxLength={20} placeholder="hour" value={x.unit} onChange={(e) => set({ ...x, unit: e.target.value })} /></label>
        <label className="field" style={{ width: 110 }}><span>Price, $</span><input type="number" required min={0.0001} step="any" value={x.price} onChange={(e) => set({ ...x, price: e.target.value })} /></label>
        <label className="row small" style={{ height: 36 }}><input type="checkbox" checked={x.credit} onChange={(e) => set({ ...x, credit: e.target.checked })} />Credit</label>
        <button className="btn" disabled={busy}>Add</button>
      </div>
    </form>
  );
}

function Charges({ rows, onDone }: { rows: any[]; onDone: () => void }) {
  const { run, busy } = useAct();
  return <table><tbody>{rows.map((x) => <tr key={x.id}><td className="small muted nowrap">{dayText(x.day)}</td><td>{x.text}<div className="muted tiny">{quantity(x.qty)} {x.unit || "×"} at {price(x.price)}</div></td><td className="num">{money(x.amount, 2)}</td>
    <td className="right"><button className="btn sm" disabled={busy} aria-label={`Remove ${x.text}`} onClick={async () => { if (await run(`/api/charges/${x.id}`, {}, "Removed.", { method: "DELETE" })) onDone(); }}>Remove</button></td></tr>)}</tbody></table>;
}

function Products({ cid, name, some, onDone }: { cid: number; name: string; some: boolean; onDone: () => void }) {
  const { run, busy } = useAct();
  const [mine, setMine] = useState(some);
  const [q, setQ] = useState("");
  const { data, error, reload } = useApi<any>(`/api/clients/${cid}/products?q=${encodeURIComponent(q)}&mine=${mine}&limit=100`);
  const move = async (ids: number[], remove: boolean) => {
    if (ids.length > 1 && !window.confirm(remove ? `Take ${num(ids.length)} products away from ${name}?` : `Give ${num(ids.length)} products to ${name}? Any that belong to another client change hands.`)) return;
    if (await run(`/api/clients/${cid}/products`, { sku_ids: ids, remove }, (r) => `${num(r.changed)} product${r.changed === 1 ? "" : "s"} ${remove ? "taken away" : "added"}.`)) { reload(); onDone(); }
  };
  return (
    <div>
      <p className="small muted" style={{ marginTop: 0 }}>What is stored, received and picked of these products is charged to {name}, from the day you add them.</p>
      <div className="filters"><input type="search" placeholder="Product, family or supplier" value={q} onChange={(e) => setQ(e.target.value)} />
        <button type="button" className={"pill sm" + (mine ? " on" : "")} aria-pressed={mine} onClick={() => setMine(!mine)}>Only theirs</button>
        {data && data.ids.length > 0 && (q || mine) && <button type="button" className="btn sm" disabled={busy} onClick={() => move(data.ids, mine)}>{mine ? "Take away" : "Add"} all {num(data.ids.length)}</button>}</div>
      {!data ? <Loading error={error} what="products" /> : <div className="scroll"><table><thead><tr><th>Product</th><th>Belongs to</th><th /></tr></thead><tbody>
        {data.rows.map((k: any) => <tr key={k.id}><td>{k.name}<div className="muted tiny">{[k.code, k.family, k.supplier].filter(Boolean).join(" · ")}</div></td><td>{k.client || <span className="muted">us</span>}</td>
          <td className="right"><button type="button" className="btn sm" disabled={busy} aria-label={`${k.mine ? "Take away" : "Add"} ${k.name}`} onClick={() => move([k.id], k.mine)}>{k.mine ? "Take away" : "Add"}</button></td></tr>)}
        {!data.rows.length && <tr><td colSpan={3} className="empty">{mine && !q ? "No products yet. Press “Only theirs” to see all products and add some." : "No product matches."}</td></tr>}</tbody></table>
        {data.total > data.rows.length && <p className="small muted mt">The first {num(data.rows.length)} of {num(data.total)}. Type a few letters to find the others.</p>}</div>}
    </div>
  );
}

export function ClientPanel({ id, tab: first, onClose, onInvoice }: { id: number; tab?: string; onClose: () => void; onInvoice: (id: number) => void }) {
  const { data: c, error, reload } = useLiveApi<any>(`/api/billing/${id}`, 20000);
  const { run, busy } = useAct();
  const [tab, setTab] = useState(first || "month");
  const [rates, setRates] = useState<any>(null);
  const [from, setFrom] = useState("today");
  const [edit, setEdit] = useState<any>(null);
  if (!c) return <Drawer title="Client" onClose={onClose} wide><Loading error={error} /></Drawer>;
  const r = rates || c.rates, waiting = c.charges.length;
  const oldest = c.days.length ? c.days[0].day : c.today;
  const savePrices = async (e: React.FormEvent) => {
    e.preventDefault();
    const since = from === "today" ? undefined : from === "month" ? c.month_start : "2000-01-01";
    if (await run(`/api/clients/${id}`, { rates: r, prices_from: since }, "The prices are saved.", { method: "PATCH" })) { setRates(null); reload(); }
  };
  return (
    <Drawer title={<>{c.name} {!c.active && <Chip label="Stopped" />}</>} onClose={onClose} wide>
      <Tabs tabs={[["month", "This month"], ["prices", "Prices"], ["products", `Products (${num(c.products)})`], ["invoices", "Invoices"], ["details", "Details"]]} value={tab} onChange={setTab} />
      {tab === "month" && <>
        {!Object.keys(c.rates).length && <div className="note warn" style={{ marginBottom: 12 }}>No prices are set, so nothing is billed. <button className="linklike" onClick={() => setTab("prices")}>Set the prices</button></div>}
        {!c.products && <div className="note warn" style={{ marginBottom: 12 }}>No products belong to {c.name} yet. <button className="linklike" onClick={() => setTab("products")}>Choose them</button></div>}
        <div className="eyebrow" style={{ marginBottom: 6 }}>{dayText(c.month_start)} until now</div>
        <BillLines bill={c.month} tax={c.tax_pct} />
        {c.days.length > 1 && <><div className="eyebrow section">A day: what is billed, and what the work and boxes cost</div>
          <LineChart data={c.days.map((d: any) => ({ label: dayText(d.day).replace(/^\w+ /, ""), values: [d.billed, d.cost] }))} series={["Billed", "Labor and boxes"]} height={170} fmt={(v) => money(v)} /></>}
        <div className="eyebrow section">Extra work and credits, not invoiced yet</div>
        {waiting > 0 && <Charges rows={c.charges} onDone={reload} />}
        <div className="mt"><ChargeForm cid={id} onDone={reload} /></div>
      </>}
      {tab === "prices" && <form style={{ display: "grid", gap: 16 }} onSubmit={savePrices}>
        <div className="row between wrap"><p className="small muted" style={{ margin: 0 }}>Leave out what you do not charge for.</p><button type="button" className="btn sm" onClick={() => setRates({ ...examples(c.spec), ...Object.fromEntries(Object.entries(r).filter(([, v]) => v !== "")) })}>Fill in example prices</button></div>
        <RateFields spec={c.spec} rates={r} onChange={setRates} />
        <label className="field"><span>New prices count</span><select value={from} onChange={(e) => setFrom(e.target.value)}><option value="today">From today</option>{c.month_start < c.today && <option value="month">From the start of this month</option>}{oldest < c.today && <option value="all">For every day not on a sent invoice</option>}</select></label>
        <div className="row"><button className="btn primary" disabled={busy || !rates}>{busy ? "Saving" : "Save the prices"}</button>{rates && <button type="button" className="btn" onClick={() => setRates(null)}>Undo</button>}</div>
      </form>}
      {tab === "products" && <Products cid={id} name={c.name} some={c.products > 0} onDone={reload} />}
      {tab === "invoices" && <InvoiceTable rows={c.invoices} onOpen={onInvoice} />}
      {tab === "details" && <form style={{ display: "grid", gap: 16 }} onSubmit={async (e) => { e.preventDefault(); if (await run(`/api/clients/${id}`, Object.fromEntries(["name", "contact", "email", "street", "city", "state", "zip", "terms_days", "tax_pct"].map((k) => [k, (edit || c)[k]])), "Saved.", { method: "PATCH" })) { setEdit(null); reload(); } }}>
        <DetailFields c={edit || c} set={setEdit} />
        <div className="row"><button className="btn primary" disabled={busy || !edit}>Save</button>
          <button type="button" className="btn" style={{ marginLeft: "auto" }} disabled={busy} onClick={async () => { if ((!c.active || window.confirm(`Stop billing ${c.name}? Their invoices stay.`)) && (await run(`/api/clients/${id}`, { active: !c.active }, c.active ? `${c.name} is no longer a client.` : `${c.name} is a client again.`, { method: "PATCH" }))) reload(); }}>{c.active ? "No longer a client" : "Make them a client again"}</button></div>
      </form>}
    </Drawer>
  );
}

export function InvoiceTable({ rows, onOpen, names }: { rows: any[]; onOpen: (id: number) => void; names?: boolean }) {
  return (
    <div className="scroll"><table><thead><tr><th>Invoice</th>{names && <th>Client</th>}<th>For</th><th>Due</th><th className="num">Total</th><th /></tr></thead>
      <tbody>{rows.map((v) => <tr key={v.id} className="click" tabIndex={0} onClick={() => onOpen(v.id)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onOpen(v.id); } }}>
        <td className="mono">{v.number}</td>{names && <td>{v.client}</td>}<td>{period(v.start, v.end)}</td><td className="nowrap">{dayText(v.due)}{v.days_late > 0 && <div className="tiny" style={{ color: "var(--bad2)" }}>{num(v.days_late)} day{v.days_late === 1 ? "" : "s"} late</div>}</td><td className="num">{money(v.total, 2)}</td><td><InvoiceChip s={v.status} /></td></tr>)}
        {!rows.length && <tr><td colSpan={6} className="empty">No invoices here.</td></tr>}</tbody></table></div>
  );
}

export function InvoicePanel({ id, onClose, onClient }: { id: number; onClose: () => void; onClient: (id: number) => void }) {
  const { data: v, error, reload } = useApi<any>(`/api/invoices/${id}`);
  const { run, busy } = useAct();
  const { toast } = useLive();
  if (!v) return <Drawer title="Invoice" onClose={onClose} wide><Loading error={error} /></Drawer>;
  const act = async (a: string, say: string, ask?: string) => { if ((!ask || window.confirm(ask)) && (await run(`/api/invoices/${id}/${a}`, {}, say))) reload(); };
  const open = v.status === "sent" || v.status === "overdue";
  return (
    <Drawer title={<>{v.number} <InvoiceChip s={v.status} /></>} onClose={onClose} wide>
      <dl className="kv">
        <dt>Client</dt><dd><button className="linklike" onClick={() => onClient(v.client_id)}>{v.bill_to.name}</button>{(v.bill_to.contact || v.bill_to.email) && <div className="muted small">{[v.bill_to.contact, v.bill_to.email].filter(Boolean).join(", ")}</div>}</dd>
        <dt>For</dt><dd>{period(v.start, v.end)}</dd>
        <dt>{v.status === "draft" ? "Made" : "Dated"}</dt><dd>{dayText(v.made)}</dd>
        <dt>Due</dt><dd>{dayText(v.due)}{v.days_late > 0 && <span style={{ color: "var(--bad2)" }}> · {num(v.days_late)} days late</span>}</dd>
        {v.paid_on && <><dt>Paid</dt><dd>{dayText(v.paid_on)}</dd></>}
      </dl>
      <div className="row wrap mt" style={{ marginBottom: 14 }}>
        {v.status === "draft" && <button className="btn sm primary" disabled={busy} onClick={() => act("send", "Marked as sent. Its amounts are fixed now.")}>Mark as sent</button>}
        {open && <button className="btn sm primary" disabled={busy} onClick={() => act("pay", "Marked as paid.")}>Mark as paid</button>}
        {v.status !== "void" && <a className="btn sm" href={`/print?what=invoices&ids=${id}`} target="_blank" rel="noreferrer">Print or save as PDF</a>}
        {v.status !== "void" && <button className="btn sm" onClick={() => download(`/api/invoices/${id}/days.csv`, `${v.number}.csv`).catch((e) => toast(e.message, true))}>Day by day, CSV</button>}
        {v.status === "paid" && <button className="btn sm" disabled={busy} onClick={() => act("unpay", "Open again.")}>Not paid after all</button>}
        {(v.status === "draft" || open) && <button className="btn sm" disabled={busy} onClick={() => act("void", "Voided. Its days can be invoiced again.", `Void ${v.number}? Its days and charges can then go on a new invoice.`)}>Void it</button>}
      </div>
      {v.status === "draft" && <p className="small muted">A draft follows changes of prices and charges. Print it, send it to your client yourself, then mark it as sent.</p>}
      <BillLines bill={v} tax={v.bill_to.tax_pct} />
      {v.status === "draft" && <><div className="eyebrow section">Extra work and credits on this invoice</div>{v.charges.length > 0 && <Charges rows={v.charges} onDone={reload} />}<div className="mt"><ChargeForm cid={v.client_id} invoice={id} onDone={reload} /></div></>}
    </Drawer>
  );
}

export function MakeInvoices({ start, end, today, clients, onClose, onMade }: { start: string; end: string; today: string; clients: any[]; onClose: () => void; onMade: (rows: any[]) => void }) {
  const { run, busy } = useAct();
  const [a, setA] = useState(start);
  const [b, setB] = useState(end);
  const [only, setOnly] = useState("");
  useEffect(() => { setA(start); setB(end); }, [start, end]);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const r = await run("/api/invoices", { start: a, end: b, client_ids: only ? [Number(only)] : [] }, (x) => `${x.invoices.length} invoice${x.invoices.length === 1 ? "" : "s"} made, as drafts.`);
    if (r) onMade(r.invoices);
  };
  const field = { height: 36, padding: "0 10px", border: "1px solid var(--line2)", borderRadius: 8, background: "var(--panel2)" };
  return (
    <Drawer title="Make invoices" onClose={onClose}>
      <form style={{ display: "grid", gap: 14 }} onSubmit={save}>
        <p className="ink2" style={{ margin: 0 }}>Every client gets one draft with all days and charges of this period that are not on an invoice yet. Nothing is billed twice.</p>
        <div className="grid g2"><label className="field"><span>First day</span><input type="date" required style={field} value={a} max={b} onChange={(e) => setA(e.target.value)} /></label>
          <label className="field"><span>Last day</span><input type="date" required style={field} value={b} min={a} onChange={(e) => setB(e.target.value)} /></label></div>
        <label className="field"><span>For</span><select value={only} onChange={(e) => setOnly(e.target.value)}><option value="">All clients</option>{clients.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
        {b >= today && <div className="note warn">Today is not over yet. The last day can be yesterday at the latest.</div>}
        <div className="row"><button className="btn primary" disabled={busy || b >= today}>{busy ? "Working" : "Make the drafts"}</button><button type="button" className="btn" onClick={onClose}>Cancel</button></div>
      </form>
    </Drawer>
  );
}
