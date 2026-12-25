"use client";
import { BarList, LineChart, SERIES, StackBar } from "@/components/charts";
import { Head, Loading, Panel, Term, Tile, useLiveApi } from "@/components/ui";
import { CHANNEL, KIND_COLOR, KIND_LABEL, download, fmtT, money, num } from "@/lib/api";
import { useLive } from "@/lib/live";

const pct = (a: number, b: number) => (b ? (100 * a) / b : null);

export default function Reports() {
  const { toast, sim, meta } = useLive();
  const sample = meta?.source === "sample";
  const { data, error } = useLiveApi<any>("/api/reports", 20000);
  if (!data) return <div className="page"><Loading error={error} what="the results" /></div>;
  const all = [...data.days, data.today];
  const sum = (k: string) => all.reduce((a: number, d: any) => a + (d[k] || 0), 0);
  const lab = (d: any) => (d.partial ? "Today" : fmtT(d.day + "T00:00", "day").replace(/ \w+$/, ""));
  const w = data.walking;
  const save = (what: string) => download(`/api/data/export/${what}.csv?days=14`, `${what}.csv`).catch((e) => toast(e.message, true));
  return (
    <div className="page">
      <Head title="Results" actions={<>{["orders", "tasks", "history"].map((x) => <button key={x} className="btn" onClick={() => save(x)}>{{ orders: "Orders", tasks: "Tasks", history: "Stock movements" }[x]} CSV</button>)}</>}>Service, cost and labor. Every number comes from finished orders and tasks.</Head>
      <div className="grid g4" style={{ marginBottom: 14 }}>
        <Tile label="On time" value={num(pct(sum("on_time"), sum("shipped")) ?? 0, 1)} unit="%" sub={`${num(sum("shipped"))} orders shipped`} />
        <Tile label="On time and complete" value={num(pct(sum("perfect"), sum("shipped")) ?? 0, 1)} unit="%" term="Perfect order" sub={`${num(sum("shipped") - sum("full"))} went out short`} />
        <Tile label="Labor per order" value={sum("shipped") ? money(sum("labor_cost") / sum("shipped"), 2) : "none yet"} sub={`${num(sum("hours"), 0)} hours worked`} />
        <Tile label="Walking saved" value={num(w.saved_pct ?? 0)} unit="%" sub={`${num(w.saved_h, 1)} hours, ${money(w.saved_usd)} against one order at a time`} term="Batch picking" />
      </div>
      {data.days.length > 0 && <div className="grid g3 stack" style={{ marginBottom: 14 }}>
        <Panel title="Orders shipped a day"><LineChart data={data.days.map((d: any) => ({ label: lab(d), values: [d.shipped] }))} series={["Orders"]} area /></Panel>
        <Panel title="On time and complete, %"><LineChart data={all.map((d: any) => ({ label: lab(d), values: [pct(d.on_time, d.shipped), pct(d.full, d.shipped)] }))} series={["On time", "Complete"]} yMin={80} yMax={100} /></Panel>
        <Panel title="Labor per order, $"><LineChart data={all.map((d: any) => ({ label: lab(d), values: [d.partial && d.shipped < 50 ? null : d.cost_order] }))} series={["Dollars"]} colors={[SERIES[1]]} fmt={(v) => v.toFixed(2)} /></Panel>
      </div>}
      <div className="grid g3 stack">
        <Panel title="Where today's hours went"><StackBar parts={Object.entries(data.today.kinds as Record<string, any>).filter(([, k]) => k.hours > 0).sort((a, b) => b[1].hours - a[1].hours).map(([k, v]) => ({ label: KIND_LABEL[k], value: v.hours, color: KIND_COLOR[k] }))} fmt={(v) => `${v.toFixed(1)} h`} /></Panel>
        <Panel title="By kind of customer" tight><table><thead><tr><th>Customers</th><th className="num">Orders</th><th className="num">On time</th><th className="num">Complete</th></tr></thead><tbody>{data.channels.map((c: any) => <tr key={c.channel}><td>{CHANNEL[c.channel]}</td><td className="num">{num(c.orders)}</td><td className="num">{num(pct(c.on_time, c.orders), 1)}%</td><td className="num">{num(pct(c.full, c.orders), 1)}%</td></tr>)}{!data.channels.length && <tr><td colSpan={4} className="empty">Nothing has shipped yet.</td></tr>}</tbody></table>
          {data.late.length > 0 && <div className="pb"><div className="eyebrow" style={{ marginBottom: 8 }}>Why orders missed their truck</div><BarList rows={data.late.map((l: any) => ({ label: l.why, value: l.n }))} color="var(--s2)" /></div>}</Panel>
        <Panel title="Customers" tight><table><thead><tr><th>Customer</th><th className="num">Orders</th><th className="num">Missed</th><th className="num">Short</th></tr></thead><tbody>{[...data.customers].sort((a: any, b: any) => b.missed + b.short - a.missed - a.short).slice(0, 12).map((c: any) => <tr key={c.name}><td>{c.name}</td><td className="num">{c.orders}</td><td className="num">{c.missed || ""}</td><td className="num">{c.short || ""}</td></tr>)}</tbody></table></Panel>
      </div>
      {sample && data.days.length > 0 && <p className="small muted mt">The two weeks before {fmtT(sim?.start, "day")} are made-up results that belong to the sample warehouse. Everything after that comes from work done here.</p>}
      {!data.days.length && <p className="small muted mt">The charts by day start after the first midnight. Use +4 h at the top to get there faster. <Term t="Perfect order">What counts as perfect?</Term></p>}
    </div>
  );
}
