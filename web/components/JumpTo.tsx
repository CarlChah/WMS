"use client";
import { useDialogFocus } from "./ui";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { SKILL_LABEL, STATUS_LABEL, api, fmtT, num } from "@/lib/api";
import { useLive } from "@/lib/live";
import { menuFor } from "@/lib/nav";
import { useDetail } from "./detailctx";

type Hit = { key: string; group: string; title: string; sub: string; go: () => void };
const PER_GROUP = 5;

/** Every word typed must appear somewhere in the text. */
function matcher(q: string) {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  return (text: string) => {
    const t = text.toLowerCase();
    const tight = t.replace(/[-\s]/g, ""); // so "a0116" finds A01-16
    return words.every((w) => t.includes(w) || tight.includes(w));
  };
}

/**
 * One search box for the whole system: type part of a screen name, an order number, a product,
 * a location, a person or a customer, and go straight there.
 */
export default function JumpTo({ guest, onClose }: { guest: boolean; onClose: () => void }) {
  const router = useRouter();
  const { meta } = useLive();
  const { open } = useDetail();
  const [q, setQ] = useState("");
  const [at, setAt] = useState(0);
  const [found, setFound] = useState<{ orders: any[]; skus: any[]; locs: any[] }>({ orders: [], skus: [], locs: [] });
  const list = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const text = q.trim();
    if (text.length < 2) {
      setFound({ orders: [], skus: [], locs: [] });
      return;
    }
    let live = true;
    const t = encodeURIComponent(text);
    const id = setTimeout(() => {
      Promise.all([api(`/api/orders?q=${t}&limit=${PER_GROUP}`).then((r) => r.orders), api(`/api/skus?q=${t}&limit=${PER_GROUP}`), api(`/api/locations?q=${t}&limit=${PER_GROUP}`)])
        .then(([orders, skus, locs]) => live && setFound({ orders, skus, locs })).catch(() => {});
    }, 180);
    return () => {
      live = false;
      clearTimeout(id);
    };
  }, [q]);

  const hits = useMemo<Hit[]>(() => {
    const text = q.trim();
    const m = matcher(text);
    const go = (href: string) => () => router.push(href);
    const out: Hit[] = [];
    for (const g of menuFor(guest))
      for (const i of g.items)
        if (!text || m(`${i.label} ${i.hint} ${i.words || ""} ${g.label}`)) out.push({ key: "s" + i.href, group: "Screens", title: i.label, sub: i.hint, go: go(i.href) });
    if (text.length < 2) return out;
    const screens = out.splice(0, out.length).slice(0, PER_GROUP);
    // people and products first for a word, orders first for a number
    const orders: Hit[] = found.orders.map((o) => ({ key: "o" + o.id, group: "Orders", title: o.number, sub: `${o.customer} · leaves ${fmtT(o.due)} · ${STATUS_LABEL[o.status] || o.status}`, go: () => open("order", o.id) }));
    out.push(...(meta?.workers || []).filter((x: any) => m(x.name)).slice(0, PER_GROUP).map((x: any) => (
      { key: "w" + x.id, group: "People", title: x.name, sub: x.skills.map((s: string) => SKILL_LABEL[s]).join(", "), go: () => open("worker", x.id) })));
    for (const k of found.skus) out.push({ key: "k" + k.id, group: "Products", title: k.code, sub: `${k.name} · ${num(k.on_hand)} on hand`, go: () => open("sku", k.id) });
    for (const l of found.locs) out.push({ key: "l" + l.id, group: "Locations", title: l.code, sub: l.sku ? `${l.sku} ${l.name} · ${num(l.qty)}` : l.blocked ? "Out of use" : "Empty", go: l.sku_id ? () => open("sku", l.sku_id) : go("/storage?tab=locations&q=" + l.code) });
    if (/\d/.test(text)) out.unshift(...orders);
    out.push(...(meta?.customers || []).filter((c: any) => m(`${c.name} ${c.code}`)).slice(0, PER_GROUP).map((c: any) => (
      { key: "c" + c.id, group: "Customers", title: c.name, sub: `Orders on ${c.route}`, go: go("/orders?q=" + encodeURIComponent(c.name)) })));
    if (!/\d/.test(text)) out.push(...orders);
    return [...out, ...screens];
  }, [q, found, meta, guest, router, open]);

  useEffect(() => setAt(0), [q]);
  useEffect(() => {
    list.current?.querySelector<HTMLElement>("[aria-selected=true]")?.scrollIntoView({ block: "nearest" });
  }, [at]);
  const box = useDialogFocus();
  const pick = (h?: Hit) => {
    if (!h) return;
    onClose();
    h.go();
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") onClose();
    else if (e.key === "ArrowDown") { e.preventDefault(); setAt((a) => Math.min(hits.length - 1, a + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setAt((a) => Math.max(0, a - 1)); }
    else if (e.key === "Enter") { e.preventDefault(); pick(hits[at]); }
  };
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <div className="jump" ref={box} tabIndex={-1} role="dialog" aria-modal="true" aria-label="Search" onKeyDown={onKey}>
        <input type="search" autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a screen, order, product, location or person"
          role="combobox" aria-expanded="true" aria-controls="jump-list" aria-activedescendant={hits[at] ? "jump-" + hits[at].key : undefined} />
        <div className="jumplist" id="jump-list" role="listbox" ref={list}>
          {hits.map((h, i) => (
            <div key={h.key}>
              {(i === 0 || hits[i - 1].group !== h.group) && <div className="eyebrow">{h.group}</div>}
              <div id={"jump-" + h.key} role="option" aria-selected={i === at} className="jumphit" onMouseMove={() => setAt(i)} onClick={() => pick(h)}>
                <b>{h.title}</b><small>{h.sub}</small>
              </div>
            </div>
          ))}
          {!hits.length && <div className="empty">Nothing matches &ldquo;{q.trim()}&rdquo;. Try an order number, a product name or a location.</div>}
        </div>
        <div className="jumpfoot"><span><kbd>↑</kbd><kbd>↓</kbd> move</span><span><kbd>Enter</kbd> open</span><span><kbd>Esc</kbd> close</span></div>
      </div>
    </>
  );
}
