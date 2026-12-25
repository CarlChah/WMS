"use client";
import { useEffect, useState } from "react";
import FloorMap, { type Cell } from "@/components/FloorMap";
import { Chip, Head, Loading, Open, Panel, Tabs, Term, Tile, useAct, useLiveApi, useTab, press } from "@/components/ui";
import { api, money, num } from "@/lib/api";

function Moves() {
  const [fresh, setFresh] = useState(0);
  const { data, error, reload } = useLiveApi<any>(`/api/slotting${fresh ? "?fresh=true" : ""}`, 0);
  const { run, busy } = useAct();
  const [sel, setSel] = useState<Set<number>>(new Set());
  if (!data) return <Loading error={error} what="better locations" />;
  const moves = data.moves.filter((m: any) => !m.status || m.status === "new");
  const chosen = moves.filter((m: any) => sel.has(m.sku_id));
  const toggle = (id: number) => { const s = new Set(sel); if (!s.delete(id)) s.add(id); setSel(s); };
  const start = async (ms: any[]) => {
    const r = await run("/api/slotting", { moves: ms.map((m) => ({ sku_id: m.sku_id, from_id: m.from_id, to_id: m.to_id, swap_id: m.swap_id })) }, (x) => `${x.started} move${x.started === 1 ? "" : "s"} sent to the floor. They are done when nothing more urgent waits.`);
    if (r) { setSel(new Set()); reload(); }
  };
  const quick = moves.filter((m: any) => m.payback_days <= 10);
  const tot = (["case", "each"] as const).map((k) => data.kinds[k]).filter(Boolean);
  const hb = tot.reduce((a, k) => a + k.hours_before, 0), ha = tot.reduce((a, k) => a + k.hours_after, 0);
  return (
    <>
      <div className="grid g4" style={{ marginBottom: 14 }}>
        <Tile label="Picking time saved" value={hb ? num(100 - (100 * ha) / hb, 1) : "0"} unit="%" sub={`${num(hb - ha, 1)} hours less a day`} term="Slotting" />
        <Tile label="Worth in a year" value={money(tot.reduce((a, k) => a + k.year, 0))} sub="after the cost of moving" />
        <Tile label="Moves that pay back in ten days" value={num(quick.length)} sub={`of ${num(moves.length)} suggested`} />
        <Tile label="On the floor now" value={num(data.under_way)} sub={`${num(data.free)} pick locations are free`} />
      </div>
      {data.new.length > 0 && <Panel title="Products without a pick location" tight><table><tbody>{data.new.map((n: any) => <tr key={n.sku_id}><td><Open kind="sku" id={n.sku_id}>{n.name}</Open></td><td className="right">{n.options.map((o: any) => <button key={o.loc_id} className="btn sm" style={{ marginLeft: 6 }} title={[o.why].flat().join(", ")} disabled={busy} onClick={() => run(`/api/skus/${n.sku_id}/face`, { loc_id: o.loc_id }, `${n.name} is picked from ${o.loc} now.`)}>{o.loc}</button>)}</td></tr>)}</tbody></table></Panel>}
      <Panel title="Suggested moves" side={<><button className="btn sm" disabled={busy} onClick={() => setFresh(fresh + 1)}>Look again</button>
        <button className="btn sm" disabled={busy || !quick.length} onClick={() => setSel(new Set(quick.map((m: any) => m.sku_id)))}>Choose the {quick.length} quick wins</button>
        <button className="btn sm primary" disabled={busy || !chosen.length} onClick={() => start(chosen)}>{chosen.length ? `Start ${chosen.length} move${chosen.length > 1 ? "s" : ""}` : "Start moves"}</button></>} tight>
        <table><thead><tr><th style={{ width: 36 }} /><th>Product</th><th>From</th><th>To</th><th className="num">Lines a day</th><th className="num">Saves a day</th><th className="num">Takes</th><th className="num">Pays back in</th></tr></thead>
          <tbody>{moves.map((m: any) => <tr key={m.sku_id} className={"click" + (sel.has(m.sku_id) ? " sel" : "")} {...press(() => toggle(m.sku_id))}>
            <td><input type="checkbox" aria-label={`Move ${m.name}`} checked={sel.has(m.sku_id)} readOnly tabIndex={-1} /></td><td><Open kind="sku" id={m.sku_id}>{m.name}</Open> <span className="muted tiny">{m.abc}</span></td><td className="mono">{m.from}</td><td className="mono">{m.to}{m.swap_name && <div className="muted tiny">trades places with {m.swap_name}</div>}</td><td className="num">{num(m.lines_day, 1)}</td><td className="num">{num(m.saves_min_day, 1)} min</td><td className="num">{num(m.minutes)} min</td><td className="num">{num(m.payback_days, 1)} days</td></tr>)}
            {!moves.length && <tr><td colSpan={8} className="empty">Every product is where it should be.</td></tr>}</tbody></table>
      </Panel>
      <p className="small muted mt">How it is worked out: the real pick trips of the last days are walked again with products in other places. Fast sellers move toward the start of the route, products ordered together move closer, heavy ones to waist height. A move is only suggested when the walking it saves is worth more than the work of moving.</p>
    </>
  );
}

function Locations() {
  const [q, setQ] = useState("");
  const [empty, setEmpty] = useState(false);
  useEffect(() => { const p = new URLSearchParams(window.location.search).get("q"); if (p) setQ(p); }, []);
  const { data, error } = useLiveApi<any[]>(`/api/locations?q=${encodeURIComponent(q)}&empty=${empty}&limit=200`, 0);
  const { run, busy } = useAct();
  return (
    <>
      <div className="filters"><input type="search" placeholder="Location or product, such as A03" value={q} onChange={(e) => setQ(e.target.value)} /><label className="row small"><input type="checkbox" checked={empty} onChange={(e) => setEmpty(e.target.checked)} />Only empty ones</label><a className="btn sm" href={`/print?what=locations&q=${encodeURIComponent(q)}`} target="_blank" rel="noreferrer">Print location labels</a></div>
      <div className="panel scroll">{!data ? <Loading error={error} what="locations" /> :
        <table><thead><tr><th>Location</th><th>Kind</th><th>Product</th><th className="num">Quantity</th><th /></tr></thead><tbody>{data.map((l) => <tr key={l.id}><td className="mono">{l.code}</td><td className="small">{{ case: "Case picking", each: "Piece picking", reserve: "Reserve", dock: "Dock" }[l.kind as string] || l.kind}{l.zone === "chilled" && <> <Chip label="Chilled" tone="acc" /></>}{l.hazmat && <> <Chip label="Hazardous" tone="warn" /></>}</td><td>{l.sku_id ? <Open kind="sku" id={l.sku_id}>{l.name}</Open> : <span className="muted">Empty</span>}</td><td className="num">{l.qty ? num(l.qty) : ""}</td>
          <td className="right">{l.blocked && <Chip label="Out of use" tone="bad" />} <button className="btn sm" disabled={busy} onClick={() => run(`/api/locations/${l.id}/block`, { blocked: !l.blocked }, l.blocked ? `${l.code} is in use again.` : `${l.code} is out of use. New pallets go elsewhere.`)}>{l.blocked ? "Use it again" : "Take out of use"}</button></td></tr>)}
          {!data.length && <tr><td colSpan={5} className="empty">No location matches.</td></tr>}</tbody></table>}
        {data && data.length === 200 && <div className="pb small muted">The first 200. Type more to narrow it down.</div>}</div>
    </>
  );
}

function Heat() {
  const [cell, setCell] = useState<Cell | null>(null);
  const [rows, setRows] = useState<any[] | null>(null);
  const pick = (c: Cell) => {
    setCell(c);
    setRows(null);
    const p2 = (n: number) => String(n).padStart(2, "0");
    api(`/api/locations?q=${c.shelf ? "S" : "A"}${p2(c.aisle)}-${p2(c.bay)}&limit=20`).then(setRows).catch(() => setRows([]));
  };
  return (
    <div className="grid split">
      <Panel title="Where the picking happens" side={<span className="small muted">Bright bays far from the start are the ones to fix</span>} tight><FloorMap onCell={pick} mark={cell ? [{ x: cell.x, y: cell.y }] : undefined} /></Panel>
      <Panel title={cell ? `Aisle ${cell.aisle}, bay ${cell.bay}` : "One bay"} tight>
        {!cell ? <div className="empty">Click a rack on the map to see what is in it.</div> : !rows ? <Loading /> :
          <table><tbody>{rows.map((l) => <tr key={l.id}><td className="mono">{l.code}<div className="muted tiny">{l.kind === "reserve" ? "reserve" : "pick location"}</div></td><td>{l.sku_id ? <Open kind="sku" id={l.sku_id}>{l.name}</Open> : <span className="muted">Empty</span>}</td><td className="num">{l.qty ? num(l.qty) : ""}</td></tr>)}</tbody></table>}
      </Panel>
    </div>
  );
}

export default function Storage() {
  const [tab, setTab] = useTab("moves");
  return (
    <div className="page">
      <Head title="Where to store">Which product belongs in which <Term t="Pick location">pick location</Term>, what a better place saves, and whether the move is worth the work.</Head>
      <Tabs tabs={[["moves", "Better locations"], ["heat", "Heat map"], ["locations", "All locations"]]} value={tab} onChange={setTab} />
      {tab === "heat" ? <Heat /> : tab === "locations" ? <Locations /> : <Moves />}
    </div>
  );
}
