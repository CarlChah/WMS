"use client";
import { useState } from "react";
import { Head, Kind, Loading, Meter, Open, Panel, Term, useLiveApi } from "@/components/ui";
import { KIND_LABEL, SKILL_LABEL, num } from "@/lib/api";

export default function Performance() {
  const [days, setDays] = useState(1);
  const { data, error } = useLiveApi<any>(`/api/labor/performance?days=${days}`, 15000);
  const tone = (p: number | null) => (p == null ? "" : p < 85 ? "warn" : "");
  return (
    <div className="page">
      <Head title="Performance"><Term t="Performance">Performance</Term> is the time the work should take divided by the time it took. The walk, the weight and the height of every pick are in the standard, so a hard trip does not count against anybody.</Head>
      <div className="tabs">{[[1, "Today"], [7, "Seven days"], [28, "Four weeks"]].map(([n, l]) => <button key={n} className={"pill" + (days === n ? " on" : "")} onClick={() => setDays(n as number)}>{l}</button>)}</div>
      {!data ? <Loading error={error} what="performance" /> : <div className="grid split">
        <Panel title="People" tight>
          <table><thead><tr><th>Person</th><th style={{ width: "22%" }}>Performance</th><th className="num">On tasks</th><th className="num"><Term t="Utilization">Busy</Term></th><th className="num">Lines an hour</th><th className="num">Miles</th><th>By work</th></tr></thead>
            <tbody>{data.people.map((p: any) => <tr key={p.id}><td className="nowrap"><Open kind="worker" id={p.id}>{p.name}</Open><div className="muted tiny">{p.skills.map((s: string) => SKILL_LABEL[s]).join(", ")}</div></td>
              <td>{p.perf == null ? <span className="muted">none yet</span> : <div className="row"><div className="grow"><Meter pct={(100 * p.perf) / 140} tone={tone(p.perf)} /></div><b className="mono small">{p.perf}%</b></div>}</td>
              <td className="num">{num(p.hours, 1)} h</td><td className="num">{p.util == null ? "" : `${p.util}%`}</td><td className="num">{num(p.lines_h)}</td><td className="num">{num(p.miles, 1)}</td>
              <td className="tiny muted">{p.kinds.map((k: any) => `${KIND_LABEL[k.kind]} ${k.perf ?? ""}%`).join(" · ")}</td></tr>)}</tbody></table>
        </Panel>
        <Panel title="The team, by kind of work" tight>
          <table><thead><tr><th>Work</th><th className="num">Perf.</th><th className="num">Hours</th><th className="num">Units/h</th></tr></thead><tbody>{data.team.map((t: any) => <tr key={t.kind}><td><Kind k={t.kind} /></td><td className="num">{t.perf == null ? "" : `${t.perf}%`}</td><td className="num">{num(t.hours, 1)}</td><td className="num">{num(t.units_h)}</td></tr>)}
            {!data.team.length && <tr><td colSpan={4} className="empty">Nothing is finished yet.</td></tr>}</tbody></table>
          <div className="pb small muted">If a whole kind of work sits far from 100%, the standard is off, not the people. Change it under Rules and standards.</div>
        </Panel>
      </div>}
    </div>
  );
}
