"use client";
import { useEffect, useState } from "react";
import { KIND_LABEL, api, fmtT, money, num } from "@/lib/api";
import { MONTHLY, dayText, period, price, quantity } from "@/components/billing";
import { code128 } from "@/lib/barcode";
import "./print.css";

type What = "invoices" | "work" | "slips" | "labels" | "locations";
const TITLE: Record<What, string> = { invoices: "Invoice", work: "Work sheets", slips: "Packing slips", labels: "Shipping labels", locations: "Location labels" };
const PAPER: Record<What, [string, string]> = { invoices: ["letter", "Letter paper"], work: ["letter", "Letter paper"], slips: ["letter", "Letter paper"], labels: ["4in 6in", "4 x 6 inch labels"], locations: ["letter", "Letter sheets of ten 4 x 2 inch labels"] };

function Bars({ code, h = 46, text = true }: { code: string; h?: number; text?: boolean }) {
  let x = 10; // the quiet zone a scanner needs
  const rects = code128(code).map((w, i) => { const r = i % 2 === 0 ? <rect key={i} x={x} y={0} width={w} height={h} /> : null; x += w; return r; });
  const width = `${((x + 10) * 4) / 203}in`; // every bar is a whole number of dots on a 203 dpi label printer: 4 for the narrowest
  return (
    <div className="bars">
      <svg viewBox={`0 0 ${x + 10} ${h}`} preserveAspectRatio="none" style={{ height: h, width }} shapeRendering="crispEdges" role="img" aria-label={`Barcode ${code}`}>{rects}</svg>
      {text && <div className="txt">{code}</div>}
    </div>
  );
}

const Box = () => <span className="tick" aria-hidden />;

function Work({ t, site }: { t: any; site: string }) {
  const totes = t.stops.some((s: any) => s.tote);
  return (
    <section className="sheet">
      <header>
        <div><h1>{KIND_LABEL[t.kind]}</h1><p>{t.what}</p></div>
        <Bars code={t.number} />
      </header>
      <dl>
        <div><dt>For</dt><dd>{t.worker || "Anybody"}</dd></div>
        <div><dt>Start</dt><dd>{fmtT(t.start || t.plan_start) || "Next"}</dd></div>
        <div><dt>Needed by</dt><dd>{fmtT(t.due) || "No fixed time"}</dd></div>
        <div><dt>Should take</dt><dd>{Math.max(1, Math.round(t.std_s / 60))} min</dd></div>
      </dl>
      {(t.from || t.loc) && <div className="fromto">
        <div><small>{t.loc ? "Location" : "Take from"}</small><b>{t.loc || t.from}</b>{(t.loc || t.from) !== "Dock" && <Bars code={t.loc || t.from} h={34} text={false} />}</div>
        {t.to && <div><small>Bring to</small><b>{t.to === "Stage" ? "Shipping area" : t.to}</b>{t.to !== "Stage" && <Bars code={t.to} h={34} text={false} />}</div>}
      </div>}
      {t.name && <p className="big">{t.qty ? `${num(t.qty)} × ` : ""}{t.name} <span className="mono">{t.sku}</span>{t.lpn && <> · pallet <span className="mono">{t.lpn}</span></>}</p>}
      {totes && <p className="totes">{t.order_list.map((o: any, i: number) => <span key={o.number}>Tote {i + 1}: <b>{o.number}</b></span>)}</p>}
      {t.stops.length > 0 && <table>
        <thead><tr><th>#</th><th>Location</th><th>Product <span className="mono">{t.number}</span></th><th className="r">Pick</th><th>{totes ? "Into" : "For order"}</th><th>Done</th></tr></thead>
        <tbody>{t.stops.map((s: any, i: number) => <tr key={i}><td>{i + 1}</td><td className="mono"><b>{s.loc}</b></td><td>{s.name}<span className="mono sub">{s.sku}</span></td><td className="r"><b>{num(s.qty)}</b></td><td>{s.tote ? `Tote ${s.tote}` : <span className="mono">{s.order}</span>}</td><td><Box /></td></tr>)}</tbody>
      </table>}
      {t.pallets && <table>
        <thead><tr><th>Pallet</th><th>Product</th><th>Lot</th><th>Expires</th><th className="r">Expected</th><th>Counted</th><th>Damaged</th></tr></thead>
        <tbody>{t.pallets.map((p: any, i: number) => <tr key={i}><td>{i + 1}</td><td>{p.name}<span className="mono sub">{p.sku}</span></td><td className="mono">{p.lot}</td><td>{p.expiry}</td><td className="r">{num(p.qty)}</td><td><span className="blank" /></td><td><span className="blank" /></td></tr>)}</tbody>
      </table>}
      {t.kind === "count" && <table><thead><tr><th>Product found</th><th>Lot</th><th>Counted</th></tr></thead><tbody>{[0, 1, 2, 3].map((i) => <tr key={i}><td style={{ height: 34 }} /><td /><td /></tr>)}</tbody></table>}
      {(t.kind === "pack" || t.kind === "load") && t.order_list.map((o: any) => <div key={o.number} className="ord">
        <p><Box /> <b className="mono">{o.number}</b> {o.ship_to}{t.kind === "load" && o.pallets > 0 && `, ${o.pallets} pallet${o.pallets > 1 ? "s" : ""}`}</p>
        {o.items.length > 0 && <table><tbody>{o.items.map((x: any, i: number) => <tr key={i}><td>{x.name}<span className="mono sub">{x.sku}</span></td><td className="r"><b>{num(x.qty)}</b></td></tr>)}</tbody></table>}
      </div>)}
      <footer><span>{site}</span><span>Not enough there, or damaged? Write the real number next to it.</span><span>Name <i /> Time <i /></span></footer>
    </section>
  );
}

function Slip({ o, site }: { o: any; site: string }) {
  const short = o.packed && o.items.some((l: any) => l.sent < l.qty);
  return (
    <section className="sheet">
      <header><div><h1>Packing slip</h1><p>From {site}</p></div><Bars code={o.number} /></header>
      {!o.packed && <p className="draft">Draft. This order is not packed yet, so quantities can still change.</p>}
      <dl>
        <div><dt>Ship to</dt><dd>{o.ship_to}{o.address.map((x: string) => <span key={x}><br />{x}</span>)}</dd></div>
        <div><dt>Your reference</dt><dd>{o.ref || "None"}</dd></div>
        <div><dt>Leaves</dt><dd>{fmtT(o.leaves)}{o.carrier && <><br />{o.carrier}</>}</dd></div>
        {o.packed && <div><dt>Goes out as</dt><dd>{[o.pallets && `${o.pallets} pallet${o.pallets > 1 ? "s" : ""}`, o.boxes && `${o.boxes} box${o.boxes > 1 ? "es" : ""}`].filter(Boolean).join(", ") || "Loose"}</dd></div>}
      </dl>
      <table>
        <thead><tr><th>Product <span className="mono">{o.number}</span></th><th className="r">Ordered</th>{o.packed && <th className="r">Sent</th>}<th>Unit</th></tr></thead>
        <tbody>{o.items.map((l: any, i: number) => <tr key={i}><td>{l.name}<span className="mono sub">{l.sku}</span></td><td className="r">{num(l.qty)}</td>{o.packed && <td className="r"><b>{num(l.sent)}</b></td>}<td>{l.unit}</td></tr>)}</tbody>
      </table>
      {o.kits.map((k: any) => <p key={k.code}><b>{num(k.qty)} × {k.name}</b> <span className="mono">{k.code}</span>: each has {k.parts.map((p: any) => `${p.qty} ${p.name}`).join(", ")}.</p>)}
      {short && <p className="big">Some products were not in stock in full. The column “Sent” shows what is in this delivery.</p>}
      {o.note && <p>Note: {o.note}</p>}
    </section>
  );
}

const Label = ({ o, site }: { o: any; site: string }) => (
  <section className="label">
    <div className="from"><span>From {site}</span><span>{o.carrier}</span></div>
    <div className="to"><small>Ship to</small><b>{o.ship_to}</b>{o.address.map((x: string) => <span key={x}>{x}</span>)}</div>
    <div className="route"><div><small>Route</small><b>{o.route}</b></div><div><small>Leaves</small><b>{fmtT(o.leaves)}</b></div></div>
    <div className="count"><b>{o.what} {o.n} of {o.of}</b><span>{o.detail}</span></div>
    {o.ref && <div className="ref">Reference {o.ref}</div>}
    <Bars code={o.code} h={92} />
  </section>
);

const Spot = ({ l }: { l: any }) => (
  <div className="spot"><b>{l.code}</b><Bars code={l.code} h={62} text={false} /><span>{{ case: "Case picking", each: "Piece picking", reserve: "Reserve" }[l.kind as string] || l.kind}{l.zone === "chilled" && ", chilled"}{l.hazmat && ", hazardous goods"}</span></div>
);

function Invoice({ v, site }: { v: any; site: string }) {
  const b = v.bill_to;
  return (
    <section className="sheet">
      <header><div><h1>Invoice</h1><p>From {site}</p></div><div className="r" style={{ paddingRight: 0 }}><b style={{ font: "600 22px/1.2 var(--mono)" }}>{v.number}</b><p>{dayText(v.made)} {v.made.slice(0, 4)}</p></div></header>
      {v.status === "draft" && <p className="draft">Draft. Amounts can still change.</p>}
      {v.status === "void" && <p className="draft">Void. Nothing is to be paid.</p>}
      <dl>
        <div><dt>Bill to</dt><dd>{b.name}{b.contact && <><br />{b.contact}</>}{b.address.map((x: string) => <span key={x}><br />{x}</span>)}</dd></div>
        <div><dt>For</dt><dd>{period(v.start, v.end)}</dd></div>
        <div><dt>Due</dt><dd>{dayText(v.due)} {v.due.slice(0, 4)}</dd></div>
        <div><dt>Total</dt><dd>{money(v.total, 2)}</dd></div>
      </dl>
      <table>
        <thead><tr><th>Service</th><th className="r">Quantity</th><th>Unit</th><th className="r">Price</th><th className="r">Amount</th></tr></thead>
        <tbody>{v.lines.map((l: any, i: number) => <tr key={i}><td>{l.label}{l.note && <div style={{ fontSize: 11, color: "#444" }}>{l.key === "extra" ? dayText(l.note) : l.note}</div>}</td><td className="r">{quantity(l.qty)}</td><td>{l.unit}{MONTHLY.has(l.key) && l.unit !== "month" && "-months"}</td><td className="r">{price(l.price)}</td><td className="r">{money(l.amount, 2)}</td></tr>)}
          {v.tax > 0 && <><tr><td colSpan={4}>Subtotal</td><td className="r">{money(v.subtotal, 2)}</td></tr><tr><td colSpan={4}>Sales tax, {b.tax_pct}%</td><td className="r">{money(v.tax, 2)}</td></tr></>}
          <tr><td colSpan={4}><b>Total</b></td><td className="r"><b>{money(v.total, 2)}</b></td></tr></tbody>
      </table>
      {v.status === "paid" && <p className="big">Paid on {dayText(v.paid_on)}. Thank you.</p>}
      <footer><span>{site}</span><span>Storage is counted every midnight: a pallet that stays a whole month is one pallet-month.</span></footer>
    </section>
  );
}

/** Opens in its own tab: shows exactly what goes on paper, then the browser prints it. */
export default function Print() {
  const [what, setWhat] = useState<What>("work");
  const [data, setData] = useState<any>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const p = new URLSearchParams(window.location.search);
    const w = p.get("what") as What;
    if (!(w in TITLE)) return setError("Choose what to print from an order, a truck, a task or a location.");
    p.delete("what");
    setWhat(w);
    document.title = TITLE[w];
    api(`/api/print/${w}?${p}`).then(setData).catch((e) => setError(e.message));
  }, []);
  const n = data?.items.length || 0;
  const sheets: any[][] = [];
  if (what === "locations") for (let i = 0; i < n; i += 10) sheets.push(data.items.slice(i, i + 10));
  return (
    <div className="printing">
      <style>{`@page{size:${PAPER[what][0]};margin:${what === "labels" || what === "locations" ? "0" : ".5in"}}`}</style>
      <div className="bar">
        <div><b>{TITLE[what]}</b><span>{error || (!data ? "Loading" : n ? `${num(n)} to print. ${PAPER[what][1]}, at 100% size.` : what === "labels" ? "No labels yet. An order gets its labels when it is packed." : what === "work" ? "No work is released right now." : "Nothing matches.")}{n > 0 && data.waiting > 0 && ` ${data.waiting} orders are not packed yet and have none.`}{data?.more && " Only the first 1,000 are shown."}</span></div>
        <button className="btn primary" disabled={!n} onClick={() => window.print()}>Print</button>
      </div>
      {n > 0 && what === "invoices" && data.items.map((v: any) => <Invoice key={v.id} v={v} site={data.site} />)}
      {n > 0 && what === "work" && data.items.map((t: any) => <Work key={t.id} t={t} site={data.site} />)}
      {n > 0 && what === "slips" && data.items.map((o: any) => <Slip key={o.id} o={o} site={data.site} />)}
      {n > 0 && what === "labels" && data.items.map((o: any) => <Label key={o.code} o={o} site={data.site} />)}
      {sheets.map((s, i) => <section key={i} className="spots">{s.map((l) => <Spot key={l.code} l={l} />)}</section>)}
    </div>
  );
}
