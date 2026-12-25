"use client";
import { useState } from "react";
import { Lines, blank, type Line } from "@/components/pickers";
import { Chip, Drawer, Head, Loading, Open, useAct, useLiveApi } from "@/components/ui";
import { money, num } from "@/lib/api";

function KitForm({ kit, onClose }: { kit?: any; onClose: () => void }) {
  const { run, busy } = useAct();
  const [code, setCode] = useState(kit?.code || "");
  const [name, setName] = useState(kit?.name || "");
  const [lines, setLines] = useState<Line[]>(kit ? kit.parts.map((p: any) => ({ ...blank(), sku: { id: p.sku_id, code: p.code, name: p.name, kind: p.kind, per_pallet: p.per_pallet, per_case: p.per_case, on_hand: p.free }, qty: String(p.qty) })) : [blank(), blank()]);
  const parts = lines.filter((l) => l.sku && Number(l.qty) > 0).map((l) => ({ sku_id: l.sku!.id, qty: Math.round(Number(l.qty)) }));
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (await run(kit ? `/api/kits/${kit.id}` : "/api/kits", { code, name, parts }, `${name} is saved.`, { method: kit ? "PATCH" : "POST" })) onClose();
  };
  const drop = async () => { if (window.confirm(`Stop selling ${kit.name}? Orders that have it already are still packed.`) && (await run(`/api/kits/${kit.id}`, {}, `${kit.name} is no longer sold.`, { method: "DELETE" }))) onClose(); };
  return (
    <Drawer title={kit ? kit.name : "New kit"} onClose={onClose} wide>
      <form style={{ display: "grid", gap: 14 }} onSubmit={save}>
        <div className="grid g2 stack">
          <label className="field"><span>Code that orders use</span><input type="text" required maxLength={40} disabled={!!kit} value={code} onChange={(e) => setCode(e.target.value)} /></label>
          <label className="field"><span>Name</span><input type="text" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} /></label></div>
        <div><div className="eyebrow" style={{ marginBottom: 6 }}>What goes into one kit</div><Lines lines={lines} onChange={setLines} unit="In one kit" /></div>
        <p className="small muted" style={{ margin: 0 }}>Only products picked by the piece can go into a kit. A change counts for orders that come in from now on.</p>
        <div className="row"><button className="btn primary" disabled={busy || !parts.length}>{busy ? "Saving" : "Save"}</button><button type="button" className="btn" onClick={onClose}>Cancel</button>
          {kit && <button type="button" className="btn" style={{ marginLeft: "auto" }} disabled={busy} onClick={drop}>Stop selling it</button>}</div>
      </form>
    </Drawer>
  );
}

export default function Kits() {
  const { data, error, reload } = useLiveApi<any[]>("/api/kits", 15000);
  const [edit, setEdit] = useState<any>(null);
  return (
    <div className="page">
      <Head title="Kits" actions={<button className="btn primary" onClick={() => setEdit({})}>New kit</button>}>
        Sets sold under one code. An order for a kit reserves and picks its parts, and the packer is told what to put together, so you never count kits as stock.</Head>
      <div className="panel scroll">
        {!data ? <Loading error={error} what="kits" /> :
          <table><thead><tr><th>Kit</th><th>What goes in</th><th className="num">Can be made now</th><th className="num">Sold, 30 days</th><th className="num">Cost of the parts</th><th /></tr></thead>
            <tbody>{data.map((k) => <tr key={k.id}>
              <td>{k.name}<div className="muted tiny mono">{k.code}</div></td>
              <td style={{ minWidth: 240 }}>{k.parts.map((p: any) => <div key={p.sku_id} style={{ padding: "2px 0" }}><span className="mono">{p.qty}</span> × <Open kind="sku" id={p.sku_id}>{p.name}</Open> <span className="muted small">{num(p.free)} free</span> {p.limit && k.can_make < 50 && <Chip label="Runs out first" tone={k.can_make ? "warn" : "bad"} />}</div>)}</td>
              <td className="num" style={{ color: k.can_make ? undefined : "var(--bad2)" }}>{num(k.can_make)}</td><td className="num">{num(k.sold)}</td><td className="num">{money(k.value, 2)}</td>
              <td className="right"><button className="btn sm" onClick={() => setEdit(k)}>Change</button></td></tr>)}
              {!data.length && <tr><td colSpan={6} className="empty">No kits yet. Make one here, or add a Kits sheet to your upload.</td></tr>}</tbody></table>}
      </div>
      {edit && <KitForm kit={edit.id ? edit : undefined} onClose={() => { setEdit(null); reload(); }} />}
    </div>
  );
}
