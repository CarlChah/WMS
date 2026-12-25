"use client";
import { useCallback, useMemo, useState } from "react";
import { KIND_LABEL, PRIORITY, SKILL_LABEL, fmtT, hrs, minsBetween, money, num, span } from "@/lib/api";
import { useLive } from "@/lib/live";
import { ClientSelect, useClients } from "./billing";
import { AddressFields } from "./records";
import { DetailCtx, useDetail, type DetailKind } from "./detailctx";
import { Columns } from "./charts";
import { Chip, Drawer, Kind, Loading, Open, press, Risk, Term, useAct, useLiveApi } from "./ui";

/** Keeps the open side panels in a stack, so a product opened from an order leads back to the order. */
export function DetailProvider({ children }: { children: React.ReactNode }) {
  const [stack, setStack] = useState<{ kind: DetailKind; id: number }[]>([]);
  const open = useCallback((kind: DetailKind, id: number) => setStack((s) => [...s.filter((x) => x.kind !== kind || x.id !== id), { kind, id }]), []);
  const close = useCallback(() => setStack([]), []);
  const value = useMemo(() => ({ open, close }), [open, close]);
  const top = stack[stack.length - 1];
  const back = stack.length > 1 ? () => setStack((s) => s.slice(0, -1)) : undefined;
  const View = top && { order: OrderView, task: TaskView, sku: SkuView, worker: WorkerView, inbound: InboundView, departure: DepartureView }[top.kind];
  return <DetailCtx.Provider value={value}>{children}{View && <View key={top.kind + top.id} id={top.id} onClose={close} back={back} />}</DetailCtx.Provider>;
}

type P = { id: number; onClose: () => void; back?: () => void };
function Frame({ title, back, onClose, children, wide }: { title: React.ReactNode; back?: () => void; onClose: () => void; children: React.ReactNode; wide?: boolean }) {
  return <Drawer title={<span className="row wrap">{back && <button className="pill sm" onClick={back}>Back</button>}{title}</span>} onClose={onClose} wide={wide}>{children}</Drawer>;
}
const H = ({ children }: { children: React.ReactNode }) => <div className="eyebrow section">{children}</div>;

export function TaskLines({ tasks, who = true }: { tasks: any[]; who?: boolean }) {
  const { open } = useDetail();
  if (!tasks.length) return <div className="muted small">No work planned.</div>;
  return (
    <div className="scroll"><table><tbody>{tasks.map((t) => (
      <tr key={t.id} className="click" {...press(() => open("task", t.id))}>
        <td className="nowrap"><Kind k={t.kind} /><div className="muted tiny mono">{t.number}</div></td>
        <td>{t.what}{who && t.worker && <div className="muted tiny">{t.worker}</div>}</td>
        <td className="nowrap mono small">{fmtT(t.start || t.plan_start, "time")}{(t.end || t.plan_end) && ` to ${fmtT(t.end || t.plan_end, "time")}`}</td>
        <td><Chip s={t.status} /></td>
      </tr>))}</tbody></table></div>
  );
}

function OrderView({ id, onClose, back }: P) {
  const { data: o, error } = useLiveApi<any>(`/api/orders/${id}`);
  const { run, busy } = useAct();
  const [to, setTo] = useState<any>(null);
  if (!o) return <Frame title="Order" onClose={onClose} back={back}><Loading error={error} /></Frame>;
  const act = (a: string, body?: any, say?: string) => run(`/api/orders/${id}/${a}`, body, (r) => say || (r?.changes?.[0]?.text ?? "Done. The plan has changed."));
  const open_ = ["open", "working"].includes(o.status);
  const steps: [string, string | null][] = [["Came in", o.created], ["Released to the floor", o.released_at], ["Picked", o.picked_at], ["Packed", o.packed_at], ["Left", o.shipped_at]];
  const now = steps.findIndex(([, t]) => !t);
  return (
    <Frame title={<>{o.number} <Chip s={o.status} /> {!["shipped", "cancelled"].includes(o.status) && <Risk risk={o.risk} />}</>} onClose={onClose} back={back} wide>
      <dl className="kv">
        <dt>Customer</dt><dd>{o.customer}{o.ship_to && o.ship_to !== o.customer && <span className="muted"> · {o.ship_to}</span>}{o.address.length > 0 && <div className="muted small">{o.address.join(", ")}</div>}</dd>
        <dt>Truck</dt><dd>{o.route ? `${o.route}, ${o.carrier}` : "None yet"}, leaves {fmtT(o.due)}{o.promised && o.promised !== o.due && <span className="muted"> · promised {fmtT(o.promised)}</span>}</dd>
        {o.eta && !["shipped", "cancelled"].includes(o.status) && <><dt>{["packed", "loaded"].includes(o.status) ? "Ready since" : "Expected ready"}</dt><dd>{fmtT(o.eta)}{open_ && <span className="muted"> · {minsBetween(o.eta, o.due) >= 0 ? `${span(minsBetween(o.eta, o.due))} to spare` : `${span(minsBetween(o.eta, o.due))} too late`}</span>}</dd></>}
        <dt>Priority</dt><dd>{PRIORITY[o.priority]}</dd>
        {(o.pallets > 0 || o.boxes.length > 0) && <><dt>Goes out as</dt><dd>{[o.pallets ? `${o.pallets} pallet${o.pallets > 1 ? "s" : ""}` : "", ...Object.entries((o.boxes as any[]).reduce((a, b) => ({ ...a, [b.box]: (a[b.box] || 0) + 1 }), {} as Record<string, number>)).map(([b, n]) => `${n} × ${b}`)].filter(Boolean).join(", ")}</dd></>}
        {o.ref && <><dt>Their reference</dt><dd>{o.ref}</dd></>}
        {o.note && <><dt>Note</dt><dd>{o.note}</dd></>}
      </dl>
      {!["shipped", "cancelled", "loaded"].includes(o.status) && <div className="row wrap mt">
        {open_ && <button className="btn sm primary" disabled={busy} onClick={() => act("rush")}>Rush it</button>}
        {open_ && <button className="btn sm" disabled={busy} onClick={() => act("hold")}>Hold</button>}
        {o.status === "hold" && <button className="btn sm primary" disabled={busy} onClick={() => act("resume")}>Take off hold</button>}
        {o.short_units > 0 && <button className="btn sm" disabled={busy} onClick={() => act("ship_short")}>Send without the missing {num(o.short_units)}</button>}
        {o.trucks.length > 1 && <select className="pillsel" aria-label="Move to another truck" value="" disabled={busy} onChange={(e) => e.target.value && act("truck", { departure_id: Number(e.target.value) })}>
          <option value="">Move to another truck</option>{o.trucks.filter((t: any) => t.leaves !== o.due).map((t: any) => <option key={t.id} value={t.id}>{fmtT(t.leaves)}</option>)}</select>}
        {open_ && <select className="pillsel" aria-label="Priority" value={o.priority} disabled={busy} onChange={(e) => act("priority", { priority: Number(e.target.value) })}>{[1, 2, 3].map((p) => <option key={p} value={p}>{PRIORITY[p]}</option>)}</select>}
        <button className="btn sm" disabled={busy} onClick={() => setTo(to ? null : { street: "", city: "", state: "", zip: "", ...o.place, ship_to: o.ship_to })}>Change the address</button>
        {["open", "working", "hold"].includes(o.status) && <button className="btn sm" disabled={busy} onClick={() => window.confirm(`Cancel ${o.number}? This cannot be undone.`) && act("cancel")}>Cancel the order</button>}
      </div>}
      {to && <form className="note" style={{ marginTop: 12 }} onSubmit={async (e) => { e.preventDefault(); if (await run(`/api/orders/${id}/address`, to, "The address is changed. Print the label again if it was printed before.")) setTo(null); }}>
        <AddressFields value={to} onChange={setTo} name /><div className="row mt"><button className="btn sm primary" disabled={busy}>Save</button><button type="button" className="btn sm" onClick={() => setTo(null)}>Cancel</button></div></form>}
      {o.status !== "cancelled" && <div className="row wrap mt"><span className="small muted">Print</span><a className="btn sm" href={`/print?what=slips&ids=${id}`} target="_blank" rel="noreferrer">Packing slip</a>{["packed", "loaded", "shipped"].includes(o.status) && <a className="btn sm" href={`/print?what=labels&ids=${id}`} target="_blank" rel="noreferrer">Shipping labels</a>}</div>}
      <H>Products</H>
      {o.kits.map((k: any) => <div key={k.code} className="note" style={{ marginBottom: 8 }}><b>{num(k.qty)} × {k.name}</b>, put together at packing. Each has {k.parts.map((p: any) => `${p.qty} ${p.name}`).join(", ")}.</div>)}
      <div className="scroll"><table><thead><tr><th>Product</th><th>From</th><th className="num">Ordered</th><th className="num">Picked</th><th /></tr></thead>
        <tbody>{o.items.map((l: any) => (
          <tr key={l.id}><td><Open kind="sku" id={l.sku_id}>{l.name}</Open><div className="muted tiny"><span className="mono">{l.sku}</span>{l.client && ` · ${l.client}`}</div></td><td className="mono small">{l.loc}{l.pallet_qty > 0 && <div className="muted tiny">{num(l.pallet_qty)} as full pallets</div>}</td><td className="num">{num(l.qty)}</td><td className="num">{num(l.picked)}</td><td>{l.short > 0 && <Chip label={`${num(l.short)} short`} tone="bad" />}</td></tr>))}</tbody></table></div>
      <H>Work for this order</H>
      <TaskLines tasks={o.tasks} />
      <H>History</H>
      <ul className="timeline">
        {steps.map(([label, t], i) => (t || i === now) && o.status !== "cancelled" && <li key={label} className={t ? "done" : "now"}>{label}{t ? <span className="muted mono small"> {fmtT(t)}</span> : <span className="muted"> next</span>}</li>)}
        {o.events.map((e: any, i: number) => <li key={i}><span className="muted mono small">{fmtT(e.ts)}</span> {e.message}{e.actor && e.actor !== "system" && <span className="muted"> · {e.actor}</span>}</li>)}
      </ul>
    </Frame>
  );
}

function TaskView({ id, onClose, back }: P) {
  const { sim } = useLive();
  const { data: t, error } = useLiveApi<any>(`/api/tasks/${id}`);
  const { run, busy } = useAct();
  const [to, setTo] = useState("");
  if (!t) return <Frame title="Task" onClose={onClose} back={back}><Loading error={error} /></Frame>;
  const d = t.data || {};
  const live = ["planned", "released"].includes(t.status);
  const act = (a: string, body: any, say: string) => run(`/api/tasks/${id}/${a}`, body, say);
  return (
    <Frame title={<>{t.number} <Chip s={t.status} /></>} onClose={onClose} back={back} wide>
      <div style={{ font: "600 22px/1.2 var(--display)" }}><Kind k={t.kind} /></div>
      <p className="ink2">{t.what}</p>
      {t.why && <div className="note">Why: {t.why}</div>}
      <dl className="kv mt">
        <dt>Person</dt><dd>{t.worker ? <Open kind="worker" id={t.worker_id}>{t.worker}</Open> : "Nobody yet"}{t.fixed && <span className="muted"> · chosen by hand</span>}</dd>
        <dt>{t.start ? "Started" : "Planned"}</dt><dd>{fmtT(t.start || t.plan_start) || "No time yet"}{(t.end || t.plan_end) && ` to ${fmtT(t.end || t.plan_end, "time")}`}</dd>
        {t.due && <><dt>Needed by</dt><dd>{fmtT(t.due)}</dd></>}
        <dt><Term t="Engineered standard">Standard time</Term></dt><dd>{hrs(t.std_s / 60)}{t.actual_s > 0 && ` · took ${hrs(t.actual_s / 60)}`}</dd>
        {t.feet > 0 && <><dt>Walking</dt><dd>{num(t.feet)} ft{d.alone_ft > t.feet && ` instead of ${num(d.alone_ft)} ft one order at a time`}{t.empty_ft > 0 && `, plus ${num(t.empty_ft)} ft to get there`}</dd></>}
        {d.from && <><dt>From, to</dt><dd className="mono">{d.from}{d.to && ` to ${d.to}`}</dd></>}
      </dl>
      {live && <div className="row wrap mt">
        <select className="pillsel" aria-label="Give this to somebody" value={t.fixed ? t.worker_id : ""} disabled={busy} onChange={(e) => act("assign", { worker_id: Number(e.target.value) || null }, e.target.value ? "Assigned. The plan has moved around it." : "The planner chooses again.")}>
          <option value="">Let the planner choose who</option>{t.able.map((x: any) => <option key={x.id} value={x.id}>{x.name}</option>)}</select>
        <button className="btn sm" disabled={busy} onClick={() => act("boost", { boost: t.boost > 0 ? 0 : 1 }, t.boost > 0 ? "Back to its normal place." : "Moved up. It is done next.")}>{t.boost > 0 ? "Back to normal order" : "Do this next"}</button>
        {["count", "move", "replen"].includes(t.kind) && <button className="btn sm" disabled={busy} onClick={() => act("cancel", {}, "Cancelled.").then((r) => r && onClose())}>Cancel it</button>}
      </div>}
      {sim?.live && (live || t.status === "active") && <div className="row wrap mt">
        {t.kind !== "count" && <button className="btn sm primary" disabled={busy || t.waits.some((w: any) => w.status !== "done")} onClick={() => window.confirm(`Confirm that ${t.worker || "somebody"} did all of this?`) && act("done", {}, "Confirmed.").then((r) => r && onClose())}>It is done</button>}
        {t.status === "active" && <button className="btn sm" disabled={busy} onClick={() => act("back", {}, "Back on the list.")}>Put it back on the list</button>}
        <span className="small muted">For people without a phone. All quantities count as picked in full.</span>
      </div>}
      {["released", "active"].includes(t.status) && <div className="row mt"><a className="btn sm" href={`/print?what=work&ids=${id}`} target="_blank" rel="noreferrer">Print this sheet</a></div>}
      {live && t.kind === "putaway" && <>
        <H>Where it goes</H>
        {(d.options || []).length > 0 && <table><thead><tr><th>Best locations</th><th>Why</th></tr></thead><tbody>{d.options.map((o: any, i: number) => <tr key={i}><td className="mono">{o.loc || o.code || o}{(o.loc || o.code) === d.to && <> <Chip label="chosen" tone="acc" /></>}</td><td className="small">{[o.why].flat().filter(Boolean).join(", ")}</td></tr>)}</tbody></table>}
        <div className="row mt"><input type="text" placeholder="Another location, such as A03-12-4" value={to} onChange={(e) => setTo(e.target.value)} /><button className="btn" disabled={busy || !to} onClick={() => act("location", { loc: to }, `Goes to ${to.toUpperCase()} instead.`)}>Send it there</button></div>
      </>}
      {t.waits.length > 0 && <><H>Waits for</H>{t.waits.map((w: any) => <div key={w.id}><Open kind="task" id={w.id}>{KIND_LABEL[w.kind]} {w.number}</Open> <Chip s={w.status} /></div>)}</>}
      {d.stops?.length > 0 && <><H>Stops, in walking order</H>
        <div className="scroll" style={{ maxHeight: 420 }}><table><thead><tr><th className="num">#</th><th>Location</th><th>Product</th><th className="num">Pick</th><th>Order</th></tr></thead>
          <tbody>{d.stops.map((s: any, i: number) => <tr key={i}><td className="num muted">{i + 1}</td><td className="mono">{s.loc}</td><td><Open kind="sku" id={s.sku_id}>{s.name}</Open></td><td className="num">{num(s.qty)}</td><td><Open kind="order" id={s.order_id}>{s.order}</Open></td></tr>)}</tbody></table></div></>}
      {!d.stops && t.order_list.length > 0 && <><H>Orders</H><div className="scroll"><table><tbody>{t.order_list.map((o: any) => <tr key={o.id}><td><Open kind="order" id={o.id}>{o.number}</Open></td><td>{o.customer}</td><td className="mono small">{fmtT(o.due)}</td><td><Chip s={o.status} /></td></tr>)}</tbody></table></div></>}
    </Frame>
  );
}

const TXN: Record<string, string> = { pick: "Picked", receive: "Received", putaway: "Put away", replen: "Refilled", adjust: "Corrected", count: "Counted", move: "Moved", hold: "Status", scrap: "Thrown away", ship: "Shipped" };
function SkuView({ id, onClose, back }: P) {
  const { data: k, error } = useLiveApi<any>(`/api/skus/${id}`);
  const { run, busy } = useAct();
  const [edit, setEdit] = useState<any>(null);
  const clients = useClients();
  if (!k) return <Frame title="Product" onClose={onClose} back={back}><Loading error={error} /></Frame>;
  const hist = k.history.map((v: number, i: number) => ({ label: i === k.history.length - 1 ? "last day" : `${k.history.length - i} days ago`, value: v }));
  const adjust = (s: any) => {
    const q = window.prompt(`How many are really at ${s.loc}? The record says ${s.qty}.`, String(s.qty));
    if (q == null || q.trim() === "" || isNaN(Number(q))) return;
    const why = window.prompt("Why does it change? This is kept in the history.", "Counted by hand");
    if (why) run(`/api/stock/${s.id}/adjust`, { qty: Math.round(Number(q)), reason: why }, "Corrected.");
  };
  const unit = k.kind === "case" ? "cases" : "pieces";
  return (
    <Frame title={k.code} onClose={onClose} back={back} wide>
      <div style={{ font: "600 22px/1.2 var(--display)", marginBottom: 6 }}>{k.name}</div>
      <div className="row wrap" style={{ marginBottom: 14 }}><Chip label={`${k.abc} product`} tone="acc" />{k.family && <span className="chip">{k.family}</span>}{k.zone === "chilled" && <Chip label="Chilled" tone="acc" />}{k.hazmat && <Chip label="Hazardous" tone="warn" />}{k.flags.map((f: string) => <Chip key={f} label={FLAG[f] || f} tone={f === "slow" ? "" : f === "out" ? "bad" : "warn"} />)}</div>
      <div className="stats">
        <div><b>{num(k.on_hand)}</b><small>{unit} on hand{k.held > 0 && `, ${num(k.held)} on hold`}</small></div>
        <div><b>{num(k.waiting)}</b><small>wanted by open orders</small></div>
        <div><b>{num(k.coming)}</b><small>on its way{k.coming_at && `, ${fmtT(k.coming_at)}`}</small></div>
        <div><b>{k.days_left == null ? "none" : num(k.days_left, 1)}</b><small>days of sales left</small></div>
        <div><b>{num(k.units_day, 0)}</b><small>sold a day</small></div>
      </div>
      <H>Sold a day, last four weeks</H>
      <Columns data={hist} height={130} name={unit} />
      <H>Where it is</H>
      <div className="scroll"><table><thead><tr><th>Location</th><th className="num">Quantity</th><th><Term t="FEFO">Expires</Term></th><th>Status</th><th /></tr></thead><tbody>
        {k.stock.map((s: any) => <tr key={s.id}><td className="mono">{s.loc}{s.loc_kind !== "reserve" && <div className="muted tiny">pick location</div>}</td><td className="num">{num(s.qty)}</td><td className="mono small">{s.expiry || ""}</td><td><Chip s={s.status} />{s.note && <div className="muted tiny">{s.note}</div>}</td>
          <td className="right nowrap"><button className="btn sm" disabled={busy} onClick={() => adjust(s)}>Correct</button> {s.status === "hold"
            ? <button className="btn sm" disabled={busy} onClick={() => run(`/api/stock/${s.id}/release`, {}, "Free to sell again.")}>Release</button>
            : <button className="btn sm" disabled={busy} onClick={() => { const r = window.prompt("Why is this stock put on hold?", "Quality check"); if (r) run(`/api/stock/${s.id}/hold`, { reason: r }, "On hold. Nobody picks it."); }}>Hold</button>}</td></tr>)}
        {!k.stock.length && <tr><td colSpan={5} className="empty">None in the building.</td></tr>}
      </tbody></table></div>
      <H>Refilling and ordering</H>
      <dl className="kv">
        <dt><Term t="Pick location">Pick location</Term></dt><dd className="mono">{k.loc || "None. It is picked from full pallets only."} {k.loc && <span className="muted">{num(k.face)} there now</span>}</dd>
        <dt>Refilled</dt><dd>below {num(k.face_min)}, up to {num(k.face_max)}</dd>
        <dt><Term t="Reorder point">Order again at</Term></dt><dd>{num(k.reorder_at)}, of which {num(k.safety)} <Term t="Safety stock">safety stock</Term></dd>
        {clients.length > 0 && <><dt>Whose goods</dt><dd>{k.client || "Our own"}</dd></>}
        <dt>Supplier</dt><dd>{k.supplier || "Not set"}, {num(k.lead_days, 0)} days</dd>
        <dt>Size</dt><dd>{k.size.join(" × ")} in, {k.lb} lb, {num(k.per_pallet)} on a pallet</dd>
        <dt>Value</dt><dd>{money(k.value)} on hand, {money(k.unit_value, 2)} each</dd>
      </dl>
      {edit ? <form style={{ display: "grid", gap: 12, marginTop: 14 }} onSubmit={async (e) => { e.preventDefault(); if (await run(`/api/skus/${id}`, edit, "Saved.", { method: "PATCH" })) setEdit(null); }}>
        <label className="field"><span>Name</span><input type="text" required maxLength={120} value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></label>
        {clients.length > 0 && <label className="field"><span>Whose goods</span><ClientSelect value={edit.client} onChange={(client) => setEdit({ ...edit, client })} clients={clients} /></label>}
        <div className="grid g3">{EDIT.filter(([f]) => f !== "per_case" || k.kind === "each").map(([f, l, t]) => <label key={f} className="field"><span>{l}</span><input type={t || "number"} step="any" value={edit[f]} onChange={(e) => setEdit({ ...edit, [f]: e.target.value })} /></label>)}</div>
        <div className="row"><button className="btn primary" disabled={busy}>Save</button><button type="button" className="btn" onClick={() => setEdit(null)}>Cancel</button></div></form>
        : <div className="mt"><button className="btn sm" onClick={() => setEdit({ ...Object.fromEntries(EDIT.map(([f]) => [f, k[f]])), name: k.name, client: clients.find((c) => c.id === k.client_id)?.code || "", l_in: k.size[0], w_in: k.size[1], h_in: k.size[2], value: k.unit_value })}>Change these</button></div>}
      <H>Movements</H>
      <div className="scroll" style={{ maxHeight: 320 }}><table><tbody>{k.txns.map((t: any, i: number) => <tr key={i}><td className="mono small muted">{fmtT(t.ts)}</td><td>{TXN[t.kind] || t.kind}</td><td className="num">{t.qty > 0 ? "+" : ""}{num(t.qty)}</td><td className="mono small">{t.frm}{t.to && t.to !== t.frm && ` to ${t.to}`}</td><td className="small muted">{t.ref} {t.actor}</td></tr>)}</tbody></table></div>
    </Frame>
  );
}
const EDIT: [string, string, string?][] = [["family", "Family", "text"], ["supplier", "Supplier", "text"], ["lead_days", "Lead time, days"], ["face_min", "Refill below"], ["face_max", "Refill up to"], ["value", "Cost, $"], ["l_in", "Length, in"], ["w_in", "Width, in"], ["h_in", "Height, in"],
  ["lb", "Weight, lb"], ["per_pallet", "On a pallet"], ["per_case", "In a case"], ["shelf_days", "Shelf life, days"]];

export const FLAG: Record<string, string> = { reorder: "Order more", out: "Out of stock", expiring: "Expires soon", slow: "Slow", held: "On hold", short: "Short" };

function WorkerView({ id, onClose, back }: P) {
  const { people, meta } = useLive();
  const lab = useLiveApi<any>("/api/labor?day=0", 15000);
  const tasks = useLiveApi<any>(`/api/tasks?worker_id=${id}`);
  const done = useLiveApi<any>(`/api/tasks?worker_id=${id}&status=done&limit=30`, 15000);
  const { run, busy } = useAct();
  const live = people.find((p) => p.id === id);
  const x = lab.data?.people.find((p: any) => p.id === id);
  const name = x?.name || live?.name || meta?.workers.find((w: any) => w.id === id)?.name || "Person";
  if (!x) return <Frame title={name} onClose={onClose} back={back}><Loading error={lab.error} /></Frame>;
  const act = (a: string, body?: any) => run(`/api/workers/${id}/${a}`, body, (r) => r.changes?.[0]?.text || "Done. The plan has changed.");
  const floorLink = async () => {
    const r = await run("/api/team/preview", { role: "associate", worker_id: id });
    if (r) window.open(r.path, "_blank");
  };
  return (
    <Frame title={<>{name} {live && <Chip s={live.state === "working" ? "active" : live.state} label={live.state === "working" ? "Working" : undefined} />}</>} onClose={onClose} back={back} wide>
      <dl className="kv">
        <dt>Can do</dt><dd>{x.skills.map((s: string) => SKILL_LABEL[s]).join(", ")}</dd>
        <dt>Shift</dt><dd>{fmtT(x.start, "time")} to {fmtT(x.end, "time")}{x.extra_min > 0 && `, stays ${span(x.extra_min)} longer`}</dd>
        <dt>Pace</dt><dd>{num(100 * x.pace)}% of <Term t="Engineered standard">standard</Term>. The planner learns this from finished work and plans with it.</dd>
        <dt>Wage</dt><dd>{money(x.wage, 2)} an hour</dd>
        <dt>Confirms work</dt><dd>{x.manual ? "On a phone or scanner" : "By itself, on the clock of this simulation"}</dd>
      </dl>
      <div className="row wrap mt">
        {x.out ? <button className="btn sm primary" disabled={busy} onClick={() => act("back")}>Back at work</button> : <button className="btn sm" disabled={busy} onClick={() => act("out")}>Out for today</button>}
        {!x.out && <button className="btn sm" disabled={busy} onClick={() => act("overtime", { minutes: x.extra_min ? 0 : 60 })}>{x.extra_min ? "No overtime" : "One hour longer today"}</button>}
        <button className="btn sm" disabled={busy} onClick={floorLink}>Open the floor screen</button>
      </div>
      <H>Now and next</H>
      <TaskLines tasks={tasks.data?.tasks || []} who={false} />
      <H>Finished</H>
      <TaskLines tasks={done.data?.tasks || []} who={false} />
    </Frame>
  );
}

function InboundView({ id, onClose, back }: P) {
  const { sim } = useLive();
  const { data: i, error } = useLiveApi<any>(`/api/inbound/${id}`);
  const { run, busy } = useAct();
  if (!i) return <Frame title="Delivery" onClose={onClose} back={back}><Loading error={error} /></Frame>;
  return (
    <Frame title={<>{i.number} <Chip s={i.status} /></>} onClose={onClose} back={back} wide>
      <dl className="kv">
        <dt>From</dt><dd>{i.supplier}{i.kind === "return" && <> <Chip label="Return" tone="warn" /></>}</dd>
        <dt>Appointment</dt><dd>{fmtT(i.appt)}{i.late_min > 5 && <span style={{ color: "var(--warn2)" }}> · {span(i.late_min)} late</span>}</dd>
        {i.arrived && <><dt>Arrived</dt><dd>{fmtT(i.arrived)}{i.wait_min > 0 && `, waited ${span(i.wait_min)}`}</dd></>}
        {i.done && <><dt>Emptied</dt><dd>{fmtT(i.done)}</dd></>}
        <dt>Pallets</dt><dd>{num(i.pallets)}{i.left > 0 && i.left < i.pallets && `, ${num(i.left)} still on the truck`}{i.chilled && <> <Chip label="Chilled" tone="acc" /></>}</dd>
      </dl>
      {i.status === "due" && <div className="row wrap mt">
        <button className="btn sm" disabled={busy} onClick={() => run(`/api/inbound/${id}/arrive`, {}, "At the gate.")}>It is here</button>
        <label className="row small muted">New time <input type="datetime-local" style={{ width: 200, height: 30 }} min={sim?.now.slice(0, 16)} onChange={(e) => { const v = e.target.value; if (v && v > (sim?.now || "")) run(`/api/inbound/${id}/move`, { appt: v }, "Moved. The plan has changed."); }} /></label>
        <button className="btn sm" disabled={busy} onClick={() => window.confirm(`Cancel ${i.number}?`) && run(`/api/inbound/${id}/cancel`, {}, "Cancelled.").then((r) => r && onClose())}>Cancel it</button>
      </div>}
      {!!i.helps?.length && <div className="note good mt">Orders are waiting for {i.helps.slice(0, 4).map((h: any) => `${h.name} (${num(h.short)} short)`).join(", ")}. Those pallets go straight to the orders.</div>}
      <H>On the truck</H>
      <div className="scroll"><table><thead><tr><th>Product</th><th className="num">Pallets</th><th className="num">Quantity</th><th>Expires</th></tr></thead><tbody>{i.items.map((l: any, n: number) => <tr key={n}><td><Open kind="sku" id={l.sku_id}>{l.name}</Open></td><td className="num">{num(l.pallets)}</td><td className="num">{num(l.qty)}</td><td className="mono small">{l.expiry || ""}</td></tr>)}</tbody></table></div>
      {i.events.length > 0 && <><H>History</H><ul className="timeline">{i.events.map((e: any, n: number) => <li key={n}><span className="muted mono small">{fmtT(e.ts)}</span> {e.message}</li>)}</ul></>}
    </Frame>
  );
}

function DepartureView({ id, onClose, back }: P) {
  const { data: d, error } = useLiveApi<any>(`/api/departures/${id}`);
  const { open } = useDetail();
  const { run, busy } = useAct();
  if (!d) return <Frame title="Truck" onClose={onClose} back={back}><Loading error={error} /></Frame>;
  const ready = d.orders.filter((o: any) => ["packed", "loaded", "shipped"].includes(o.status)).length;
  const by = d.orders.reduce((a: any, o: any) => ({ ...a, [o.status]: (a[o.status] || 0) + 1 }), {});
  return (
    <Frame title={<>{d.route}, {fmtT(d.leaves)} <Chip s={d.status} /></>} onClose={onClose} back={back} wide>
      <p className="ink2">{d.carrier}. {num(ready)} of {num(d.orders.length)} orders are ready{by.loaded ? `, ${by.loaded} on the truck` : ""}.{d.held_min > 0 && ` Held ${span(d.held_min)}.`}</p>
      {d.status === "open" && <div className="row wrap">
        {[15, 30].map((m) => <button key={m} className="btn sm" disabled={busy} onClick={() => run(`/api/departures/${id}/hold`, { minutes: m }, `Leaves ${m} minutes later. The plan has changed.`)}>Hold {m} min</button>)}
        <button className="btn sm" disabled={busy} onClick={() => window.confirm(ready < d.orders.length ? `${d.orders.length - ready} orders are not ready and stay behind. Send the truck now?` : "Send the truck now?") && run(`/api/departures/${id}/leave`, {}, "The truck has left.")}>Send it now</button>
      </div>}
      {d.orders.length > 0 && <div className="row wrap mt"><span className="small muted">Print</span><a className="btn sm" href={`/print?what=slips&departure_id=${id}`} target="_blank" rel="noreferrer">Packing slips</a><a className="btn sm" href={`/print?what=labels&departure_id=${id}`} target="_blank" rel="noreferrer">Shipping labels</a></div>}
      <H>Orders</H>
      <div className="scroll"><table><thead><tr><th>Order</th><th>Customer</th><th className="num">Lines</th><th>Ready</th><th /></tr></thead><tbody>{d.orders.map((o: any) => <tr key={o.id} className="click" {...press(() => open("order", o.id))}><td className="mono">{o.number}</td><td>{o.customer}</td><td className="num">{num(o.lines)}</td><td className="mono small">{fmtT(o.eta, "time")}</td><td className="nowrap"><Chip s={o.status} /> {d.status === "open" && o.risk !== "ok" && <Risk risk={o.risk} />}</td></tr>)}</tbody></table></div>
    </Frame>
  );
}
