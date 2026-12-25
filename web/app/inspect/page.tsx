"use client";
import { useState } from "react";
import { Chip, Drawer, Head, Loading, Open, Panel, Tabs, Tile, useAct, useLiveApi, useTab } from "@/components/ui";
import { fmtT, money, num } from "@/lib/api";

const TONE: Record<string, string> = { hold: "warn", damaged: "bad", expired: "bad" };
const NAME: Record<string, string> = { hold: "To inspect", damaged: "Damaged", expired: "Past its date" };

function Inspection({ s, onClose }: { s: any; onClose: () => void }) {
  const { run, busy } = useAct();
  const [good, setGood] = useState(s.expired ? "0" : String(s.qty));
  const [damaged, setDamaged] = useState("0");
  const [note, setNote] = useState("");
  const g = Math.round(Number(good) || 0), d = Math.round(Number(damaged) || 0), scrap = s.qty - g - d;
  const ok = g >= 0 && d >= 0 && scrap >= 0;
  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    if (await run(`/api/inspect/${s.id}`, { good: g, damaged: d, scrap, note }, g ? `${num(g)} back on sale.` : scrap ? `${num(scrap)} thrown away.` : "Kept apart as damaged.")) onClose();
  };
  return (
    <Drawer title={s.name} onClose={onClose}>
      <form style={{ display: "grid", gap: 16 }} onSubmit={send}>
        <dl className="kv"><dt>Where</dt><dd className="mono">{s.loc}</dd><dt>There now</dt><dd>{num(s.qty)} {s.unit}</dd><dt>Reason</dt><dd>{s.note || NAME[s.status]}</dd>{s.lot && <><dt>Lot</dt><dd className="mono">{s.lot}</dd></>}{s.expiry && <><dt>Expires</dt><dd>{fmtT(s.expiry, "day")}</dd></>}</dl>
        {s.waiting > 0 && <div className="note warn">Orders are waiting for {num(s.waiting)} of these. What passes goes to them at once.</div>}
        {s.expired && <div className="note warn">This stock is past its date, so none of it can go back on sale.</div>}
        <div className="grid g2">
          <label className="field"><span>Good, back on sale</span><input type="number" min={0} max={s.qty} inputMode="numeric" autoFocus disabled={s.expired} value={good} onChange={(e) => setGood(e.target.value)} /></label>
          <label className="field"><span>Damaged, keep apart</span><input type="number" min={0} max={s.qty} inputMode="numeric" value={damaged} onChange={(e) => setDamaged(e.target.value)} /></label>
        </div>
        <p className={ok ? "ink2" : ""} style={{ margin: 0, color: ok ? undefined : "var(--bad)" }}>{ok ? (scrap ? `${num(scrap)} of ${num(s.qty)} thrown away. That leaves the records.` : "Nothing is thrown away.") : `Together that is more than the ${num(s.qty)} that are there.`}</p>
        <label className="field"><span>Note (kept in the history)</span><input type="text" maxLength={160} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Such as: box open, product fine" /></label>
        <div className="row"><button className="btn primary" disabled={busy || !ok}>Save the inspection</button><button type="button" className="btn" onClick={onClose}>Cancel</button></div>
      </form>
    </Drawer>
  );
}

function ToInspect() {
  const { data, error } = useLiveApi<any>("/api/inspect", 6000);
  const { run, busy } = useAct();
  const [at, setAt] = useState<any>(null);
  const [only, setOnly] = useState("");
  if (!data) return <Loading error={error} what="held stock" />;
  const n = (s: string) => data.items.filter((r: any) => r.status === s).length;
  const rows = data.items.filter((r: any) => !only || r.status === only);
  return (
    <>
      <div className="grid g4" style={{ marginBottom: 14 }}>
        <Tile label="Waiting for a decision" value={num(n("hold"))} sub="returned or put on hold" />
        <Tile label="Orders could use" value={num(data.waiting)} sub={data.waiting ? "units, if they pass" : "nothing, no order waits for these"} />
        <Tile label="Damaged or past date" value={num(n("damaged") + n("expired"))} sub="takes up room until thrown away" />
        <Tile label="Tied up" value={money(data.value)} sub="value of all of it" />
      </div>
      <div className="filters">{[["", "All"], ...Object.entries(NAME)].map(([k, l]) => <button key={k} className={"pill sm" + (only === k ? " on" : "")} onClick={() => setOnly(k)}>{l}</button>)}</div>
      <div className="panel scroll"><table>
        <thead><tr><th>Product</th><th>Where</th><th className="num">Quantity</th><th>Reason</th><th>Since</th><th className="num">Value</th><th /></tr></thead>
        <tbody>{rows.map((r: any) => <tr key={r.id}>
          <td><Open kind="sku" id={r.sku_id}>{r.name}</Open><div className="muted tiny mono">{r.sku}{r.lot && ` · lot ${r.lot}`}</div></td>
          <td className="mono nowrap">{r.loc}</td><td className="num nowrap">{num(r.qty)} <span className="muted small">{r.unit}</span></td>
          <td><Chip label={NAME[r.status] || r.status} tone={TONE[r.status]} />{r.waiting > 0 && <> <Chip label={`orders need ${num(r.waiting)}`} tone="acc" /></>}<div className="muted tiny">{r.note}</div></td>
          <td className="mono small nowrap">{fmtT(r.received)}</td><td className="num">{money(r.value)}</td>
          <td className="right nowrap">{r.moving ? <span className="small muted">Being put away</span> : <>
            {!r.expired && r.status === "hold" && <><button className="btn sm" disabled={busy} onClick={() => run(`/api/inspect/${r.id}`, { good: r.qty }, `${num(r.qty)} back on sale.`)}>All good</button> </>}
            <button className="btn sm" disabled={busy} onClick={() => setAt(r)}>{r.status === "hold" ? "Inspect" : "Decide"}</button></>}</td></tr>)}
          {!rows.length && <tr><td colSpan={7} className="empty">Nothing here. Returns show up when they are unloaded.</td></tr>}</tbody></table></div>
      {at && <Inspection s={at} onClose={() => setAt(null)} />}
    </>
  );
}

function Trace({ sku, lot, onBack }: { sku: number; lot: string; onBack: () => void }) {
  const { data: t, error } = useLiveApi<any>(`/api/lots/trace?sku_id=${sku}&lot=${encodeURIComponent(lot)}`, 6000);
  const { run, busy } = useAct();
  if (!t) return <Loading error={error} what="this lot" />;
  const shipped = t.orders.filter((o: any) => o.status === "shipped"), inside = t.orders.filter((o: any) => o.status !== "shipped");
  const hold = () => {
    const reason = window.prompt(`Put all ${num(t.for_sale)} ${t.unit} of lot ${t.lot} on hold? Give a reason, it is kept in the history.`, "Recall");
    if (reason !== null) run("/api/lots/hold", { sku_id: sku, lot, reason }, (r) => `${num(r.held)} ${t.unit} on hold. Orders get other stock where there is some.`);
  };
  const csv = () => {
    const cell = (v: any) => { const s = String(v ?? ""); return `"${(/^[=+\-@\t\r]/.test(s) ? "'" : "") + s.replace(/"/g, '""')}"`; };
    const text = [["order", "customer", "delivered to", "place", "quantity", "status", "shipped"], ...t.orders.map((o: any) => [o.number, o.customer, o.ship_to, o.place, o.qty, o.status, o.shipped])].map((r) => r.map(cell).join(",")).join("\r\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob(["\ufeff" + text], { type: "text/csv" }));
    a.download = `lot-${t.lot}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  };
  const List = ({ rows, empty }: { rows: any[]; empty: string }) => <table><tbody>{rows.map((o) => <tr key={o.id}><td className="mono nowrap"><Open kind="order" id={o.id}>{o.number}</Open></td><td>{o.customer}{o.ship_to && o.ship_to !== o.customer && <span className="muted"> · {o.ship_to}</span>}<div className="muted tiny">{o.place}</div></td><td className="num">{num(o.qty)}</td><td className="nowrap">{o.shipped ? <span className="mono small">{fmtT(o.shipped)}</span> : <Chip s={o.status} />}</td></tr>)}{!rows.length && <tr><td className="empty">{empty}</td></tr>}</tbody></table>;
  return (
    <>
      <div className="row between wrap" style={{ marginBottom: 14 }}><div><h2>Lot {t.lot}</h2><div className="ink2">{t.name} <span className="mono small muted">{t.sku}</span></div></div>
        <div className="row wrap"><button className="btn" onClick={onBack}>Other lots</button><button className="btn" disabled={!t.orders.length} onClick={csv}>Download the customer list</button><button className="btn primary" disabled={busy || !t.for_sale} onClick={hold}>{t.for_sale ? "Stop this lot" : t.on_hand ? "All on hold" : "None left here"}</button></div></div>
      <div className="grid g4" style={{ marginBottom: 14 }}>
        <Tile label="On the shelves" value={num(t.on_hand)} sub={`${num(t.for_sale)} still for sale`} />
        <Tile label="Picked, still in the building" value={num(t.inside)} sub={inside.length ? `on ${num(inside.length)} order${inside.length === 1 ? "" : "s"}, not shipped yet` : "on no order"} />
        <Tile label="Already gone" value={num(t.gone)} sub={t.unit} />
        <Tile label="Customers to call" value={num(t.customers)} sub={`${num(shipped.length)} shipped order${shipped.length === 1 ? "" : "s"}`} />
      </div>
      <div className="grid split">
        <div className="grid">
          <Panel title="Still in the building" tight><List rows={inside} empty="No open order has any of it." /></Panel>
          <Panel title="Shipped" tight><List rows={shipped} empty="None of it has left." /></Panel>
        </div>
        <Panel title="Where the rest is" tight><table><tbody>{t.stock.map((s: any) => <tr key={s.id}><td className="mono">{s.loc}<div className="muted tiny">{s.lpn}</div></td><td className="num">{num(s.qty)}</td><td>{s.status === "available" ? <span className="muted small">For sale</span> : <Chip label={s.status === "hold" ? "On hold" : NAME[s.status]} tone={TONE[s.status]} />}</td></tr>)}{!t.stock.length && <tr><td className="empty">Nothing left.</td></tr>}</tbody></table></Panel>
      </div>
    </>
  );
}

function Lots() {
  const [q, setQ] = useState("");
  const [at, setAt] = useState<{ sku: number; lot: string } | null>(null);
  const { data, error } = useLiveApi<any>(at ? null : `/api/lots?q=${encodeURIComponent(q)}`, 0);
  if (at) return <Trace {...at} onBack={() => setAt(null)} />;
  return (
    <>
      <div className="filters"><input type="search" autoFocus placeholder="Lot number or product" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      <div className="panel scroll">{!data ? <Loading error={error} what="lots" /> : <table>
        <thead><tr><th>Lot</th><th>Product</th><th className="num">In stock</th><th className="num">On hold</th><th className="num">Went into orders</th></tr></thead>
        <tbody>{data.lots.map((l: any) => <tr key={l.sku_id + l.lot} className="click" tabIndex={0} onClick={() => setAt({ sku: l.sku_id, lot: l.lot })} onKeyDown={(e) => e.key === "Enter" && setAt({ sku: l.sku_id, lot: l.lot })}>
          <td className="mono">{l.lot}</td><td>{l.name}<div className="muted tiny mono">{l.sku}</div></td><td className="num">{num(l.on_hand)}</td><td className="num">{l.held ? num(l.held) : ""}</td><td className="num">{l.picked ? num(l.picked) : ""}</td></tr>)}
          {!data.lots.length && <tr><td colSpan={5} className="empty">{q ? "No lot matches." : "No stock has a lot number yet. Add them in your stock file or when goods arrive."}</td></tr>}</tbody></table>}
        {data && data.total > data.lots.length && <div className="pb small muted">The first {num(data.lots.length)} of {num(data.total)}. Type more to narrow it down.</div>}</div>
    </>
  );
}

export default function Inspect() {
  const [tab, setTab] = useTab("inspect");
  return (
    <div className="page">
      <Head title="Inspect and recall">Goods that cannot be sold yet, the ones orders wait for first. And for a recall: where a lot is, who got it, and one button to stop the rest.</Head>
      <Tabs tabs={[["inspect", "To inspect"], ["lots", "Trace a lot"]]} value={tab} onChange={setTab} />
      {tab === "lots" ? <Lots /> : <ToInspect />}
    </div>
  );
}
