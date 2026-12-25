"use client";
import { useState } from "react";
import { CustomerForm, RecordFile } from "@/components/records";
import { Head, Loading, Term, useLiveApi } from "@/components/ui";
import { CHANNEL, fmtT, num, PRIORITY } from "@/lib/api";

export default function Customers() {
  const [q, setQ] = useState("");
  const [n, setN] = useState(100);
  const [edit, setEdit] = useState<any>(null);
  const [file, setFile] = useState(false);
  const { data, error, reload } = useLiveApi<any>(`/api/customers?q=${encodeURIComponent(q)}&limit=${n}`, 30000);
  return (
    <div className="page">
      <Head title="Customers" actions={<><button className="btn" onClick={() => setFile(true)}>From a file</button><button className="btn primary" onClick={() => setEdit({})}>New customer</button></>}>
        Who you ship to. The route decides the truck, the priority what is protected when time is short, and the address goes on labels and packing slips.</Head>
      {data?.no_address > 0 && <div className="note warn" style={{ marginBottom: 14 }}>{num(data.no_address)} customer{data.no_address === 1 ? " has" : "s have"} no full address, so {data.no_address === 1 ? "its" : "their"} labels show only what is known. Online customers are not counted: their address comes with each order.</div>}
      <div className="filters"><input type="search" placeholder="Name, code, city or route" value={q} onChange={(e) => setQ(e.target.value)} />{data && <span className="small muted">{num(data.total)} of {num(data.all)}</span>}</div>
      <div className="panel scroll">
        {!data ? <Loading error={error} what="customers" /> : <>
          <table><thead><tr><th>Customer</th><th>Address</th><th>Type</th><th>Route</th><th>Priority</th><th className="num"><Term t="FEFO">Shelf life, days</Term></th><th className="num">Orders, 30 days</th><th>Last order</th></tr></thead>
            <tbody>{data.rows.map((c: any) => <tr key={c.id} className="click" tabIndex={0} onClick={() => setEdit(c)} onKeyDown={(e) => e.key === "Enter" && setEdit(c)}>
              <td>{c.name}<div className="muted tiny mono">{c.code}</div></td>
              <td>{c.street}<div className={c.street ? "muted tiny" : ""}>{[c.city, [c.state, c.zip].filter(Boolean).join(" ")].filter(Boolean).join(", ") || (c.channel === "online" ? <span className="muted">comes with each order</span> : "")}</div></td>
              <td>{CHANNEL[c.channel]}</td><td>{c.route}</td><td>{PRIORITY[c.priority]}</td><td className="num">{c.min_shelf_days || ""}</td><td className="num">{num(c.orders)}</td><td className="mono small nowrap">{c.last ? fmtT(c.last) : ""}</td></tr>)}
              {!data.rows.length && <tr><td colSpan={8} className="empty">No customer matches.</td></tr>}</tbody></table>
          {data.total > data.rows.length && <div className="pb"><button className="btn sm" onClick={() => setN(n + 200)}>Show more ({num(data.total - data.rows.length)} left)</button></div>}</>}
      </div>
      {edit && <CustomerForm customer={edit.id ? edit : undefined} routes={data?.routes || []} onClose={() => { setEdit(null); reload(); }} />}
      {file && <RecordFile what="customers" onClose={() => setFile(false)} />}
    </div>
  );
}
