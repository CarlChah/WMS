"use client";
import { useEffect, useState } from "react";
import { useDetail } from "@/components/detailctx";
import { FLAG } from "@/components/details";
import { ClientSelect, useClients } from "@/components/billing";
import { ProductForm, RecordFile } from "@/components/records";
import { Chip, Head, Loading, Term, Tile, useLiveApi, press } from "@/components/ui";
import { compact, download, num } from "@/lib/api";
import { useLive } from "@/lib/live";

export default function Stock() {
  const { toast } = useLive();
  const { open } = useDetail();
  const [f, setF] = useState({ q: "", flag: "", sort: "fast", client: "" });
  const clients = useClients();
  const [n, setN] = useState(100);
  const [add, setAdd] = useState<"" | "one" | "file">("");
  useEffect(() => { const p = new URLSearchParams(window.location.search); if (p.get("flag")) setF((x) => ({ ...x, flag: p.get("flag")! })); }, []);
  const { data, error } = useLiveApi<any>(`/api/stock?q=${encodeURIComponent(f.q)}&flag=${f.flag}&sort=${f.sort}${f.client ? `&client=${f.client === "own" ? 0 : clients.find((c) => c.code === f.client)?.id}` : ""}&limit=${n}`, 10000);
  const s = data?.summary;
  const Pick = ({ flag, label, value, sub, term }: any) => <button className="tile" style={{ textAlign: "left", cursor: "pointer", borderColor: f.flag === flag ? "rgba(75,146,241,.7)" : undefined }} aria-pressed={f.flag === flag} onClick={() => setF({ ...f, flag: f.flag === flag ? "" : flag })}><div className="eyebrow">{term ? <Term t={term}>{label}</Term> : label}</div><div className="v">{num(value)}</div><div className="s">{sub}</div></button>;
  return (
    <div className="page">
      <Head title="Inventory" actions={<><button className="btn" onClick={() => download("/api/data/export/stock.csv", "stock.csv").catch((e) => toast(e.message, true))}>Download as CSV</button><button className="btn" onClick={() => setAdd("file")}>Products from a file</button><button className="btn primary" onClick={() => setAdd("one")}>New product</button></>}>What you have, where it is, how long it lasts and what is on its way. Click a product for its history, lots and refill levels.</Head>
      {s && <div className="grid g6" style={{ marginBottom: 14 }}>
        <Tile label="On hand" value={"$" + compact(s.value)} sub={`${num(s.skus)} products`} />
        <Pick flag="out" label="Out of stock" value={s.out} sub="nothing left to pick" />
        <Pick flag="reorder" label="Order more" value={s.reorder} sub="below the order point" term="Reorder point" />
        <Pick flag="expiring" label="Expires soon" value={s.expiring} sub="will not sell in time" />
        <Pick flag="slow" label="Slow" value={s.slow} sub="more than three months" />
        <Tile label="Reserve in use" value={num((100 * s.reserve_used) / Math.max(1, s.reserve), 0)} unit="%" sub={`${num(s.reserve - s.reserve_used)} free locations`} term="Reserve" />
      </div>}
      {add === "one" && <ProductForm onClose={() => setAdd("")} />}
      {add === "file" && <RecordFile what="products" onClose={() => setAdd("")} />}
      <div className="filters">
        <input type="search" placeholder="Product, location, family or supplier" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} />
        <select className="pillsel" aria-label="Sort" value={f.sort} onChange={(e) => setF({ ...f, sort: e.target.value })}><option value="fast">Fastest first</option><option value="days">Runs out first</option><option value="waiting">Most wanted</option><option value="value">Most money</option><option value="code">By code</option></select>
        {clients.length > 0 && <ClientSelect className="pillsel" value={f.client} onChange={(client) => setF({ ...f, client })} clients={[{ id: 0, code: "own", name: "Our own goods" }, ...clients]} none="Everybody's goods" />}
        {f.flag && <button className="pill sm on" onClick={() => setF({ ...f, flag: "" })}>{FLAG[f.flag]} ✕</button>}
      </div>
      <div className="panel scroll">
        {!data ? <Loading error={error} what="stock" /> : <>
          <table><thead><tr><th>Product</th><th><Term t="ABC">Class</Term></th><th>Picked from</th><th className="num">On hand</th><th className="num">Wanted</th><th className="num">Coming</th><th className="num">A day</th><th className="num">Days left</th><th /></tr></thead>
            <tbody>{data.rows.map((k: any) => <tr key={k.id} className="click" {...press(() => open("sku", k.id))}>
              <td>{k.name}<div className="muted tiny mono">{[k.code, k.family, k.client].filter(Boolean).join(" · ")}</div></td><td>{k.abc}</td><td className="mono small">{k.loc || "reserve"}{k.loc && k.face < k.face_min && <div className="tiny" style={{ color: "var(--warn2)" }}>{num(k.face)} left there</div>}</td>
              <td className="num">{num(k.on_hand)}{k.held > 0 && <div className="tiny muted">{num(k.held)} held</div>}</td><td className="num">{num(k.waiting)}</td><td className="num">{k.coming ? num(k.coming) : ""}</td><td className="num">{num(k.units_day, k.units_day < 10 ? 1 : 0)}</td>
              <td className="num" style={{ color: k.days_left != null && k.days_left < k.lead_days ? "var(--bad2)" : undefined }}>{k.days_left == null ? "" : k.days_left > 365 ? "365+" : num(k.days_left, 1)}</td>
              <td className="nowrap">{k.flags.map((x: string) => <span key={x}><Chip label={FLAG[x] || x} tone={x === "out" ? "bad" : x === "slow" ? "" : "warn"} /> </span>)}</td></tr>)}
              {!data.rows.length && <tr><td colSpan={9} className="empty">No product matches.</td></tr>}</tbody></table>
          {data.total > data.rows.length && <div className="pb"><button className="btn sm" onClick={() => setN(n + 200)}>Show more ({num(data.total - data.rows.length)} left)</button></div>}</>}
      </div>
    </div>
  );
}
