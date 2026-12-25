"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { PRIORITY, api, fmtT, money, num, span } from "@/lib/api";
import { useLive } from "@/lib/live";
import { useDetail } from "./detailctx";
import { Lines, blank, type Line } from "./pickers";
import { AddressFields, type Place } from "./records";
import { Drawer, Kind, useAct } from "./ui";

/** What one order does to the plan: when it is ready, who picks it, and what sharing a trip saves. */
export function Impact({ r, title }: { r: any; title: string }) {
  const picks = r.tasks.filter((t: any) => t.stops.length);
  const slack = r.slack_min;
  return (
    <div className="impact">
      <div>
        <div className="eyebrow">{title}</div>
        <div className="big">{r.eta ? <>Ready {fmtT(r.eta)}{r.route && <>, leaves {fmtT(r.due)}</>}</> : "Waits for stock"}</div>
        {r.eta && <div style={{ color: r.on_time ? "var(--good)" : "var(--bad2)", marginTop: 4 }}>{r.on_time ? `${span(slack)} before the ${r.route} truck` : `${span(slack)} too late for the ${r.route} truck`}</div>}
      </div>
      {!!r.short.length && <div className="note warn">{r.short.map((s: any) => `${s.name}: ${num(s.short)} of ${num(s.qty)} not in stock`).join(". ")}.</div>}
      <div className="stats">
        <div><b>{num(r.extra_ft)} ft</b><small>extra walking ({num(r.alone_ft)} ft on its own)</small></div>
        <div><b>{num(r.saved_min, 1)} min</b><small>of labor saved, {money(r.saved_usd, 2)}</small></div>
        <div><b style={{ color: r.late_after > r.late_before ? "var(--bad2)" : undefined }}>{r.late_after}</b><small>orders late in the plan ({r.late_before} before)</small></div>
        <div><b>{r.seconds} s</b><small>to plan {num(r.orders)} orders again</small></div>
      </div>
      {!!picks.length && <div>
        {picks.map((t: any) => (
          <div key={t.id} className="small" style={{ marginBottom: 6 }}>
            <Kind k={t.kind} /> {t.worker ? <>by <b>{t.worker}</b> </> : ""}{t.under_way ? "on a trip already under way" : t.plan_start ? `at ${fmtT(t.plan_start, "time")}` : ""}{t.others ? `, together with ${t.others} other order${t.others > 1 ? "s" : ""}` : ", on a trip of its own"}.
            <span className="muted"> {t.stops.slice(0, 4).map((s: any) => `${s.qty} × ${s.sku} at ${s.loc}`).join(" · ")}{t.stops.length > 4 && ` · and ${t.stops.length - 4} more`}</span>
          </div>
        ))}
      </div>}
      {!!r.changes.length && <div>
        <div className="eyebrow" style={{ marginBottom: 6 }}>What changes in the plan</div>
        <ul className="changes">{r.changes.slice(0, 6).map((c: any, i: number) => <li key={i} className={c.kind}><span>{c.text}</span></li>)}</ul>
      </div>}
    </div>
  );
}

/** Many lines at once: copied from a spreadsheet, or typed as "code quantity". */
function Paste({ onLines }: { onLines: (l: Line[]) => void }) {
  const [text, setText] = useState("");
  const [bad, setBad] = useState("");
  const [busy, setBusy] = useState(false);
  const read = async () => {
    setBusy(true);
    const out: Line[] = [], wrong: string[] = [];
    for (const row of text.split(/\r?\n/).map((r) => r.trim()).filter(Boolean)) {
      const m = /^(.*?)[\s,;:x×*]+(\d+)$/i.exec(row);
      const code = (m ? m[1] : row).trim();
      const hit = (await api(`/api/skus?q=${encodeURIComponent(code)}&limit=5`).catch(() => [])) as any[];
      const s = hit.find((h) => h.code.toLowerCase() === code.toLowerCase()) || (hit.length === 1 ? hit[0] : null);
      if (s && m) out.push({ ...blank(), sku: s, qty: m[2] });
      else wrong.push(row);
    }
    setBusy(false);
    if (out.length) onLines(out);
    setBad(wrong.length ? `Not understood: ${wrong.slice(0, 4).join("; ")}${wrong.length > 4 ? ` and ${wrong.length - 4} more` : ""}` : "");
    if (!wrong.length) setText("");
  };
  return (
    <details>
      <summary className="small muted" style={{ cursor: "pointer" }}>Paste many lines at once</summary>
      <textarea rows={4} placeholder={"C0105 12\nE0530 6"} value={text} onChange={(e) => setText(e.target.value)} style={{ margin: "8px 0" }} aria-label="Lines to paste, one product code and quantity a row" />
      {bad && <div className="note warn" style={{ marginBottom: 8 }}>{bad}</div>}
      <button type="button" className="btn sm" disabled={busy || !text.trim()} onClick={read}>{busy ? "Reading" : "Add these lines"}</button>
    </details>
  );
}

/** Add an order. Its effect on the running plan shows while it is typed, before anything is saved. */
export default function NewOrder({ onClose }: { onClose: () => void }) {
  const { meta, sim } = useLive();
  const { open } = useDetail();
  const { run, busy } = useAct();
  const [cust, setCust] = useState("");
  const [find, setFind] = useState("");
  const [lines, setLines] = useState<Line[]>([blank()]);
  const [due, setDue] = useState("");
  const [pr, setPr] = useState("");
  const [note, setNote] = useState("");
  const [to, setTo] = useState<Place | null>(null);
  const [view, setView] = useState<any>(null);
  const [error, setError] = useState("");
  const [wait, setWait] = useState(false);
  const [done, setDone] = useState<any>(null);
  const seq = useRef(0);
  const customers = useMemo(() => (meta?.customers || []).filter((c: any) => `${c.code} ${c.name}`.toLowerCase().includes(find.toLowerCase())), [meta, find]);
  const body = useMemo(() => {
    const ls = lines.filter((l) => l.sku && Number(l.qty) > 0).map((l) => ({ ...(l.sku!.kind === "kit" ? { sku: l.sku!.code } : { sku_id: l.sku!.id }), qty: Math.round(Number(l.qty)) }));
    if (!cust || !ls.length) return null;
    return { customer_id: Number(cust), lines: ls, ...(due ? { ship_by: due } : {}), ...(pr ? { priority: Number(pr) } : {}), ...(note ? { note } : {}), ...(to ? { ship_to: to.ship_to, address: to } : {}) };
  }, [cust, lines, due, pr, note, to]);
  const key = body ? JSON.stringify({ ...body, note: "", ship_to: "", address: null }) : "";
  useEffect(() => {
    if (!key) {
      setView(null);
      return;
    }
    const mine = ++seq.current;
    setWait(true);
    const id = setTimeout(() => {
      api("/api/orders/preview", { body: JSON.parse(key) }).then((r) => { if (mine === seq.current) { setView(r); setError(""); } })
        .catch((e) => { if (mine === seq.current) { setView(null); setError(e.message); } }).finally(() => mine === seq.current && setWait(false));
    }, 450);
    return () => clearTimeout(id);
  }, [key]);
  const save = async () => {
    const r = await run("/api/orders", body, (x) => `${x.number} is in the plan.`);
    if (r) setDone(r);
  };
  if (done) return (
    <Drawer title={`${done.number} is in the plan`} onClose={onClose} wide>
      <Impact r={done} title="The plan with this order" />
      <div className="row wrap mt">
        <button className="btn primary" onClick={() => { onClose(); open("order", done.id); }}>Open the order</button>
        <button className="btn" onClick={() => { setDone(null); setView(null); setLines([blank()]); setNote(""); setTo(null); }}>Add another</button>
      </div>
    </Drawer>
  );
  return (
    <Drawer title="New order" onClose={onClose} wide>
      <div style={{ display: "grid", gap: 14 }}>
        <div className="grid g2 stack">
          <label className="field"><span>Customer</span>
            <input type="search" placeholder="Filter customers" value={find} onChange={(e) => setFind(e.target.value)} />
            <select value={cust} onChange={(e) => setCust(e.target.value)} required>
              <option value="">Choose a customer</option>
              {customers.map((c: any) => <option key={c.id} value={c.id}>{c.name} · {c.route}</option>)}
            </select></label>
          <div style={{ display: "grid", gap: 10 }}>
            <label className="field"><span>Priority</span><select value={pr} onChange={(e) => setPr(e.target.value)}><option value="">As usual for this customer</option>{[1, 2, 3].map((p) => <option key={p} value={p}>{PRIORITY[p]}</option>)}</select></label>
            <label className="field"><span>Ship by (empty: the next truck it can make)</span><input type="datetime-local" value={due} min={sim?.now.slice(0, 16)} onChange={(e) => setDue(e.target.value)} /></label>
          </div>
        </div>
        <div><div className="eyebrow" style={{ marginBottom: 6 }}>Products</div><Lines lines={lines} onChange={setLines} unit="Quantity" sets /></div>
        <Paste onLines={(l) => setLines([...lines.filter((x) => x.sku), ...l])} />
        {to ? <div><div className="eyebrow" style={{ marginBottom: 6 }}>Deliver to</div><AddressFields value={to} onChange={setTo} name /><button type="button" className="btn sm mt" onClick={() => setTo(null)}>Use the customer's own address</button></div>
          : <div><button type="button" className="btn sm" onClick={() => setTo({ ship_to: "", street: "", city: "", state: "", zip: "" })}>Deliver to another address</button></div>}
        <label className="field"><span>Note for packing (optional)</span><input type="text" maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} /></label>
        {error && <div className="note bad">{error}</div>}
        {view ? <div style={{ opacity: wait ? 0.55 : 1 }}><Impact r={view} title="If you add this order now" /></div>
          : <div className="note">{wait ? "Planning with this order in it" : "Choose a customer and a product to see what the order does to the plan before you save it."}</div>}
        <div className="row"><button className="btn primary" disabled={!body || busy} onClick={save}>{busy ? "Adding" : "Add the order"}</button><button className="btn" onClick={onClose}>Cancel</button></div>
      </div>
    </Drawer>
  );
}
