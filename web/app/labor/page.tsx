"use client";
import { useMemo, useState } from "react";
import { Chip, Drawer, Head, Loading, Open, Panel, Term, Tile, useAct, useLiveApi } from "@/components/ui";
import { Legend, useWidth } from "@/components/charts";
import { SKILL_COLOR, SKILL_LABEL, clock, fmtT, money, num, parseT } from "@/lib/api";
import { useLive } from "@/lib/live";

const SKILLS = Object.keys(SKILL_LABEL);

/** Work needed each hour by kind, stacked, with the people on shift as a line over it. */
function NeedChart({ d, before }: { d: any; before?: any }) {
  const [hover, setHover] = useState<number | null>(null);
  const [size, W] = useWidth();
  const H = 230, L = 34, R = 8, T = 10, B = 24;
  const hrs: number[] = d.hours;
  const tot = hrs.map((_, i) => SKILLS.reduce((a, k) => a + (d.need[k]?.[i] || 0), 0));
  const max = Math.max(1, ...tot, ...d.have, ...(before?.have || [])) * 1.08;
  const band = (W - L - R) / Math.max(1, hrs.length);
  const y = (v: number) => T + (1 - v / max) * (H - T - B);
  const line = (have: number[]) => have.map((v, i) => `${i ? "L" : "M"}${L + band * i} ${y(v)} H${L + band * (i + 1)}`).join(" ");
  const step = max > 16 ? 5 : max > 8 ? 4 : 2;
  return (
    <div className="chart" ref={size}>
      <Legend items={[...SKILLS.filter((k) => (d.total[k] || 0) > 0).map((k) => ({ label: SKILL_LABEL[k], color: SKILL_COLOR[k] })), { label: "People on shift", color: "#ecebe8" }]} />
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Work needed and people on shift by hour">
        {Array.from({ length: Math.floor(max / step) + 1 }, (_, i) => i * step).map((v) => <g key={v}><line x1={L} x2={W - R} y1={y(v)} y2={y(v)} stroke="hsla(0,0%,100%,.08)" /><text x={L - 7} y={y(v) + 4} textAnchor="end" fontSize="11" fill="#8e8d89" fontFamily="var(--mono)">{v}</text></g>)}
        {hrs.map((h, i) => {
          let at = 0;
          return <g key={h} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
            <rect x={L + band * i} y={T} width={band} height={H - T - B} fill={hover === i ? "hsla(0,0%,100%,.05)" : "transparent"} />
            {SKILLS.map((k) => { const v = d.need[k]?.[i] || 0; if (v < 0.02) return null; const top = y(at + v), h0 = y(at) - top; at += v; return <rect key={k} x={L + band * i + band * 0.16} y={top + 1} width={band * 0.68} height={Math.max(0.5, h0 - 1.5)} rx="1.5" fill={SKILL_COLOR[k]} />; })}
            {i % Math.ceil(24 / band) === 0 && <text x={L + band * (i + 0.5)} y={H - 7} textAnchor="middle" fontSize="11" fill="#8e8d89" fontFamily="var(--mono)">{String(h).padStart(2, "0")}</text>}
          </g>;
        })}
        {before && <path d={line(before.have)} fill="none" stroke="#8e8d89" strokeWidth="1.5" strokeDasharray="4 4" />}
        <path d={line(d.have)} fill="none" stroke="#ecebe8" strokeWidth="2" />
      </svg>
      {hover != null && <div className="tip" style={{ left: `${((L + band * (hover + 0.5)) / W) * 100}%`, top: 20, transform: hover > hrs.length * 0.6 ? "translateX(-105%)" : "translateX(12px)" }}><b>{clock(hrs[hover] * 60)}</b>{SKILLS.map((k) => (d.need[k]?.[hover] || 0) >= 0.05 && <div key={k}><i className="kdot" style={{ background: SKILL_COLOR[k] }} />{SKILL_LABEL[k]} {num(d.need[k][hover], 1)}</div>)}<div>{num(tot[hover], 1)} needed, {d.have[hover]} here</div></div>}
    </div>
  );
}

/** Who does which work in which hour, as the staffing model puts it. */
function Assign({ d }: { d: any }) {
  return (
    <div className="scroll"><table style={{ minWidth: 560 }}><thead><tr><th className="person-col">Person</th>{d.hours.map((h: number) => <th key={h} className="center" style={{ padding: "9px 2px" }}>{String(h).padStart(2, "0")}</th>)}</tr></thead>
      <tbody>{d.assign.map((p: any) => <tr key={p.id}><td className="nowrap" style={{ padding: "4px 12px" }}>{p.id > 0 ? <Open kind="worker" id={p.id}>{p.name}</Open> : <b>{p.name}</b>}</td>{d.hours.map((h: number) => { const k = p.hours[String(h)]; return <td key={h} style={{ padding: "4px 1px" }}>{k && <div title={`${p.name}, ${clock(h * 60)}: ${SKILL_LABEL[k]}`} style={{ height: 18, borderRadius: 3, background: SKILL_COLOR[k] }} />}</td>; })}</tr>)}</tbody></table></div>
  );
}

function WhatIf({ day, people, onClose }: { day: number; people: any[]; onClose: () => void }) {
  const { run, busy } = useAct();
  const [out, setOut] = useState<number[]>([]);
  const [volume, setVolume] = useState(100);
  const [extra, setExtra] = useState({ n: 0, skill: "case", start: 10, end: 14 });
  const [r, setR] = useState<any>(null);
  const go = async () => setR(await run("/api/labor/whatif", { day, out, volume, extra: Array.from({ length: extra.n }, () => ({ skills: [extra.skill], start: extra.start, end: extra.end })) }));
  return (
    <Drawer title="What if" onClose={onClose} wide>
      <p className="ink2">Try a day with people missing, extra people or more work. Nothing on the floor changes.</p>
      <div className="grid g2 stack">
        <label className="field"><span>Volume: {volume}%</span><input type="range" min={50} max={250} step={5} value={volume} onChange={(e) => setVolume(Number(e.target.value))} /></label>
        <div className="field"><span>Extra people</span><div className="row"><input type="number" min={0} max={20} value={extra.n} aria-label="How many" onChange={(e) => setExtra({ ...extra, n: Math.min(20, Math.max(0, Number(e.target.value))) })} />
          <select value={extra.skill} aria-label="Doing what" onChange={(e) => setExtra({ ...extra, skill: e.target.value })}>{SKILLS.map((k) => <option key={k} value={k}>{SKILL_LABEL[k]}</option>)}</select>
          <input type="number" min={0} max={23} value={extra.start} aria-label="From hour" onChange={(e) => setExtra({ ...extra, start: Number(e.target.value) })} /><span className="muted">to</span><input type="number" min={1} max={24} value={extra.end} aria-label="To hour" onChange={(e) => setExtra({ ...extra, end: Number(e.target.value) })} /></div></div>
      </div>
      <div className="eyebrow section">Who is missing</div>
      <div className="row wrap">{people.map((p) => <button key={p.id} className={"pill sm" + (out.includes(p.id) ? " on" : "")} aria-pressed={out.includes(p.id)} onClick={() => setOut(out.includes(p.id) ? out.filter((i) => i !== p.id) : [...out, p.id])}>{p.name}</button>)}</div>
      <div className="mt"><button className="btn primary" disabled={busy} onClick={go}>{busy ? "Working it out" : "Show the day"}</button></div>
      {r && <div className="impact mt">
        <div className="big">{r.after.short_h > 0.3 ? `${num(r.after.short_h, 1)} person-hours short` : "The work is covered"}</div>
        <div className="stats"><div><b>{num(r.after.work_h, 0)} h</b><small>of work ({num(r.before.work_h, 0)} now)</small></div><div><b>{num(r.after.staff_h, 0)} h</b><small>of people ({num(r.before.staff_h, 0)} now)</small></div><div><b>{num(r.before.short_h, 1)} h</b><small>short as it stands</small></div>{r.extra_cost > 0 && <div><b>{money(r.extra_cost)}</b><small>for the extra people</small></div>}</div>
        <NeedChart d={r.after} before={r.before} />
        <ul className="changes">{r.after.say.map((s: any, i: number) => <li key={i} className={s.kind === "short" ? "late" : s.kind === "ok" || s.kind === "spare" ? "better" : ""}><span>{s.text}</span></li>)}</ul>
      </div>}
    </Drawer>
  );
}

function EditPerson({ p, onClose }: { p: any | null; onClose: () => void }) {
  const { run, busy } = useAct();
  const mins = (s?: string) => { const d = parseT(s); return d ? d.getUTCHours() * 60 + d.getUTCMinutes() : 480; };
  const [f, setF] = useState({ name: p?.name || "", skills: (p?.skills || ["case"]) as string[], a: clock(p ? mins(p.start) : 480), b: clock(p ? mins(p.end) - (p.extra_min || 0) : 990), wage: String(p?.wage ?? 22), temp: false });
  const m = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const body = { name: f.name, skills: f.skills, shift_start: m(f.a), shift_end: m(f.b), wage: Number(f.wage), ...(p ? {} : { temp: f.temp }) };
    if (await run(p ? `/api/workers/${p.id}` : "/api/workers", body, `${f.name} is in the plan.`, { method: p ? "PATCH" : "POST" })) onClose();
  };
  return (
    <Drawer title={p ? p.name : "New person"} onClose={onClose}>
      <form style={{ display: "grid", gap: 14 }} onSubmit={save}>
        <label className="field"><span>Name</span><input type="text" required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
        <div className="field"><span>Can do (the first is the usual job)</span><div className="row wrap">{SKILLS.map((k) => { const i = f.skills.indexOf(k); return <button type="button" key={k} className={"pill sm" + (i >= 0 ? " on" : "")} onClick={() => setF({ ...f, skills: i >= 0 ? f.skills.filter((x) => x !== k) : [...f.skills, k] })}>{i >= 0 && `${i + 1}. `}{SKILL_LABEL[k]}</button>; })}</div></div>
        <div className="grid g2"><label className="field"><span>Starts</span><input type="time" className="timein" required value={f.a} onChange={(e) => setF({ ...f, a: e.target.value })} /></label><label className="field"><span>Ends</span><input type="time" className="timein" required value={f.b} onChange={(e) => setF({ ...f, b: e.target.value })} /></label></div>
        <label className="field"><span>Dollars an hour</span><input type="number" step="0.5" min={0} value={f.wage} onChange={(e) => setF({ ...f, wage: e.target.value })} /></label>
        {!p && <label className="row small"><input type="checkbox" checked={f.temp} onChange={(e) => setF({ ...f, temp: e.target.checked })} />Temporary, starts a little slower than standard</label>}
        <div className="row"><button className="btn primary" disabled={busy || !f.skills.length}>Save</button>{p && <button type="button" className="btn" disabled={busy} onClick={() => window.confirm(`Remove ${p.name} from the team?`) && run(`/api/workers/${p.id}/leave`, {}, `${p.name} left the team.`).then((r) => r && onClose())}>Remove from the team</button>}</div>
      </form>
    </Drawer>
  );
}

export default function Labor() {
  const { sim } = useLive();
  const [day, setDay] = useState(0);
  const { data: d, error } = useLiveApi<any>(`/api/labor?day=${day}`, 20000);
  const { run, busy } = useAct();
  const [what, setWhat] = useState(false);
  const [edit, setEdit] = useState<any>(undefined);
  const days = useMemo(() => Array.from({ length: 7 }, (_, i) => { const t = parseT(sim?.now); if (!t) return `Day ${i + 1}`; const x = new Date(t.getTime() + i * 864e5); return i === 0 ? "Today" : i === 1 ? "Tomorrow" : ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][x.getUTCDay()]; }), [sim?.now.slice(0, 10)]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return <div className="page"><Loading error={error} what="the labor plan" /></div>;
  return (
    <div className="page">
      <Head title="Labor plan" actions={<><button className="btn" onClick={() => setWhat(true)}>What if</button><button className="btn primary" onClick={() => setEdit(null)}>New person</button></>}>How much work each hour brings, who is there to do it, and who should switch jobs and when.</Head>
      <div className="tabs">{days.map((l, i) => <button key={i} className={"pill" + (i === day ? " on" : "")} onClick={() => setDay(i)}>{l}</button>)}</div>
      <div className="grid g4" style={{ marginBottom: 14 }}>
        <Tile label="Work" value={num(d.work_h, 0)} unit="hours" sub={d.basis} />
        <Tile label="People" value={num(d.staff_h, 0)} unit="hours" sub={`${d.assign.length} people, breaks and slack taken off`} />
        <Tile label="Short" value={<span style={{ color: d.short_h > 0.3 ? "var(--bad2)" : undefined }}>{d.short_h > 0.3 ? num(d.short_h, 1) : 0}</span>} unit="hours" sub={d.short_h > 0.3 ? "that nobody on shift can do" : "every hour is covered"} />
        <Tile label="Busy" value={num((100 * d.work_h) / Math.max(1, d.staff_h), 0)} unit="%" sub="of the time people have" term="Utilization" />
      </div>
      <div className="grid split" style={{ marginBottom: 14 }}>
        <Panel title="Work against people, hour by hour"><NeedChart d={d} /></Panel>
        <Panel title="What to do about it"><ul className="changes">{d.say.map((s: any, i: number) => <li key={i} className={s.kind === "short" ? "late" : s.kind === "ok" || s.kind === "spare" ? "better" : ""}><span>{s.worker_id ? <Open kind="worker" id={s.worker_id}>{s.text}</Open> : s.text}</span></li>)}</ul></Panel>
      </div>
      <Panel title="Best place for everybody" side={<span className="small muted">Fewest uncovered hours first, then fewest switches</span>} tight><Assign d={d} /></Panel>
      {day === 0 && <div className="mt"><Panel title="People" tight>
        <table><thead><tr><th>Person</th><th>Can do</th><th>Shift</th><th className="num"><Term t="Engineered standard">Pace</Term></th><th>Now</th><th /></tr></thead>
          <tbody>{d.people.map((p: any) => <tr key={p.id}><td className="nowrap"><Open kind="worker" id={p.id}>{p.name}</Open></td><td className="small">{p.skills.map((s: string) => SKILL_LABEL[s]).join(", ")}</td><td className="mono small nowrap">{fmtT(p.start, "time")} to {fmtT(p.end, "time")}</td><td className="num">{num(100 * p.pace)}%</td>
            <td className="small">{p.out ? <Chip s="out" /> : p.task ? p.task.what : p.break ? "On break" : p.on ? "Free" : <span className="muted">Off shift</span>}</td>
            <td className="right nowrap">{p.out ? <button className="btn sm" disabled={busy} onClick={() => run(`/api/workers/${p.id}/back`, {}, `${p.name} is back. The plan has changed.`)}>Back</button> : <button className="btn sm" disabled={busy} onClick={() => run(`/api/workers/${p.id}/out`, {}, (r) => `${p.name} is out. ${r.late ? `${r.late} orders are late now.` : "The others take over and every order still makes its truck."}`)}>Out today</button>} <button className="btn sm" onClick={() => setEdit(p)}>Edit</button></td></tr>)}</tbody></table>
      </Panel></div>}
      {what && <WhatIf day={day} people={d.people} onClose={() => setWhat(false)} />}
      {edit !== undefined && <EditPerson p={edit} onClose={() => setEdit(undefined)} />}
    </div>
  );
}
