"use client";
import { useEffect, useState } from "react";
import { Head, Loading, Panel, useAct } from "@/components/ui";
import { SKILL_LABEL, fmtT, money, num, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";

const RULES = ["pick_each", "each_orders", "pick_case", "case_orders", "route", "release"];
const SKILLS = ["dock", "lift", "case", "each", "pack"];
type Row = [string, string, (v: any) => string, "up" | "down" | "", number, string];
/** Label, key, how to show it, which direction is better, how big a difference has to be to mean something, and a note. */
const ROWS: Row[] = [
  ["Orders due that made their truck", "on_time", (v) => num(v), "up", 3, ""],
  ["Orders that missed their truck", "missed", (v) => num(v), "down", 3, ""],
  ["Shipped with every line complete", "full", (v) => num(v), "up", 5, ""],
  ["Hours of work", "hours", (v) => `${num(v, 1)} h`, "down", 1, "picking, packing, refills, receiving and loading"],
  ["Paid for the people on shift", "paid", (v) => money(v), "down", 20, "their hours from now on, busy or not"],
  ["Lines picked an hour", "lines_hour", (v) => num(v, 1), "up", 1.5, ""],
  ["Picking trips", "trips", (v) => num(v), "", 0, ""],
  ["Walked and driven", "miles", (v) => `${num(v, 1)} miles`, "down", 1, ""],
];

function Result({ job }: { job: any }) {
  const { before: a, after: b } = job;
  const d = (k: string) => b[k] - a[k];
  const says: [string, string][] = [];
  if (Math.abs(d("missed")) >= 3) says.push([d("missed") > 0 ? "late" : "better", `${num(Math.abs(d("missed")))} ${d("missed") > 0 ? "more" : "fewer"} orders miss their truck.`]);
  if (Math.abs(d("hours")) >= 1) says.push([d("hours") > 0 ? "late" : "better", `${num(Math.abs(d("hours")), 1)} ${d("hours") > 0 ? "more" : "fewer"} hours of work.`]);
  if (Math.abs(d("paid")) >= 20) says.push([d("paid") > 0 ? "late" : "better", `${money(Math.abs(d("paid")))} ${d("paid") > 0 ? "more" : "less"} in pay.`]);
  if (!says.length) says.push(["", "No difference worth mentioning."]);
  return (
    <Panel title="The day, side by side" side={<span className="muted small">{fmtT(job.from)} to {fmtT(job.until)}</span>} tight>
      <div className="pb"><div className="muted small">{job.words.join(". ")}.</div><ul className="changes" style={{ marginTop: 10 }}>{says.map(([k, t]) => <li key={t} className={k}><span style={{ fontWeight: 600 }}>{t}</span></li>)}</ul></div>
      <table><thead><tr><th /><th className="num">As it is</th><th className="num">With the change</th><th className="num">Difference</th></tr></thead>
        <tbody>{ROWS.filter(([, k]) => a[k] != null && b[k] != null).map(([label, k, f, good, min, note]) => { const x = d(k); const real = Math.abs(x) >= min && x !== 0; const fine = good && real ? (x > 0) === (good === "up") : null; return (
          <tr key={k}><td>{label}{note && <div className="muted tiny">{note}</div>}</td><td className="num">{f(a[k])}</td><td className="num">{f(b[k])}</td><td className="num" style={{ color: fine === null ? "var(--muted)" : fine ? "var(--good)" : "var(--bad2)" }}>{x === 0 ? "same" : `${x > 0 ? "+" : "\u2212"}${f(Math.abs(x))}`}</td></tr>); })}
          <tr><td>Last order picked and packed</td><td className="num mono">{fmtT(a.last)}</td><td className="num mono">{fmtT(b.last)}</td><td /></tr></tbody></table>
      <p className="pb small muted" style={{ margin: 0 }}>Two runs of the same day differ a little by themselves, by up to an hour of work or a few orders. Small differences are shown in gray.</p>
    </Panel>);
}

export default function Trial() {
  const { meta, sim } = useLive();
  const { run, busy } = useAct();
  const settings = useApi<any>("/api/settings");
  const job = useApi<any>("/api/trial");
  const [f, setF] = useState<any>({ rules: {}, out: [], volume: 100, earlier: 0, extra: { n: 0, skill: "case", start: 10, end: 18 } });
  const j = job.data;
  const on = j && ["waiting", "running"].includes(j.status);
  const { reload } = job;
  useEffect(() => {
    if (!on) return;
    const t = setInterval(reload, 1500);
    return () => clearInterval(t);
  }, [on, reload]);
  if (!settings.data || !j) return <div className="page"><Loading error={settings.error || job.error} /></div>;
  const rules = settings.data.rules.filter((r: any) => RULES.includes(r.key));
  const picked = (r: any) => f.rules[r.key] ?? r.value;
  const setRule = (r: any, v: any) => setF({ ...f, rules: { ...f.rules, [r.key]: v } });
  const go = async () => { if (await run("/api/trial", { ...f, extra: f.extra.n ? [f.extra] : [] })) reload(); };
  const late = Number(sim?.now.slice(11, 13) || 0) >= 17;
  return (
    <div className="page">
      <Head title="Try a day">Runs {late ? "tonight and all of tomorrow" : "the rest of today"} twice in a private copy, once as it is and once with your change. Nothing on the floor is touched.</Head>
      <div className="grid g2 stack" style={{ alignItems: "start" }}>
        <Panel title="What to change">
          <div style={{ display: "grid", gap: 16 }}>
            <div className="grid g2">{rules.map((r: any) => <label key={r.key} className="field"><span>{r.label}</span>
              {r.kind === "choice" ? <select value={picked(r)} onChange={(e) => setRule(r, e.target.value)}>{r.choices.map((c: any) => <option key={c.value} value={c.value}>{c.label}{c.value === r.value ? " (now)" : ""}</option>)}</select>
                : <input type="number" min={r.min} max={r.max} value={picked(r)} onChange={(e) => setRule(r, e.target.value === "" ? r.value : Number(e.target.value))} />}</label>)}</div>
            <div className="field"><span>Who is missing</span><div className="row wrap">{meta?.workers.map((w: any) => { const x = f.out.includes(w.id); return <button key={w.id} type="button" className={"pill sm" + (x ? " on" : "")} aria-pressed={x} onClick={() => setF({ ...f, out: x ? f.out.filter((i: number) => i !== w.id) : [...f.out, w.id] })}>{w.name}</button>; })}</div></div>
            <div className="field"><span>Extra people</span><div className="row wrap">
              <input type="number" min={0} max={20} value={f.extra.n} aria-label="How many" style={{ width: 70 }} onChange={(e) => setF({ ...f, extra: { ...f.extra, n: Math.max(0, Math.min(20, Number(e.target.value))) } })} />
              <select value={f.extra.skill} aria-label="Doing what" style={{ width: 190 }} onChange={(e) => setF({ ...f, extra: { ...f.extra, skill: e.target.value } })}>{SKILLS.map((k) => <option key={k} value={k}>{SKILL_LABEL[k]}</option>)}</select>
              <input type="number" min={0} max={23} value={f.extra.start} aria-label="From hour" style={{ width: 70 }} onChange={(e) => setF({ ...f, extra: { ...f.extra, start: Number(e.target.value) } })} /><span className="muted">to</span>
              <input type="number" min={1} max={24} value={f.extra.end} aria-label="To hour" style={{ width: 70 }} onChange={(e) => setF({ ...f, extra: { ...f.extra, end: Number(e.target.value) } })} /><span className="muted small">o&apos;clock</span></div></div>
            <div className="grid g2"><label className="field"><span>Orders still to come: {f.volume}%</span><input type="range" min={50} max={200} step={5} value={f.volume} onChange={(e) => setF({ ...f, volume: Number(e.target.value) })} /></label>
              <label className="field"><span>Trucks leave earlier by {f.earlier} minutes</span><input type="range" min={0} max={120} step={10} value={f.earlier} onChange={(e) => setF({ ...f, earlier: Number(e.target.value) })} /></label></div>
            <div className="row"><button className="btn primary" disabled={busy || on} onClick={go}>{on ? "Running" : "Run both days"}</button><span className="small muted">Takes one or two minutes.</span></div>
          </div>
        </Panel>
        {on ? <Panel title="Running both days"><div className="meter" role="progressbar" aria-valuenow={Math.round(100 * j.progress)}><i style={{ width: `${Math.max(2, 100 * j.progress)}%` }} /></div><p className="muted small mt" style={{ marginBottom: 0 }}>{j.status === "waiting" ? "Waiting for another trial to finish." : j.progress < 0.5 ? "The day as it is" : "The day with your change"}. You can leave this screen and come back.</p></Panel>
          : j.status === "done" ? <Result job={j} />
          : j.status === "failed" ? <div className="note bad">The trial stopped: {j.error}</div>
          : <Panel title="For example"><ul className="ink2" style={{ paddingLeft: 20, margin: 0 }}><li>What would picking one order at a time cost?</li><li>Can we do without two people this afternoon?</li><li>Do we need help if a third more orders come in?</li><li>What if every truck had to leave half an hour earlier?</li></ul></Panel>}
      </div>
    </div>
  );
}
