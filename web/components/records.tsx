"use client";
import { useRef, useState } from "react";
import { num, PRIORITY, sendFile } from "@/lib/api";
import { useLive } from "@/lib/live";
import { ClientSelect, useClients } from "./billing";
import { useDetail } from "./detailctx";
import { Chip, Drawer, useAct } from "./ui";

export type Place = { ship_to?: string; street: string; city: string; state: string; zip: string };

export function AddressFields({ value: v, onChange, name }: { value: Place; onChange: (v: Place) => void; name?: boolean }) {
  const field = (k: keyof Place, label: string, more: any = {}) => <label className="field" style={more.style}><span>{label}</span><input type="text" value={v[k] || ""} maxLength={more.max || 80} onChange={(e) => onChange({ ...v, [k]: e.target.value })} /></label>;
  return (
    <div style={{ display: "grid", gap: 10 }}>
      {name && field("ship_to", "Name on the label", { max: 120 })}
      {field("street", "Street", { max: 160 })}
      <div className="row" style={{ alignItems: "flex-end" }}>{field("city", "City", { style: { flex: "1 1 120px" } })}{field("state", "State", { max: 20, style: { width: 90 } })}{field("zip", "ZIP code", { max: 12, style: { width: 110 } })}</div>
    </div>
  );
}

const TYPE: Record<string, string> = { store: "Store", wholesale: "Wholesale", online: "Online, by parcel" };

/** Add a customer, or change one. */
export function CustomerForm({ customer, routes, onClose }: { customer?: any; routes: any[]; onClose: () => void }) {
  const { run, busy } = useAct();
  const { reloadMeta } = useLive();
  const [c, setC] = useState<any>(customer || { code: "", name: "", channel: "store", priority: 1, route: "", min_shelf_days: 0, street: "", city: "", state: "", zip: "" });
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const r = await run(customer ? `/api/customers/${customer.id}` : "/api/customers", c, `${c.name} is saved.`, { method: customer ? "PATCH" : "POST" });
    if (r) { reloadMeta(); onClose(); }
  };
  return (
    <Drawer title={customer ? customer.name : "New customer"} onClose={onClose}>
      <form style={{ display: "grid", gap: 14 }} onSubmit={save}>
        <label className="field"><span>Name</span><input type="text" required maxLength={120} value={c.name} onChange={(e) => setC({ ...c, name: e.target.value })} /></label>
        {!customer && <label className="field"><span>Code (empty: the next free one)</span><input type="text" maxLength={20} value={c.code} onChange={(e) => setC({ ...c, code: e.target.value })} /></label>}
        <AddressFields value={c} onChange={(a) => setC({ ...c, ...a })} />
        <div className="grid g2">
          <label className="field"><span>Type</span><select value={c.channel} onChange={(e) => setC({ ...c, channel: e.target.value })}>{Object.entries(TYPE).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
          <label className="field"><span>Truck route</span><select value={c.route} onChange={(e) => setC({ ...c, route: e.target.value })}>{!customer && <option value="">The usual one for its state</option>}{routes.map((r) => <option key={r.route}>{r.route}</option>)}</select></label>
          <label className="field"><span>Priority</span><select value={c.priority} onChange={(e) => setC({ ...c, priority: Number(e.target.value) })}>{[1, 2, 3].map((p) => <option key={p} value={p}>{PRIORITY[p]}</option>)}</select></label>
          <label className="field"><span>Shelf life left, days at least</span><input type="number" min={0} max={3650} value={c.min_shelf_days} onChange={(e) => setC({ ...c, min_shelf_days: e.target.value })} /></label>
        </div>
        <p className="small muted" style={{ margin: 0 }}>The route and priority count for new orders. Pickers never get stock for this customer that expires sooner than the days above.</p>
        <div className="row"><button className="btn primary" disabled={busy}>{busy ? "Saving" : "Save"}</button><button type="button" className="btn" onClick={onClose}>Cancel</button></div>
      </form>
    </Drawer>
  );
}

const SIZES: [string, string][] = [["l_in", "Length, in"], ["w_in", "Width, in"], ["h_in", "Height, in"], ["lb", "Weight, lb"], ["value", "Cost, $"], ["shelf_days", "Shelf life, days"], ["lead_days", "Lead time, days"], ["units_day", "Sold a day"]];

/** Add a product. Only the first fields are needed; the rest gets a usual value and can be changed later. */
export function ProductForm({ onClose }: { onClose: () => void }) {
  const { run, busy } = useAct();
  const { open } = useDetail();
  const [p, setP] = useState<any>({ code: "", name: "", kind: "case", per_case: "", per_pallet: "", zone: "ambient", hazmat: "no", family: "", supplier: "", client: "" });
  const clients = useClients();
  const text = (k: string, label: string, more: any = {}) => <label className="field"><span>{label}</span><input {...more} type={more.type || "text"} value={p[k] ?? ""} onChange={(e) => setP({ ...p, [k]: e.target.value })} /></label>;
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const r = await run("/api/skus", p, (x) => `${x.name} is added${x.loc ? `, picked from ${x.loc}` : ""}.`);
    if (r) { onClose(); open("sku", r.id); }
  };
  return (
    <Drawer title="New product" onClose={onClose}>
      <form style={{ display: "grid", gap: 14 }} onSubmit={save}>
        <div className="grid g2">{text("code", "Code", { required: true, maxLength: 40 })}{text("name", "Name", { required: true, maxLength: 120 })}
          <label className="field"><span>Picked by</span><select value={p.kind} onChange={(e) => setP({ ...p, kind: e.target.value })}><option value="case">The case</option><option value="piece">The piece</option></select></label>
          {text("per_pallet", p.kind === "case" ? "Cases on a pallet" : "Pieces on a pallet", { type: "number", min: 1 })}
          {p.kind === "piece" && text("per_case", "Pieces in a case", { type: "number", min: 1 })}
          <label className="field"><span>Temperature</span><select value={p.zone} onChange={(e) => setP({ ...p, zone: e.target.value })}><option value="ambient">Ambient</option><option value="chilled">Chilled</option></select></label>
          <label className="field"><span>Hazardous</span><select value={p.hazmat} onChange={(e) => setP({ ...p, hazmat: e.target.value })}><option value="no">No</option><option value="yes">Yes</option></select></label>
          {text("family", "Family", { maxLength: 60 })}{text("supplier", "Supplier", { maxLength: 80 })}
          {clients.length > 0 && <label className="field"><span>Whose goods</span><ClientSelect value={p.client} onChange={(client) => setP({ ...p, client })} clients={clients} /></label>}</div>
        <details><summary className="small muted" style={{ cursor: "pointer" }}>Size, cost and sales (optional)</summary>
          <div className="grid g2" style={{ marginTop: 10 }}>{SIZES.map(([k, l]) => <div key={k}>{text(k, l, { type: "number", step: "any", min: 0 })}</div>)}</div></details>
        <p className="small muted" style={{ margin: 0 }}>It gets a free pick location right away. Its first stock comes in with a delivery, on the Receiving screen.</p>
        <div className="row"><button className="btn primary" disabled={busy}>{busy ? "Saving" : "Add the product"}</button><button type="button" className="btn" onClick={onClose}>Cancel</button></div>
      </form>
    </Drawer>
  );
}

/** New and changed products or customers from a file: first what it would do, then the button that does it. */
export function RecordFile({ what, onClose }: { what: "products" | "customers"; onClose: () => void }) {
  const { toast, bump, reloadMeta } = useLive();
  const [file, setFile] = useState<File | null>(null);
  const [r, setR] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const send = async (f: File, save: boolean) => {
    setFile(f);
    setBusy(true);
    try {
      const x = await sendFile(`/api/data/records?what=${what}&save=${save}&filename=${encodeURIComponent(f.name)}`, f);
      setR(x);
      if (x.saved) { toast(`${num(x.summary.new)} added, ${num(x.summary.changed)} changed.`); reloadMeta(); bump(); }
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy(false);
    if (input.current) input.current.value = "";
  };
  const s = r?.summary, todo = r?.ok ? s.new + s.changed : 0;
  return (
    <Drawer title={what === "products" ? "Products from a file" : "Customers from a file"} onClose={onClose} wide>
      <div style={{ display: "grid", gap: 14 }}>
        {!r?.saved && <>
          <p className="ink2" style={{ margin: 0 }}>{what === "products" ? "An Excel or CSV list with a product code on every row. New codes are added, and columns you include for a code you already have are changed. Stock is not touched."
            : "An Excel or CSV list with a customer code and a name on every row. New codes are added, and columns you include for a code you already have are changed."}</p>
          <div className="dropzone" role="button" tabIndex={0} aria-label="Choose a file" onClick={() => input.current?.click()} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
            onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files?.[0]; if (f) send(f, false); }}>
            <b>{busy ? "Reading" : file ? file.name : "Drop a file here, or click to choose one"}</b><span className="small muted">Nothing is saved until you say so</span></div>
          <input ref={input} type="file" accept=".csv,.txt,.tsv,.xlsx" hidden onChange={(e) => e.target.files?.[0] && send(e.target.files[0], false)} />
        </>}
        {r && !r.ok && <div><div className="note bad" style={{ marginBottom: 8 }}>{num(r.error_count)} problem{r.error_count === 1 ? "" : "s"} in this file. Nothing was saved.</div>
          <table><thead><tr><th className="num">Row</th><th>Column</th><th>Problem</th></tr></thead><tbody>{r.errors.slice(0, 50).map((e: any, i: number) => <tr key={i}><td className="num">{e.row ?? ""}</td><td>{e.column ?? ""}</td><td>{e.message}</td></tr>)}</tbody></table></div>}
        {r?.ok && r.notes.map((n: string, i: number) => <div key={i} className="note">{n}</div>)}
        {r?.ok && <><div className="big">{r.saved ? "Saved: " : ""}{num(s.new)} new, {num(s.changed)} changed, {num(s.same)} as they were</div>
          <div className="scroll" style={{ maxHeight: 360 }}><table><tbody>{s.rows.map((x: any) => <tr key={x.code}><td className="mono">{x.code}</td><td>{x.name}</td><td className="right">{x.what !== "same" && <Chip label={x.what === "new" ? "New" : "Changed"} tone={x.what === "new" ? "good" : "acc"} />}</td></tr>)}</tbody></table></div></>}
        <div className="row">{r?.ok && !r.saved && todo > 0 && <button className="btn primary" disabled={busy} onClick={() => file && send(file, true)}>{busy ? "Saving" : `Save ${num(todo)} ${todo === 1 ? what.slice(0, -1) : what}`}</button>}
          <button className="btn" onClick={onClose}>{r?.saved ? "Done" : "Cancel"}</button></div>
      </div>
    </Drawer>
  );
}
