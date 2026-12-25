"use client";
import Link from "next/link";
import { BarList } from "@/components/charts";
import { useDetail } from "@/components/detailctx";
import { Chip, Head, Loading, Meter, Panel, Term, Tile, useLiveApi, press } from "@/components/ui";
import { fmtT, minsBetween, money, num, span } from "@/lib/api";

export default function Shipping() {
  const { open } = useDetail();
  const { data, error } = useLiveApi<any>("/api/shipping", 5000);
  if (!data) return <div className="page"><Loading error={error} what="shipping" /></div>;
  const next = data.departures.find((d: any) => d.status === "open");
  const c = data.cartons;
  return (
    <div className="page">
      <Head title="Shipping" actions={<Link className="btn" href="/connections">Book trucks in the TMS</Link>}>Outbound trucks and how far their orders are. Holding a truck or changing its time moves the picking behind it.</Head>
      <div className="grid g4" style={{ marginBottom: 14 }}>
        <Tile label="Next truck" value={next ? fmtT(next.leaves, "time") : "none"} sub={next ? `${next.route}, in ${span(minsBetween(data.now, next.leaves))}` : "nothing is due out"} />
        <Tile label="Boxes packed today" value={num(c.n)} sub={`${num(c.fill)}% full on average`} term="Cubing" />
        <Tile label="Box cost" value={money(c.cost, 0)} sub={c.n ? `${money(c.cost / c.n, 2)} a box` : "none yet"} />
        <Tile label="Weight you pay for" value={num(c.billed_lb)} unit="lb" sub={`${num(c.lb)} lb real weight`} term="Billed weight" />
      </div>
      <div className="grid split">
        <Panel title="Outbound trucks" tight>
          <table><thead><tr><th>Truck</th><th>Leaves</th><th>Door</th><th>Ready</th><th className="num">Pallets</th><th>Status</th></tr></thead>
            <tbody>{data.departures.map((d: any) => <tr key={d.id} className="click" {...press(() => open("departure", d.id))}>
              <td><b>{d.route}</b><div className="muted tiny">{d.carrier}{d.tms_ref && ` · ${d.tms_ref}`}</div></td><td className="mono nowrap">{fmtT(d.leaves)}{d.held_min > 0 && <div className="tiny" style={{ color: "var(--warn2)" }}>held {span(d.held_min)}</div>}</td><td className="mono">{d.door}</td>
              <td style={{ minWidth: 130 }}><Meter pct={d.orders ? (100 * d.ready) / d.orders : 0} tone={d.late ? "bad" : ""} /><div className="muted tiny" style={{ marginTop: 3 }}>{d.orders ? `${d.ready} of ${d.orders} ready${d.kind === "truck" && d.status === "open" && d.ready ? `, ${d.loaded} loaded` : ""}` : "no orders yet"}</div></td><td className="num">{num(d.pallets)}</td>
              <td className="nowrap"><Chip s={d.status} />{d.late > 0 && <> <Chip label={`${d.late} late`} tone="bad" /></>}</td></tr>)}
              {!data.departures.length && <tr><td colSpan={6} className="empty">No trucks today.</td></tr>}</tbody></table>
        </Panel>
        <Panel title="Boxes used today">
          <BarList rows={c.by.map((b: any) => ({ label: b.box, value: b.n }))} />
          <p className="small muted mt">The system tries every mix of box sizes and takes the one with the lowest cost of cardboard and <Term t="Billed weight">billed weight</Term> together.</p>
        </Panel>
      </div>
    </div>
  );
}
