"use client";
import Link from "next/link";
import { useState } from "react";
import FloorMap from "@/components/FloorMap";
import NewOrder from "@/components/NewOrder";
import { useDetail, type DetailKind } from "@/components/detailctx";
import { Chip, Kind, Loading, Meter, Open, Panel, Tile, useAct, useLiveApi, press } from "@/components/ui";
import { fmtT, minsBetween, money, num, span } from "@/lib/api";
import { useLive } from "@/lib/live";

const DETAIL = new Set(["order", "task", "sku", "worker", "inbound", "departure"]);

function Alerts({ rows }: { rows: any[] }) {
  const { open } = useDetail();
  const { run, busy } = useAct();
  if (!rows.length) return <div className="empty">No open alerts.</div>;
  return (
    <div className="scroll" style={{ maxHeight: 420 }}>
      {rows.map((a) => (
        <div key={a.id} className={"alert " + a.severity}>
          <div className="msg">{a.message}</div>
          <div className="row wrap">
            {a.options.map((o: any, i: number) => <button key={o.key} className={"btn sm" + (i === 0 ? " primary" : "")} disabled={busy} title={o.hint || o.why || ""} onClick={() => run(`/api/alerts/${a.id}`, { option: o.key }, `${o.label}: done. The plan has changed.`)}>{o.label}</button>)}
            {DETAIL.has(a.entity) && a.entity_id && <button className="btn sm" onClick={() => open(a.entity as DetailKind, a.entity_id)}>Look at it</button>}
            <button className="pill sm" disabled={busy} onClick={() => run(`/api/alerts/${a.id}`, { option: "dismiss" })}>Dismiss</button>
          </div>
        </div>
      ))}
    </div>
  );
}

function FirstVisit({ onAdd }: { onAdd: () => void }) {
  const { sim, control } = useLive();
  const [gone, setGone] = useState(() => { try { return localStorage.getItem("wms_welcome") === "off"; } catch { return false; } });
  if (gone || !sim || sim.live) return null;
  const close = () => { try { localStorage.setItem("wms_welcome", "off"); } catch {} setGone(true); };
  return (
    <div className="impact" style={{ marginBottom: 14 }}>
      <div className="row between"><div className="big">Three things to try first</div><button className="pill sm" onClick={close}>Got it</button></div>
      <div className="steps3">
        <div><b>1. Watch a morning go by</b><p className="small ink2">People on the map walk real routes to the tasks the planner gave them. Speed the clock up with the buttons above.</p>{!sim.running && <button className="btn sm" onClick={() => control({ running: true })}>Start the clock</button>}</div>
        <div><b>2. Add an order</b><p className="small ink2">Before you save it you see when it will be ready, whose trip it joins, and what that does to every other order.</p><button className="btn sm primary" onClick={onAdd}>Add an order</button></div>
        <div><b>3. Use your own numbers</b><p className="small ink2">Drop in an order export from your shop or ERP, as it is. What is missing gets sensible defaults.</p><Link className="btn sm" href="/data">Load your data</Link></div>
      </div>
    </div>
  );
}

export default function Tower() {
  const { sim, people, orders, late, events } = useLive();
  const { data, error } = useLiveApi<any>("/api/tower", 4000);
  const { open } = useDetail();
  const [adding, setAdding] = useState(false);
  if (!data) return <div className="page"><Loading error={error} what="the control tower" /></div>;
  const t = data.today, p = data.plan;
  const waiting = (orders.open || 0) + (orders.working || 0);
  const at = people.filter((x) => !["off", "out"].includes(x.state));
  const kinds: Record<string, any> = {};
  for (const r of data.tasks) (kinds[r.kind] ||= { active: 0, released: 0, planned: 0 })[r.status] = r.n;
  return (
    <div className="page">
      <div className="pagehead"><div className="grow"><h1>Control tower</h1><p>The floor right now, what leaves next, and what the planner changed last.</p></div><button className="btn primary" onClick={() => setAdding(true)}>New order</button></div>
      <FirstVisit onAdd={() => setAdding(true)} />
      <div className="grid g6" style={{ marginBottom: 14 }}>
        <Tile label="Orders to pick" value={num(waiting)} sub={`${num((orders.packed || 0) + (orders.loaded || 0))} ready to leave`} />
        <Tile label="Running late" value={<span style={{ color: late ? "var(--bad2)" : undefined }}>{num(late)}</span>} sub={late ? "missed or will miss their truck" : waiting ? "every open order makes its truck" : "no orders to pick"} />
        <Tile label="Shipped today" value={num(t.shipped)} sub={t.shipped ? `${num((100 * t.perfect) / t.shipped, 0)}% on time and complete` : "first truck still loading"} term="Perfect order" />
        <Tile label="Lines an hour" value={num(t.lines_hour, 0) || "0"} sub={`${num(t.lines)} lines picked today`} />
        <Tile label="Labor per order" value={t.cost_done != null ? money(t.cost_done, 2) : "none yet"} sub={`${num(t.hours, 0)} hours for the orders packed today`} />
        <Tile label="People at work" value={num(at.length)} sub={`${at.filter((x) => x.task).length} on a task, ${at.filter((x) => x.state === "free").length} free`} />
      </div>
      <div className="grid split" style={{ marginBottom: 14 }}>
        <Panel title="The floor" side={<span className="small muted">Click a person or a truck</span>} tight><FloorMap /></Panel>
        <div className="grid">
          <Panel title="Needs you" side={data.alerts.length ? <Chip label={String(data.alerts.length)} tone="warn" /> : undefined} tight id="alerts"><Alerts rows={data.alerts} /></Panel>
          <Panel title="Next trucks" side={<Link className="pill sm" href="/shipping">All</Link>} tight>
            <table><tbody>{data.departures.slice(0, 6).map((d: any) => (
              <tr key={d.id} className="click" {...press(() => open("departure", d.id))}>
                <td><b>{d.route}</b><div className="muted tiny">{fmtT(d.leaves)}{sim && `, in ${span(minsBetween(sim.now, d.leaves))}`}</div></td>
                <td style={{ width: "38%" }}><Meter pct={(100 * d.ready) / d.orders} tone={d.late ? "bad" : ""} /><div className="muted tiny" style={{ marginTop: 4 }}>{d.ready} of {d.orders} ready{d.late > 0 && <span style={{ color: "var(--bad2)" }}>, {d.late} late</span>}</div></td>
              </tr>))}
              {!data.departures.length && <tr><td className="empty">No truck is due out.</td></tr>}</tbody></table>
          </Panel>
        </div>
      </div>
      <div className="grid g3 stack">
        <Panel title="The plan" side={<Link className="pill sm" href="/plan">Open the plan</Link>}>
          {p ? <>
            <p className="small muted">Made {fmtT(p.ts, "time")} in {p.seconds} s because: {p.trigger.charAt(0).toLowerCase() + p.trigger.slice(1)}.</p>
            <div className="stats" style={{ marginBottom: 12 }}>
              <div><b>{num(p.kpis.orders)}</b><small>orders in {num(p.kpis.trips)} new trips</small></div>
              <div><b>{p.kpis.alone_ft ? num(100 - (100 * p.kpis.walk_ft) / p.kpis.alone_ft, 0) : 0}%</b><small>less walking than one by one</small></div>
              <div><b>{fmtT(p.kpis.finish, "time") || "none"}</b><small>all picked and packed</small></div>
            </div>
            <ul className="changes">{p.changes.slice(0, 5).map((c: any, i: number) => <li key={i} className={c.kind}><span>{["order", "task", "worker"].includes(c.entity) ? <Open kind={c.entity} id={c.entity_id}>{c.text}</Open> : c.text}</span></li>)}</ul>
            {!p.changes.length && <div className="muted small">Nothing had to change.</div>}
          </> : <div className="empty">No plan yet.</div>}
        </Panel>
        <Panel title="Work on the floor" side={<Link className="pill sm" href="/tasks">All tasks</Link>} tight>
          <table><thead><tr><th>Work</th><th className="num">Doing</th><th className="num">Released</th><th className="num">Planned</th></tr></thead>
            <tbody>{Object.entries(kinds).map(([k, v]) => <tr key={k}><td><Kind k={k} /></td><td className="num">{v.active || ""}</td><td className="num">{v.released || ""}</td><td className="num">{v.planned || ""}</td></tr>)}
              {!Object.keys(kinds).length && <tr><td colSpan={4} className="empty">All work is done.</td></tr>}</tbody></table>
        </Panel>
        <Panel title="Just happened" side={<Link className="pill sm" href="/activity">All</Link>} tight>
          <ul className="feed" style={{ maxHeight: 330, overflow: "auto" }}>{events.slice(0, 30).map((e, i) => <li key={i}><time>{fmtT(e.ts)}</time><span>{DETAIL.has(e.entity) && e.entity_id ? <Open kind={e.entity as DetailKind} id={e.entity_id}>{e.message}</Open> : e.message}</span></li>)}</ul>
        </Panel>
      </div>
      {adding && <NewOrder onClose={() => setAdding(false)} />}
    </div>
  );
}
