"use client";
import { useState } from "react";
import type { DetailKind } from "@/components/detailctx";
import { Head, Loading, Open, useLiveApi } from "@/components/ui";
import { fmtT } from "@/lib/api";

const D = new Set(["order", "task", "sku", "worker", "inbound", "departure"]);
export default function Activity() {
  const [q, setQ] = useState("");
  const [hand, setHand] = useState(false);
  const { data, error } = useLiveApi<any[]>("/api/events?limit=500", 6000);
  const rows = (data || []).filter((e) => (!hand || !["system", "planner", "autopilot", ""].includes((e.actor || "").toLowerCase())) && `${e.message} ${e.actor}`.toLowerCase().includes(q.toLowerCase()));
  return (
    <div className="page">
      <Head title="Activity log">Everything that happened and who did it, newest first.</Head>
      <div className="filters"><input type="search" placeholder="Search the log" value={q} onChange={(e) => setQ(e.target.value)} /><label className="row small"><input type="checkbox" checked={hand} onChange={(e) => setHand(e.target.checked)} />Only what people did</label></div>
      <div className="panel">{!data ? <Loading error={error} what="the log" /> : <ul className="feed">{rows.slice(0, 300).map((e) => <li key={e.id}><time>{fmtT(e.ts)}</time><span>{D.has(e.entity) && e.entity_id ? <Open kind={e.entity as DetailKind} id={e.entity_id}>{e.message}</Open> : e.message}{e.actor && !["system"].includes(e.actor) && <span className="muted small"> · {e.actor}</span>}</span></li>)}{!rows.length && <li className="muted">Nothing matches.</li>}</ul>}</div>
    </div>
  );
}
