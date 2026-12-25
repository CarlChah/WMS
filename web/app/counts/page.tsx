"use client";
import { useState } from "react";
import { Chip, Head, Loading, Open, Panel, Term, Tile, useAct, useLiveApi } from "@/components/ui";
import { fmtT, num } from "@/lib/api";

export default function Counts() {
  const { data, error } = useLiveApi<any>("/api/counts", 8000);
  const { run, busy } = useAct();
  const [sel, setSel] = useState<Set<number>>(new Set());
  if (!data) return <div className="page"><Loading error={error} what="counts" /></div>;
  const a = data.accuracy;
  const toggle = (id: number) => { const s = new Set(sel); if (!s.delete(id)) s.add(id); setSel(s); };
  const send = async (ids: number[]) => { if (await run("/api/counts", { loc_ids: ids }, (r) => `${r.added} count${r.added === 1 ? "" : "s"} added. They are done on the way past.`)) setSel(new Set()); };
  return (
    <div className="page">
      <Head title="Counting" actions={<button className="btn primary" disabled={busy || !sel.size} onClick={() => send([...sel])}>{sel.size ? `Count ${sel.size} location${sel.size > 1 ? "s" : ""}` : "Choose locations to count"}</button>}>
        <Term t="Cycle count">Cycle counts</Term> every day instead of one big count a year. The list puts first what sells most, was not counted for longest, or looked wrong.</Head>
      <div className="grid g4" style={{ marginBottom: 14 }}>
        <Tile label="Records right" value={a.counted < 20 ? `${num(a.counted - a.wrong)} of ${num(a.counted)}` : num(a.pct, 0)} unit={a.counted < 20 ? "" : "%"} sub={a.counted < 20 ? "a percentage follows after 20 counts" : `${num(a.counted - a.wrong)} of ${num(a.counted)} counted locations`} />
        <Tile label="Counted today" value={num(a.today)} sub={`the plan is ${data.a_day} a day`} />
        <Tile label="Open counts" value={num(data.open.length)} sub={`${data.open.filter((o: any) => o.urgent).length} urgent`} />
        <Tile label="Corrections" value={num(a.wrong)} sub="where the record was off" />
      </div>
      <div className="grid split">
        <Panel title="Worth counting" side={<button className="btn sm" disabled={busy} onClick={() => send(data.suggested.slice(0, 10).map((s: any) => s.loc_id))}>Count the top ten</button>} tight>
          <table><thead><tr><th style={{ width: 36 }} /><th>Location</th><th>Product</th><th className="num">Record says</th><th>Why</th></tr></thead><tbody>{data.suggested.map((s: any) => (
            <tr key={s.loc_id} className={sel.has(s.loc_id) ? "sel" : ""}><td><input type="checkbox" aria-label={`Count ${s.loc}`} checked={sel.has(s.loc_id)} onChange={() => toggle(s.loc_id)} /></td><td className="mono">{s.loc}</td><td><Open kind="sku" id={s.sku_id}>{s.name}</Open></td><td className="num">{num(s.qty)}</td><td className="small ink2">{s.why.join(", ")}</td></tr>))}
            {!data.suggested.length && <tr><td colSpan={5} className="empty">Nothing needs a count.</td></tr>}</tbody></table>
        </Panel>
        <div className="grid">
          <Panel title="On the floor now" tight><table><tbody>{data.open.map((t: any) => <tr key={t.id}><td className="mono nowrap"><Open kind="task" id={t.id}>{t.loc}</Open></td><td className="small">{t.why}<div className="muted tiny">{t.worker}</div></td><td>{t.urgent && <Chip label="Urgent" tone="warn" />}</td></tr>)}{!data.open.length && <tr><td className="empty">None.</td></tr>}</tbody></table></Panel>
          <Panel title="Counted" tight><table><tbody>{data.done.slice(0, 20).map((t: any) => <tr key={t.id}><td className="mono nowrap"><Open kind="task" id={t.id}>{t.loc}</Open><div className="muted tiny">{fmtT(t.end)}</div></td><td className="small">{t.worker}</td><td className="right">{t.diff ? <Chip label={`${t.diff > 0 ? "+" : ""}${t.diff}`} tone="warn" /> : <Chip label="Right" tone="good" />}</td></tr>)}{!data.done.length && <tr><td className="empty">None yet today.</td></tr>}</tbody></table></Panel>
        </div>
      </div>
    </div>
  );
}
