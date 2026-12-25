"use client";
import { useEffect, useRef, useState } from "react";
import { api, num } from "@/lib/api";

export type SkuHit = { id: number; code: string; name: string; kind: string; per_pallet: number; per_case: number; on_hand: number };

/** Type part of a product code or name and choose it with the mouse or the keyboard. */
export function SkuPicker({ value, onPick, autoFocus, sets }: { value: SkuHit | null; onPick: (s: SkuHit) => void; autoFocus?: boolean; sets?: boolean }) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [hits, setHits] = useState<SkuHit[]>([]);
  const [at, setAt] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    let live = true;
    const id = setTimeout(() => api(`/api/skus?q=${encodeURIComponent(q)}&limit=12${sets ? "&sets=true" : ""}`).then((r) => { if (live) { setHits(r); setAt(0); } }).catch(() => {}), 140);
    return () => { live = false; clearTimeout(id); };
  }, [q, open, sets]);
  useEffect(() => {
    if (!open) return;
    const h = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, [open]);
  const pick = (s?: SkuHit) => {
    if (!s) return;
    onPick(s);
    setQ("");
    setOpen(false);
  };
  return (
    <div className="combo" ref={box}>
      <input type="text" autoFocus={autoFocus} placeholder="Product code or name" aria-label="Product" value={open ? q : value ? `${value.code} ${value.name}` : ""} onFocus={() => { setOpen(true); setQ(""); }} onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setAt((a) => Math.min(hits.length - 1, a + 1)); }
          else if (e.key === "ArrowUp") { e.preventDefault(); setAt((a) => Math.max(0, a - 1)); }
          else if (e.key === "Enter") { e.preventDefault(); pick(hits[at]); }
          else if (e.key === "Escape" && open) { e.stopPropagation(); setOpen(false); }
        }} />
      {value && !open && <span className="hint">{value.kind === "kit" ? `${num(value.on_hand)} can be made · kit` : <>{num(value.on_hand)} on hand · {value.kind === "case" ? `cases, ${value.per_pallet} on a pallet` : `pieces, ${value.per_case} in a case`}</>}</span>}
      {open && <div className="opts" role="listbox">
        {hits.map((s, i) => (
          <button type="button" key={s.id} className="opt" data-on={i === at || undefined} onMouseDown={(e) => { e.preventDefault(); pick(s); }}>{s.code} {s.name}<small>{num(s.on_hand)} {s.kind === "kit" ? "can be made · kit" : <>on hand · {s.kind === "case" ? "cases" : "pieces"}</>}</small></button>
        ))}
        {!hits.length && <div className="empty small">No product matches.</div>}
      </div>}
    </div>
  );
}

export type Line = { key: number; sku: SkuHit | null; qty: string };
let n = 0;
export const blank = (): Line => ({ key: ++n, sku: null, qty: "" });

/** The lines of an order or a delivery: product and amount, as many rows as needed. */
export function Lines({ lines, onChange, unit, sets }: { lines: Line[]; onChange: (l: Line[]) => void; unit: string; sets?: boolean }) {
  const set = (k: number, p: Partial<Line>) => onChange(lines.map((l) => (l.key === k ? { ...l, ...p } : l)));
  return (
    <div className="lines">
      {lines.map((l) => (
        <div className="lineedit" key={l.key}>
          <SkuPicker sets={sets} value={l.sku} onPick={(sku) => set(l.key, { sku })} />
          <input type="number" min={1} inputMode="numeric" placeholder={unit} aria-label={unit} value={l.qty} onChange={(e) => set(l.key, { qty: e.target.value })} />
          <button type="button" className="iconbtn" aria-label="Remove this line" onClick={() => onChange(lines.length > 1 ? lines.filter((x) => x.key !== l.key) : [blank()])}>✕</button>
        </div>
      ))}
      <div><button type="button" className="btn sm" onClick={() => onChange([...lines, blank()])}>Add a line</button></div>
    </div>
  );
}
