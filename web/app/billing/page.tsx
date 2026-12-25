"use client";
import { useEffect, useState } from "react";
import { ClientPanel, InvoicePanel, InvoiceTable, MakeInvoices, NewClient, dayText, period } from "@/components/billing";
import { Chip, Head, Loading, Tabs, Term, Tile, press, useLiveApi, useTab } from "@/components/ui";
import { download, money, num } from "@/lib/api";
import { useLive } from "@/lib/live";

type Side = { kind: "client" | "invoice"; id: number; tab?: string } | { kind: "new" | "make" } | null;
const yesterday = (d: string) => new Date(Date.parse(d + "T00:00Z") - 86400000).toISOString().slice(0, 10);

export default function Billing() {
  const { toast } = useLive();
  const [tab, setTab] = useTab("clients");
  const [status, setStatus] = useState("");
  const [side, setSide] = useState<Side>(null);
  const { data, error, reload } = useLiveApi<any>("/api/billing", 20000);
  const list = useLiveApi<any>(tab === "invoices" ? `/api/invoices?status=${status}` : null, 30000);
  useEffect(() => { const c = new URLSearchParams(window.location.search).get("client"); if (c) setSide({ kind: "client", id: Number(c) }); }, []);
  if (!data) return <div className="page"><Loading error={error} what="billing" /></div>;
  const s = data.sums, ready = data.ready, left = s.earned - s.cost;
  const close = () => { setSide(null); reload(); list.reload(); };
  const made = (rows: any[]) => { reload(); list.reload(); setStatus(""); setTab("invoices"); setSide(rows.length === 1 ? { kind: "invoice", id: rows[0].id } : null); };
  const till = yesterday(data.today);
  return (
    <div className="page">
      <Head title="Client billing" actions={<>
        {data.clients.length > 0 && <button className="btn" onClick={() => download("/api/data/export/invoices.csv", "invoices.csv").catch((e) => toast(e.message, true))}>Invoices CSV</button>}
        {data.clients.length > 0 && <button className="btn" onClick={() => setSide({ kind: "make" })}>Make invoices</button>}
        <button className="btn primary" onClick={() => setSide({ kind: "new" })}>New client</button></>}>
        For goods you store for other companies. Storage is counted every midnight and handling as the work is done, so the invoice is ready when the month is.</Head>
      {!data.clients.length ? <div className="panel"><div className="empty">
        <p>You have no clients yet. Add a company whose goods you store, set what it pays, and choose which products are theirs.</p>
        <button className="btn primary" onClick={() => setSide({ kind: "new" })}>Add the first client</button></div></div> : <>
        {ready && <div className="note" style={{ marginBottom: 14, display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center", justifyContent: "space-between" }}>
          <span>{period(ready.start, ready.end)} is not invoiced yet for {num(ready.n)} client{ready.n === 1 ? "" : "s"}: <b>{money(ready.total, 2)}</b> before tax.</span><button className="btn sm primary" onClick={() => setSide({ kind: "make" })}>Make the invoices</button></div>}
        <div className="grid g4" style={{ marginBottom: 14 }}>
          <Tile label="This month so far" value={money(s.month)} sub={`since ${dayText(data.month_start)}`} />
          <Tile label="Finished months to invoice" value={money(s.to_bill)} sub={ready ? "not on an invoice yet" : "all invoiced"} />
          <Tile label="Waiting to be paid" value={money(s.owed)} sub={s.overdue > 0 ? <span style={{ color: "var(--bad2)" }}>{money(s.overdue)} overdue</span> : "nothing overdue"} />
          <Tile label="Left after labor and boxes" value={money(left)} sub={`of ${money(s.earned)} earned in the last 30 days`} term="Left after labor" />
        </div>
        <Tabs tabs={[["clients", "Clients"], ["invoices", "Invoices"]]} value={tab} onChange={setTab} />
        {tab === "clients" ? <><div className="panel scroll"><table>
          <thead><tr><th>Client</th><th className="num"><Term t="Pallet location">Stored now</Term></th><th className="num">This month</th><th className="num">To invoice</th><th className="num">Owed</th><th className="num">Earned, 30 days</th><th className="num">Labor and boxes</th><th className="num"><Term t="Left after labor">Left</Term></th></tr></thead>
          <tbody>{data.clients.map((c: any) => <tr key={c.id} className="click" {...press(() => setSide({ kind: "client", id: c.id, tab: c.priced ? undefined : "prices" }))}>
            <td>{c.name} {!c.active ? <Chip label="Stopped" /> : !c.priced ? <Chip label="No prices yet" tone="warn" /> : !c.products ? <Chip label="No products yet" tone="warn" /> : null}<div className="muted tiny">{num(c.products)} product{c.products === 1 ? "" : "s"}</div></td>
            <td className="num">{num(c.pallets)}<div className="muted tiny">pallets{c.shelves > 0 && `, ${num(c.shelves)} shelves`}</div></td><td className="num">{money(c.month)}</td><td className="num">{c.to_bill ? money(c.to_bill) : ""}</td>
            <td className="num">{c.owed ? money(c.owed) : ""}{c.overdue > 0 && <div className="tiny" style={{ color: "var(--bad2)" }}>{money(c.overdue)} overdue</div>}</td><td className="num">{money(c.earned)}</td><td className="num">{money(c.cost)}</td>
            <td className="num" style={{ color: c.left < 0 ? "var(--bad2)" : undefined }}>{money(c.left)}{c.left_pct != null && <div className="muted tiny">{num(c.left_pct)}%</div>}</td></tr>)}</tbody></table></div>
          <p className="small muted mt">{num(data.own)} products belong to no client and are treated as your own. An order with goods of two clients counts as an order for each of them.</p></>
          : <><div className="filters">{[["", "All"], ["draft", "Drafts"], ["sent", "Sent"], ["overdue", "Overdue"], ["paid", "Paid"]].map(([k, l]) => <button key={k} className={"pill sm" + (status === k ? " on" : "")} aria-pressed={status === k} onClick={() => setStatus(k)}>{l}</button>)}</div>
            <div className="panel">{list.data ? <InvoiceTable rows={list.data.rows} names onOpen={(id) => setSide({ kind: "invoice", id })} /> : <Loading error={list.error} what="invoices" />}</div></>}
      </>}
      {side?.kind === "new" && <NewClient spec={data.rates} onClose={close} onMade={(id) => { reload(); setSide({ kind: "client", id, tab: "products" }); }} />}
      {side?.kind === "make" && <MakeInvoices start={ready?.start || (till >= data.month_start ? data.month_start : till.slice(0, 8) + "01")} end={ready?.end || till} today={data.today} clients={data.clients} onClose={close} onMade={made} />}
      {side?.kind === "client" && <ClientPanel key={side.id} id={side.id} tab={side.tab} onClose={close} onInvoice={(id) => setSide({ kind: "invoice", id })} />}
      {side?.kind === "invoice" && <InvoicePanel key={side.id} id={side.id} onClose={close} onClient={(id) => setSide({ kind: "client", id })} />}
    </div>
  );
}
