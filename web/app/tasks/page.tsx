"use client";
import { useState } from "react";
import { useDetail } from "@/components/detailctx";
import { Chip, Head, Kind, Loading, Term, useAct, useLiveApi, press } from "@/components/ui";
import { KIND_COLOR, KIND_LABEL, fmtT, hrs, num } from "@/lib/api";
import { useLive } from "@/lib/live";

export default function Tasks() {
  const { meta } = useLive();
  const { open } = useDetail();
  const { run, busy } = useAct();
  const [f, setF] = useState({ status: "open", kind: "", worker_id: "", q: "" });
  const qs = Object.entries(f).filter(([, v]) => v).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");
  const { data, error } = useLiveApi<any>(`/api/tasks?${qs}&limit=250`, 4000);
  const set = (k: keyof typeof f, v: string) => setF({ ...f, [k]: v });
  return (
    <div className="page">
      <Head title="Tasks" actions={<a className="btn" href={`/print?what=work${f.kind ? `&kind=${f.kind}` : ""}${f.worker_id ? `&worker_id=${f.worker_id}` : ""}`} target="_blank" rel="noreferrer">Print released work</a>}>Every job on the floor, in the order it will be done. Give one to a person or move it up, and the rest of the plan arranges itself around it. <Term t="Interleaving">Interleaving</Term> gives lift drivers a second job on the way back.</Head>
      <div className="filters">
        <select className="pillsel" aria-label="Status" value={f.status} onChange={(e) => set("status", e.target.value)}><option value="open">To do and under way</option><option value="active">Under way</option><option value="released">Released</option><option value="planned">Planned</option><option value="done">Done</option></select>
        <select className="pillsel" aria-label="Person" value={f.worker_id} onChange={(e) => set("worker_id", e.target.value)}><option value="">Everybody</option>{meta?.workers.map((w: any) => <option key={w.id} value={w.id}>{w.name}</option>)}</select>
        <input type="search" placeholder="Task number or reason" value={f.q} onChange={(e) => set("q", e.target.value)} />
      </div>
      {data && <div className="filters">
        <button className={"pill sm" + (f.kind ? "" : " on")} onClick={() => set("kind", "")}>All work</button>
        {Object.keys(KIND_LABEL).filter((k) => data.counts[k] || f.kind === k).map((k) => <button key={k} className={"pill sm" + (f.kind === k ? " on" : "")} onClick={() => set("kind", f.kind === k ? "" : k)}><i className="kdot" style={{ background: KIND_COLOR[k], margin: 0 }} />{KIND_LABEL[k]}<span className="count" style={{ margin: 0 }}>{num(Object.values((data.counts[k] || {}) as Record<string, number>).reduce((a, b) => a + b, 0))}</span></button>)}
      </div>}
      <div className="panel scroll">
        {!data ? <Loading error={error} what="tasks" /> :
          <table><thead><tr><th>Work</th><th>What</th><th>Person</th><th>When</th><th>Needed by</th><th className="num">Time</th><th>Status</th><th /></tr></thead>
            <tbody>{data.tasks.map((t: any) => (
              <tr key={t.id} className="click" {...press(() => open("task", t.id))}>
                <td className="nowrap"><Kind k={t.kind} /><div className="muted tiny mono">{t.number}</div></td>
                <td>{t.what}<div className="muted tiny" style={{ maxWidth: 520 }}>{t.why}</div></td>
                <td className="nowrap">{t.worker || <span className="muted">Nobody yet</span>}{t.fixed && <div className="tiny muted">chosen by hand</div>}</td>
                <td className="mono small nowrap">{fmtT(t.start || t.plan_start, "time")}{(t.end || t.plan_end) && ` to ${fmtT(t.end || t.plan_end, "time")}`}</td>
                <td className="mono small nowrap">{fmtT(t.due)}</td>
                <td className="num">{hrs((t.actual_s || t.std_s) / 60)}</td>
                <td className="nowrap"><Chip s={t.status} />{t.boost > 0 && <> <Chip label="Next up" tone="warn" /></>}</td>
                <td className="right">{["planned", "released"].includes(t.status) && <button className="btn sm" disabled={busy} onClick={(e) => { e.stopPropagation(); run(`/api/tasks/${t.id}/boost`, { boost: t.boost > 0 ? 0 : 1 }, t.boost > 0 ? "Back to its normal place." : "Moved up. It is done next."); }}>{t.boost > 0 ? "Undo" : "Do next"}</button>}</td>
              </tr>))}
              {!data.tasks.length && <tr><td colSpan={8} className="empty">No tasks here right now.</td></tr>}</tbody></table>}
        {data && data.total > data.tasks.length && <div className="pb small muted">The first {num(data.tasks.length)} of {num(data.total)}. Filter to see others.</div>}
      </div>
    </div>
  );
}
