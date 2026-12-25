"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { useDetail } from "@/components/detailctx";
import { TaskLines } from "@/components/details";
import { Chip, Head, Kind, Loading, Meter, Open, Panel, Tabs, Term, useAct, useLiveApi, useTab, press } from "@/components/ui";
import { KIND_COLOR, KIND_LABEL, SKILL_LABEL, fmtT, minsBetween, money, num, parseT, span } from "@/lib/api";
import { useLive } from "@/lib/live";

/** Everybody's day on one time axis: finished, under way and planned. */
function Schedule() {
  const { data, error } = useLiveApi<any>("/api/schedule", 6000);
  const { open } = useDetail();
  const [px, setPx] = useState(4);
  const box = useRef<HTMLDivElement>(null);
  const now = data ? parseT(data.now)!.getTime() : 0;
  const range = useMemo(() => {
    if (!data) return null;
    const all = data.people.flatMap((p: any) => [p.shift[0], p.shift[1], ...p.tasks.map((t: any) => t.b)]).map((s: string) => parseT(s)?.getTime() || 0).filter(Boolean);
    const a = Math.floor(Math.min(...all) / 3600000) * 3600000, b = Math.ceil(Math.max(...all) / 3600000) * 3600000;
    return { a, b, h: Math.min(24, (b - a) / 3600000) };
  }, [data]);
  const ready = !!data;
  useEffect(() => {
    if (ready && range && box.current) box.current.scrollLeft = ((now - range.a) / 60000) * px - Math.min(220, box.current.clientWidth * 0.2);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, px]);
  if (!data || !range) return <Loading error={error} what="the schedule" />;
  const x = (s: string) => ((parseT(s)!.getTime() - range.a) / 60000) * px;
  const W = range.h * 60 * px;
  return (
    <div className="panel">
      <div className="ph"><h3>Who does what</h3><span className="small muted">Solid is firm, striped can still change</span>
        <div className="seg" role="group" aria-label="Zoom">{[2, 4, 8, 16].map((z) => <button key={z} className={px === z ? "on" : ""} onClick={() => setPx(z)}>{{ 2: "Day", 4: "Shift", 8: "Hours", 16: "Close" }[z]}</button>)}</div></div>
      <div className="gantt" ref={box}>
        <div style={{ width: W + 170 }}>
          <div className="gaxis"><div /><div className="ticks">{Array.from({ length: range.h }, (_, i) => <span key={i} className="tick" style={{ left: i * 60 * px }}>{String(new Date(range.a + i * 3600000).getUTCHours()).padStart(2, "0")}:00</span>)}
            {data.departures.map((d: any, i: number) => <span key={i} className="leaveline" style={{ left: x(d.leaves) }} title={`${d.route} leaves ${fmtT(d.leaves, "time")}`} />)}</div></div>
          {data.people.map((p: any) => (
            <div key={p.id} className="grow-row">
              <div className="who" {...press(() => open("worker", p.id))}>{p.name}<small>{p.out ? "Out today" : p.skills.map((s: string) => SKILL_LABEL[s]).join(", ")}</small></div>
              <div className="lane">
                {!p.out && <span className="gshift" style={{ left: x(p.shift[0]), width: x(p.shift[1]) - x(p.shift[0]) }} />}
                {data.departures.map((d: any, i: number) => <span key={i} className="leaveline" style={{ left: x(d.leaves) }} />)}
                <span className="nowline" style={{ left: ((now - range.a) / 60000) * px }} />
                {p.tasks.filter((t: any) => t.a && t.b).map((t: any) => {
                  const w = Math.max(2, x(t.b) - x(t.a) - 1);
                  return <button key={t.id} className={`gblock ${t.status}${t.late ? " late" : ""}`} style={{ left: x(t.a), width: w, background: undefined, backgroundColor: KIND_COLOR[t.kind] }} onClick={() => open("task", t.id)}
                    title={`${KIND_LABEL[t.kind]} ${t.number}, ${fmtT(t.a, "time")} to ${fmtT(t.b, "time")}${t.n ? `, ${t.n} order${t.n > 1 ? "s" : ""}` : ""}${t.fixed ? ", chosen by hand" : ""}`}>{w > 34 ? (t.n > 1 ? `${KIND_LABEL[t.kind].replace("Pick ", "")} · ${t.n}` : KIND_LABEL[t.kind].replace("Pick ", "")) : ""}</button>;
                })}
              </div>
            </div>
          ))}
        </div>
      </div>
      <div className="wmapfoot">{Object.keys(KIND_LABEL).map((k) => <Kind key={k} k={k} />)}<span><i className="kdot" style={{ background: "none", border: "1px dashed var(--bad)" }} />A truck leaves</span></div>
      {data.unassigned.length > 0 && <div className="pb"><div className="eyebrow" style={{ marginBottom: 6 }}>Waiting for a person ({data.unassigned.length})</div><TaskLines tasks={data.unassigned.slice(0, 12)} /></div>}
    </div>
  );
}

function When() {
  const { data, error } = useLiveApi<any>("/api/release", 6000);
  const { open } = useDetail();
  const { run, busy } = useAct();
  const go = (t: any) => run("/api/release", { departure_id: t.id }, (r) => `${num(r.trips)} trip${r.trips === 1 ? "" : "s"} released. Free people start now.`);
  if (!data) return <Loading error={error} what="the release plan" />;
  return (
    <div className="grid">
      <div className="note">{data.release === "stream"
        ? <>Work is <Term t="Order streaming">streamed</Term>: a trip is handed out about {data.ahead_min} minutes before somebody can start it. Until then the planner keeps improving it, so an order that comes in at ten can still join the ten-fifteen trip.</>
        : <>Work is released in <Term t="Wave">waves</Term>. A trip in a wave that is already on the floor does not change any more. Streaming lets late orders join more trips.</>} Change this under Rules and standards.</div>
      <Panel title="When picking has to be done, truck by truck" tight>
        <table><thead><tr><th>Truck</th><th>Leaves</th><th><Term t="Cut-off">Cut-off</Term></th><th>Picked</th><th className="num">Trips left</th><th>Picking runs</th><th>To spare</th><th /></tr></thead>
          <tbody>{data.trucks.map((t: any) => (
            <tr key={t.id} className="click" {...press(() => open("departure", t.id))}>
              <td><b>{t.route}</b><div className="muted tiny">{t.orders} order{t.orders === 1 ? "" : "s"}, {num(t.lines)} lines</div></td><td className="mono nowrap">{fmtT(t.leaves)}</td><td className="mono nowrap">{fmtT(t.cutoff, "time")}</td>
              <td style={{ minWidth: 130 }}><Meter pct={t.picked} tone={t.late ? "bad" : ""} /><div className="muted tiny" style={{ marginTop: 3 }}>{t.picked}%{t.firm > 0 && `, ${t.firm}% handed out`}</div></td>
              <td className="num">{t.trips || ""}</td>
              <td className="mono nowrap">{t.start ? `${fmtT(t.start, "time")} to ${fmtT(t.finish, "time")}` : t.picked >= 100 ? "done" : "not planned yet"}</td>
              <td className="nowrap">{t.late > 0 ? <Chip label={`${t.late} late`} tone="bad" /> : t.short > 0 ? <Chip label={`${t.short < 1 ? "under 1" : num(t.short)}% out of stock`} tone="warn" /> : t.slack_min != null ? <span className="mono">{span(t.slack_min)}</span> : ""}</td>
              <td className="right">{t.waiting > 0 && <button className="btn sm" disabled={busy} title="Hand out all its picking now, without waiting for the best moment" onClick={(e) => { e.stopPropagation(); go(t); }}>Release now</button>}</td>
            </tr>))}
            {!data.trucks.length && <tr><td colSpan={8} className="empty">No truck has orders waiting.</td></tr>}</tbody></table>
      </Panel>
      <Panel title="Next trips to hand out" tight>
        <table><thead><tr><th>Trip</th><th>Starts</th><th>Person</th><th>Why together</th></tr></thead><tbody>{data.next.map((t: any) => (
          <tr key={t.id} className="click" {...press(() => open("task", t.id))}><td className="nowrap"><Kind k={t.kind} /><div className="muted tiny">{t.what}</div></td><td className="mono nowrap">{fmtT(t.plan_start, "time")}{t.plan_start && data.now && <div className="muted tiny">in {span(Math.max(0, minsBetween(data.now, t.plan_start)))}</div>}</td><td className="nowrap">{t.worker}</td><td className="small ink2">{t.why}</td></tr>))}
          {!data.next.length && <tr><td colSpan={4} className="empty">Everything is handed out.</td></tr>}</tbody></table>
      </Panel>
    </div>
  );
}

function How() {
  const { data, error } = useLiveApi<any>("/api/picking", 30000);
  const { run, busy } = useAct();
  if (!data) return <Loading error={error} what="the comparison of picking methods" />;
  const set = (body: any, say: string) => run("/api/settings", body, say, { method: "PATCH" });
  return (
    <div className="grid">
      <div className="note">The same {num(data.orders)} orders of today, picked in every way. Hours and cost come from the walk and the labor standards, so you can see what a method is worth in this building before you change it.</div>
      {(["case", "each"] as const).map((k) => {
        const d = data.kinds[k];
        if (!d?.rows?.length || !d.orders) return null;
        const max = Math.max(...d.rows.map((r: any) => r.hours));
        const best = Math.min(...d.rows.map((r: any) => r.cost));
        const same = d.rows.every((r: any) => r.cost - best < 0.5);
        const cur = d.rows.find((r: any) => r.method === data.now[k] && r.route === data.now.route);
        return (
          <Panel key={k} title={k === "case" ? "Full cases, on a pallet jack" : "Pieces, on a cart with totes"} side={<span className="small muted">{num(d.orders)} orders, {num(d.lines)} lines</span>} tight>
            <table><thead><tr><th>Method</th><th className="num">Trips</th><th className="num">Miles</th><th style={{ width: "26%" }}>Hours</th><th className="num">Labor</th><th /></tr></thead>
              <tbody>{d.rows.map((r: any) => (
                <tr key={r.label} className={r === cur ? "sel" : ""}>
                  <td><b>{r.label}</b><div className="muted tiny">{r.note}</div></td><td className="num">{num(r.trips)}</td><td className="num">{num(r.feet / 5280, 1)}</td>
                  <td><div className="row"><div className="grow"><Meter pct={(100 * r.hours) / max} /></div><span className="mono small">{num(r.hours, 1)}</span></div></td>
                  <td className="num">{money(r.cost)}{!same && r.cost === best && <div className="tiny" style={{ color: "var(--good)" }}>cheapest</div>}</td>
                  <td className="right nowrap">{r === cur ? <Chip label="In use" tone="acc" /> : <button className="btn sm" disabled={busy} onClick={() => set({ [k === "case" ? "pick_case" : "pick_each"]: r.method, route: r.route }, `${r.label}. Trips not handed out yet are planned this way.`)}>Use this</button>}</td>
                </tr>))}</tbody></table>
          </Panel>);
      })}
      <div className="note"><b>In use now.</b> <Term t="Batch picking">Batches</Term> of up to {data.now.case_orders} case orders and {data.now.each_orders} totes. The planner also weighs how close the due times are, so an urgent order never waits for a full cart.</div>
    </div>
  );
}

function Log() {
  const { data, error } = useLiveApi<any[]>("/api/plans", 8000);
  if (!data) return <Loading error={error} what="the plans" />;
  return (
    <div className="panel">{data.map((p) => (
      <details key={p.id} className="fmt planlog" style={{ padding: "11px 16px" }}>
        <summary><span className="mono small muted" style={{ width: 82 }}>{fmtT(p.ts)}</span><b className="grow">{p.trigger}</b>{!p.auto && <Chip label="by hand" />}<span className="small muted">{num(p.kpis.orders)} orders, {num(p.kpis.trips)} trips, {p.kpis.late ? <span style={{ color: "var(--bad2)" }}>{p.kpis.late} late</span> : "none late"}, {p.seconds} s</span></summary>
        <div className="stats" style={{ marginBottom: 12 }}>
          <div><b>{num(p.kpis.walk_ft)} ft</b><small>of walking in the trips, {num(p.kpis.alone_ft)} one by one</small></div><div><b>{num(p.kpis.work_h, 1)} h</b><small>of work left</small></div><div><b>{money(p.kpis.cost)}</b><small>labor in the plan</small></div><div><b>{fmtT(p.kpis.finish, "time")}</b><small>finished</small></div><div><b>{num(p.kpis.tries)}</b><small>plans tried</small></div>
        </div>
        {p.changes.length ? <ul className="changes">{p.changes.map((c: any, i: number) => <li key={i} className={c.kind}><span>{["order", "task", "worker"].includes(c.entity) ? <Open kind={c.entity} id={c.entity_id}>{c.text}</Open> : c.text}</span></li>)}</ul> : <div className="muted small">Nothing had to change.</div>}
      </details>))}</div>
  );
}

export default function Plan() {
  const [tab, setTab] = useTab("who");
  const { sim } = useLive();
  return (
    <div className="page">
      <Head title="Picking plan">When to pick, how to pick and who picks what. The plan is made again whenever something changes{sim?.dirty ? `. Waiting to go in: ${sim.dirty.toLowerCase()}` : ""}.</Head>
      <Tabs tabs={[["who", "Who picks what"], ["when", "When to pick"], ["how", "How to pick"], ["log", "What the planner changed"]]} value={tab} onChange={setTab} />
      {tab === "when" ? <When /> : tab === "how" ? <How /> : tab === "log" ? <Log /> : <Schedule />}
    </div>
  );
}
