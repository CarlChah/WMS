"use client";
import { useRef, useState } from "react";
import { fmtT, num, sendFile } from "@/lib/api";
import { useLive } from "@/lib/live";
import { Chip, Drawer, Open } from "./ui";

const EXAMPLE = "Order number,Customer,Product code,Quantity,Ship by\n1001,W001,C0105,12,\n1001,W001,C0110,6,\n1002,S001,C0105,4,\n";

/** Orders from a file while the day runs: first what they would do to the plan, then the button that adds them. */
export default function OrderFile({ onClose }: { onClose: () => void }) {
  const { toast, refresh, bump } = useLive();
  const [file, setFile] = useState<File | null>(null);
  const [r, setR] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const send = async (f: File, save: boolean) => {
    setFile(f);
    setBusy(true);
    try {
      const x = await sendFile(`/api/data/orders?save=${save}`, f);
      setR(x);
      if (x.saved) { toast(`${num(x.summary.orders)} order${x.summary.orders === 1 ? " is" : "s are"} in the plan.`); refresh(); bump(); }
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy(false);
    if (input.current) input.current.value = "";
  };
  const example = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([EXAMPLE], { type: "text/csv" }));
    a.download = "orders-example.csv";
    a.click();
  };
  const s = r?.summary;
  return (
    <Drawer title="Orders from a file" onClose={onClose} wide>
      <div style={{ display: "grid", gap: 14 }}>
        {!r?.saved && <>
          <p className="ink2" style={{ margin: 0 }}>A CSV or Excel file with one row for each line of an order: order number, customer, product code and quantity. Ship by, priority and a delivery address are optional. Customers you do not have yet are added. Orders that are already here are left alone, so sending the same file twice does no harm. <button className="linklike" onClick={example}>Get an example</button></p>
          <div className="dropzone" role="button" tabIndex={0} aria-label="Choose a file with orders" onClick={() => input.current?.click()} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
            onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files?.[0]; if (f) send(f, false); }}>
            <b>{busy ? "Planning with these orders in it" : file ? file.name : "Drop a file here, or click to choose one"}</b><span className="small muted">{file && !busy ? "Drop another file to check that one instead" : "Nothing is saved until you say so"}</span></div>
          <input ref={input} type="file" accept=".csv,.txt,.tsv,.xlsx" hidden onChange={(e) => e.target.files?.[0] && send(e.target.files[0], false)} />
        </>}
        {r && !r.ok && <div><div className="note bad" style={{ marginBottom: 8 }}>{num(r.error_count)} problem{r.error_count === 1 ? "" : "s"} in this file. Nothing was added.</div>
          <table><thead><tr><th className="num">Row</th><th>Column</th><th>Problem</th></tr></thead><tbody>{r.errors.slice(0, 50).map((e: any, i: number) => <tr key={i}><td className="num">{e.row ?? ""}</td><td>{e.column ?? ""}</td><td>{e.message}</td></tr>)}</tbody></table></div>}
        {r?.ok && r.notes.map((n: string, i: number) => <div key={i} className="note">{n}</div>)}
        {r?.ok && s.orders > 0 && <>
          <div className="impact"><div className="big">{num(s.orders)} orders, {num(s.lines)} lines{r.saved ? " added" : ""}</div>
            <div className="stats">
              <div><b>{num(s.trips)}</b><small>picking trips, {num(s.shared)} shared with other orders</small></div>
              <div><b style={{ color: s.late ? "var(--bad2)" : undefined }}>{num(s.late)}</b><small>of them late</small></div>
              <div><b style={{ color: s.short ? "var(--warn2)" : undefined }}>{num(s.short)}</b><small>missing stock</small></div>
              <div><b style={{ color: s.late_after > s.late_before ? "var(--bad2)" : undefined }}>{num(s.late_after)}</b><small>orders late in the whole plan ({num(s.late_before)} before)</small></div>
            </div></div>
          <div className="scroll" style={{ maxHeight: 380 }}><table><thead><tr><th>Order</th><th>Customer</th><th>Ready</th><th>Leaves</th><th /></tr></thead><tbody>{s.rows.map((o: any) => <tr key={o.number}><td className="mono">{o.id ? <Open kind="order" id={o.id}>{o.number}</Open> : o.number}</td><td>{o.customer}</td><td className="mono small">{o.eta ? fmtT(o.eta) : "no stock"}</td><td className="mono small">{fmtT(o.due)}</td><td>{o.late && <Chip label="Late" tone="bad" />} {o.short > 0 && <Chip label={`${num(o.short)} short`} tone="warn" />}</td></tr>)}</tbody></table></div>
        </>}
        <div className="row">
          {r?.ok && !r.saved && s.orders > 0 && <button className="btn primary" disabled={busy} onClick={() => file && send(file, true)}>{busy ? "Adding" : `Add ${num(s.orders)} order${s.orders === 1 ? "" : "s"}`}</button>}
          <button className="btn" onClick={onClose}>{r?.saved ? "Done" : "Cancel"}</button></div>
      </div>
    </Drawer>
  );
}
