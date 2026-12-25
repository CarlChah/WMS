"use client";
import { useState } from "react";
import { Head, Loading, Tabs, Term, useAct, useLiveApi, useTab } from "@/components/ui";

const UNIT: Record<string, string> = { s: "seconds", "s/case": "seconds a case", "s/lb": "seconds a pound", fps: "feet a second" };

export default function Rules() {
  const [tab, setTab] = useTab("rules");
  const { data, error, reload } = useLiveApi<any>("/api/settings", 0);
  const { run, busy } = useAct();
  const [draft, setDraft] = useState<Record<string, any>>({});
  if (!data) return <div className="page"><Loading error={error} what="the rules" /></div>;
  const rules = tab === "rules";
  const rows: any[] = rules ? data.rules : data.standards;
  const groups = [...new Set(rows.map((r) => r.group))];
  const val = (r: any) => draft[r.key] ?? r.value;
  const dirty = rows.filter((r) => draft[r.key] !== undefined && String(draft[r.key]) !== String(r.value));
  const save = async () => {
    const body = Object.fromEntries(dirty.map((r) => [r.key, typeof r.standard === "number" ? Number(draft[r.key]) : draft[r.key]]));
    if (await run("/api/settings", rules ? body : { standards: body }, "Saved. The plan was made again with it.", { method: "PATCH" })) { setDraft({}); reload(); }
  };
  return (
    <div className="page">
      <Head title="Rules and standards">{rules ? "How the planner decides. Every change makes the plan again at once, and you can always go back to the standard value." : <>How long each piece of work should take at a normal pace. These <Term t="Engineered standard">standards</Term> feed the plan, the labor forecast and everybody&apos;s performance.</>}</Head>
      <Tabs tabs={[["rules", "Planning rules"], ["standards", "Labor standards"]]} value={rules ? "rules" : "standards"} onChange={(t) => { setTab(t); setDraft({}); }} />
      <div className="grid g2 stack" style={{ alignItems: "start" }}>
        {groups.map((g) => (
          <section key={g} className="panel"><div className="ph"><h3>{g}</h3></div><div className="pb" style={{ display: "grid", gap: 14 }}>
            {rows.filter((r) => r.group === g).map((r) => (
              <div key={r.key} className="grid" style={{ gridTemplateColumns: "minmax(0,1fr) minmax(130px,42%)", gap: 12, alignItems: "start" }}>
                <label htmlFor={r.key}><b style={{ fontWeight: 500 }}>{r.label}</b>{r.help && <span className="hint" style={{ fontSize: 12.5 }}>{r.help}</span>}</label>
                <div>
                  {r.kind === "bool" ? <input id={r.key} type="checkbox" checked={!!val(r)} onChange={(e) => setDraft({ ...draft, [r.key]: e.target.checked })} />
                    : r.kind === "choice" ? <select id={r.key} value={val(r)} onChange={(e) => setDraft({ ...draft, [r.key]: e.target.value })}>{r.choices.map((c: any) => <option key={c.value} value={c.value}>{c.label}</option>)}</select>
                      : <div className="row"><input id={r.key} type="number" step="any" min={r.min ?? 0} max={r.max ?? undefined} value={val(r)} onChange={(e) => setDraft({ ...draft, [r.key]: e.target.value })} />{r.unit && <span className="small muted nowrap">{UNIT[r.unit] || r.unit}</span>}</div>}
                  {String(val(r)) !== String(r.standard) && <button className="linklike tiny" style={{ marginTop: 4 }} onClick={() => setDraft({ ...draft, [r.key]: r.standard })}>Back to standard ({r.kind === "bool" ? (r.standard ? "on" : "off") : r.kind === "choice" ? r.choices.find((c: any) => c.value === r.standard)?.label : r.standard})</button>}
                </div>
              </div>))}
          </div></section>))}
      </div>
      {dirty.length > 0 && <div className="savebar"><span>{dirty.length} change{dirty.length > 1 ? "s" : ""} not saved</span><button className="pill cta" disabled={busy} onClick={save}>{busy ? "Planning again" : "Save and plan again"}</button><button className="pill" onClick={() => setDraft({})}>Discard</button></div>}
    </div>
  );
}
