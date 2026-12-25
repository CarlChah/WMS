"use client";
import { useState } from "react";
import { useDetail } from "@/components/detailctx";
import { Lines, blank, type Line } from "@/components/pickers";
import { Chip, Drawer, Head, Loading, Panel, Term, Tile, useAct, useLiveApi, press } from "@/components/ui";
import { fmtT, num, span } from "@/lib/api";
import { useLive } from "@/lib/live";

function NewDelivery({ onClose }: { onClose: () => void }) {
  const { sim } = useLive();
  const { run, busy } = useAct();
  const [f, setF] = useState({ supplier: "", number: "", appt: "", kind: "po" });
  const [lines, setLines] = useState<Line[]>([blank()]);
  const ls = lines.filter((l) => l.sku && Number(l.qty) > 0).map((l) => ({ sku_id: l.sku!.id, qty: Math.round(Number(l.qty)) }));
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const r = await run("/api/inbound", { ...f, appt: f.appt || undefined, lines: ls }, (x) => `${x.number} is expected ${fmtT(x.appt)}. People and putaway are planned for it.`);
    if (r) onClose();
  };
  return (
    <Drawer title="New delivery" onClose={onClose} wide>
      <form style={{ display: "grid", gap: 14 }} onSubmit={save}>
        <div className="grid g2 stack">
          <label className="field"><span>What it is</span><select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}><option value="po">Purchase order</option><option value="return">Customer return (checked before it is sold again)</option></select></label>
          <label className="field"><span>Appointment (empty: in half an hour)</span><input type="datetime-local" min={sim?.now.slice(0, 16)} value={f.appt} onChange={(e) => setF({ ...f, appt: e.target.value })} /></label>
          <label className="field"><span>Supplier (empty: the product&apos;s own)</span><input type="text" value={f.supplier} onChange={(e) => setF({ ...f, supplier: e.target.value })} /></label>
          <label className="field"><span>Your PO number (empty: made for you)</span><input type="text" value={f.number} onChange={(e) => setF({ ...f, number: e.target.value })} /></label>
        </div>
        <div><div className="eyebrow" style={{ marginBottom: 6 }}>What is on it</div><Lines lines={lines} onChange={setLines} unit="Quantity" /></div>
        <div className="row"><button className="btn primary" disabled={busy || !ls.length}>Add the delivery</button><button type="button" className="btn" onClick={onClose}>Cancel</button></div>
      </form>
    </Drawer>
  );
}

export default function Inbound() {
  const { meta } = useLive();
  const { open } = useDetail();
  const { data, error } = useLiveApi<any>("/api/inbound", 5000);
  const [adding, setAdding] = useState(false);
  if (!data) return <div className="page"><Loading error={error} what="deliveries" /></div>;
  const doors = (meta?.doors || []).filter((d: any) => d.kind === "in");
  const at = (id: number) => data.trucks.find((t: any) => t.door_id === id && t.status === "unloading");
  const n = (s: string[]) => data.trucks.filter((t: any) => s.includes(t.status));
  return (
    <div className="page">
      <Head title="Receiving" actions={<button className="btn primary" onClick={() => setAdding(true)}>New delivery</button>}>Deliveries get the door that frees people soonest. Pallets an order is waiting for skip storage and go straight across the dock.</Head>
      <div className="grid g4" style={{ marginBottom: 14 }}>
        <Tile label="Still to come" value={num(n(["due"]).length)} sub={`${num(n(["due"]).reduce((a: number, t: any) => a + t.pallets, 0))} pallets`} />
        <Tile label="In the yard" value={num(n(["waiting"]).length)} sub={data.wait_avg ? `${span(data.wait_avg)} waited on average` : "nobody waits"} />
        <Tile label="Pallets put away today" value={num(data.done_today)} sub={`${num(data.putaway.length)} on the dock now`} term="Putaway" />
        <Tile label="Straight to an order" value={num(data.cross_today)} sub="pallets that skipped storage" term="Cross-docking" />
      </div>
      {data.short.length > 0 && <div className="note warn" style={{ marginBottom: 14 }}>Orders wait for {data.short.slice(0, 5).map((s: any) => `${s.name} (${num(s.short)})`).join(", ")}. A delivery with it on board is unloaded first.</div>}
      <Panel title="Receiving doors">
        <div className="grid g6">{doors.map((d: any) => {
          const t = at(d.id);
          return <button key={d.id} className="tile" style={{ textAlign: "left", cursor: t ? "pointer" : "default", borderColor: t ? "rgba(75,146,241,.6)" : undefined }} onClick={() => t && open("inbound", t.id)}><div className="eyebrow">{d.name}{d.chilled && " · chilled"}</div>{t ? <><b>{t.number}</b><div className="tiny muted">{t.supplier}</div><div className="tiny">{t.left} of {t.pallets} pallets left</div></> : <div className="muted small">Free</div>}</button>;
        })}</div>
      </Panel>
      <div className="grid split mt">
        <Panel title="Deliveries" tight>
          <table><thead><tr><th>Delivery</th><th>From</th><th>Appointment</th><th>Door</th><th className="num">Pallets</th><th>Status</th></tr></thead>
            <tbody>{data.trucks.map((t: any) => <tr key={t.id} className="click" {...press(() => open("inbound", t.id))}>
              <td className="mono nowrap">{t.number}{t.kind === "return" && <div className="tiny" style={{ color: "var(--warn2)" }}>return</div>}</td><td>{t.supplier}{t.helps.length > 0 && <div className="tiny" style={{ color: "var(--good)" }}>orders wait for this truck</div>}</td><td className="mono nowrap">{fmtT(t.appt)}{t.late_min > 10 && <div className="tiny" style={{ color: "var(--warn2)" }}>{span(t.late_min)} late</div>}</td><td className="mono">{doors.find((d: any) => d.id === t.door_id)?.name}</td><td className="num">{t.pallets}</td><td><Chip s={t.status} /></td></tr>)}
              {!data.trucks.length && <tr><td colSpan={6} className="empty">No deliveries are booked.</td></tr>}</tbody></table>
        </Panel>
        <Panel title="Being put away" tight>
          <table><tbody>{data.putaway.map((t: any) => <tr key={t.id} className="click" {...press(() => open("task", t.id))}><td>{t.sku_name}<div className="muted tiny">{t.why}</div></td><td className="mono nowrap">{t.to}{t.cross && <div><Chip label="To an order" tone="good" /></div>}</td></tr>)}
            {!data.putaway.length && <tr><td className="empty">The dock is clear.</td></tr>}</tbody></table>
          <div className="pb small muted">Each pallet goes to the <Term t="Reserve">reserve</Term> location with the lowest cost of getting there and coming back for it later. Click one to see the runners-up or choose another.</div>
        </Panel>
      </div>
      {adding && <NewDelivery onClose={() => setAdding(false)} />}
    </div>
  );
}
