"use client";
import { useEffect, useRef, useState } from "react";
import { KIND_COLOR, KIND_LABEL, STATUS_LABEL, api, statusTone, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";
import { useDetail, type DetailKind } from "./detailctx";

/** A warehouse term with its plain-language meaning on hover. */
export function Term({ t, children }: { t: string; children?: React.ReactNode }) {
  const { tip } = useLive();
  const text = tip(t);
  if (!text) return <span>{children || t}</span>;
  return <span className="term" tabIndex={0} data-tip={text}>{children || t}</span>;
}

export function Chip({ s, label, tone }: { s?: string; label?: string; tone?: string }) {
  const tn = tone ?? (s ? statusTone(s) : "");
  return <span className={"chip " + tn}>{label || (s ? STATUS_LABEL[s] || s : "")}</span>;
}

export function Risk({ risk }: { risk: string }) {
  if (risk === "missed") return <span className="chip bad">▲ Missed its truck</span>;
  if (risk === "late") return <span className="chip bad">▲ Late</span>;
  if (risk === "tight") return <span className="chip warn">◆ Tight</span>;
  if (risk === "short") return <span className="chip warn">◆ Short</span>;
  return <span className="chip good">● On time</span>;
}

/** The colored square that stands for a kind of work, the same on every screen. */
export function Kind({ k }: { k: string }) {
  return <span className="nowrap"><i className="kdot" style={{ background: KIND_COLOR[k] }} />{KIND_LABEL[k] || k}</span>;
}

/** A name that opens its details. */
export function Open({ kind, id, children }: { kind: DetailKind; id: number | null | undefined; children: React.ReactNode }) {
  const { open } = useDetail();
  if (!id) return <>{children}</>;
  return <button className="linklike" onClick={(e) => { e.stopPropagation(); open(kind, id); }}>{children}</button>;
}

/** Ask the server to do something, show what came of it, and refresh the screens. */
export function useAct() {
  const { toast, bump, refresh } = useLive();
  const [busy, setBusy] = useState(false);
  const run = async (path: string, body?: any, say?: string | ((r: any) => string), opts?: { method?: string }): Promise<any> => {
    setBusy(true);
    try {
      const r = await api(path, { method: opts?.method || "POST", body: body ?? {} });
      const text = typeof say === "function" ? say(r) : say;
      if (text) toast(text);
      refresh();
      bump();
      return r;
    } catch (e: any) {
      toast(e.message === "Failed to fetch" ? "Cannot reach the server." : e.message, true);
      return null;
    } finally {
      setBusy(false);
    }
  };
  return { run, busy };
}

/** Load a path, again on every change to the plan, and every few seconds while the clock runs. */
export function useLiveApi<T = any>(path: string | null, ms = 5000) {
  const { version, sim } = useLive();
  const r = useApi<T>(path, sim?.running ? ms : 0);
  const first = useRef(true);
  const { reload } = r;
  useEffect(() => {
    if (first.current) first.current = false;
    else reload();
  }, [version, reload]);
  return r;
}

export function Head({ title, children, actions }: { title: string; children: React.ReactNode; actions?: React.ReactNode }) {
  return <div className="pagehead"><div className="grow"><h1>{title}</h1><p>{children}</p></div>{actions && <div className="row wrap">{actions}</div>}</div>;
}

export function Panel({ title, side, children, tight, id }: { title: React.ReactNode; side?: React.ReactNode; children: React.ReactNode; tight?: boolean; id?: string }) {
  return <section className="panel" id={id}><div className="ph"><h3>{title}</h3>{side}</div><div className={"pb" + (tight ? " tight scroll" : "")}>{children}</div></section>;
}

/** The tab in the address, so a tab can be linked to and the Back button works. */
export function useTab(first: string): [string, (t: string) => void] {
  const [tab, set] = useState(first);
  useEffect(() => {
    const t = new URLSearchParams(window.location.search).get("tab");
    if (t) set(t);
  }, []);
  return [tab, (t) => {
    set(t);
    window.history.replaceState(null, "", window.location.pathname + (t === first ? "" : "?tab=" + t));
  }];
}

export function Tile({ label, value, unit, sub, term }: { label: string; value: React.ReactNode; unit?: string; sub?: React.ReactNode; term?: string }) {
  return (
    <div className="tile">
      <div className="eyebrow">{term ? <Term t={term}>{label}</Term> : label}</div>
      <div className="v">{value}{unit && <small>{unit}</small>}</div>
      {sub != null && <div className="s">{sub}</div>}
    </div>
  );
}

/** For a table row or a name that opens something: the mouse and the keyboard (Tab to it, then Enter) do the same. */
export function press(go: () => void) {
  return {
    tabIndex: 0,
    onClick: go,
    onKeyDown: (e: React.KeyboardEvent) => {
      if (e.target !== e.currentTarget || (e.key !== "Enter" && e.key !== " ")) return;
      e.preventDefault();
      go();
    },
  };
}

/** Keeps the keyboard inside a dialog while it is open, and gives the focus back to where it was after. */
export function useDialogFocus() {
  const ref = useRef<any>(null);
  useEffect(() => {
    const box = ref.current as HTMLElement | null, before = document.activeElement as HTMLElement | null;
    if (!box) return;
    if (!box.contains(document.activeElement)) box.focus();
    const trap = (e: KeyboardEvent) => {
      if (e.key !== "Tab") return;
      const all = [...box.querySelectorAll<HTMLElement>("a[href],button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),summary,[tabindex='0']")].filter((x) => x.offsetParent && x.tabIndex >= 0);
      if (!all.length) return e.preventDefault();
      const here = document.activeElement, first = all[0], last = all[all.length - 1];
      if (!box.contains(here)) { e.preventDefault(); first.focus(); }
      else if (e.shiftKey && (here === first || here === box)) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && here === last) { e.preventDefault(); first.focus(); }
    };
    box.addEventListener("keydown", trap);
    return () => { box.removeEventListener("keydown", trap); if (before?.isConnected) before.focus(); };
  }, []);
  return ref;
}

export function Drawer({ title, onClose, children, wide }: { title: React.ReactNode; onClose: () => void; children: React.ReactNode; wide?: boolean }) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
  const box = useDialogFocus();
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : "Details"} ref={box} tabIndex={-1} style={wide ? { width: "min(760px,100vw)" } : undefined}>
        <div className="dh">
          <h2 className="grow">{title}</h2>
          <button className="pill sm" onClick={onClose}>Close</button>
        </div>
        <div className="db">{children}</div>
      </aside>
    </>
  );
}

export function Meter({ pct, tone }: { pct: number; tone?: string }) {
  return <div className={"meter " + (tone || "")}><i style={{ width: Math.max(0, Math.min(100, pct)) + "%" }} /></div>;
}

export function Loading({ error, what }: { error?: string; what?: string }) {
  if (error) return <div className="note bad">{error} {error.includes("reach") && "Start the API (see the README), then reload."}</div>;
  return <div className="empty">Loading{what ? " " + what : ""}</div>;
}

export function Tabs({ tabs, value, onChange }: { tabs: [string, string][]; value: string; onChange: (v: string) => void }) {
  return (
    <div className="tabs" role="tablist">
      {tabs.map(([k, label]) => (
        <button key={k} role="tab" aria-selected={value === k} className={"pill" + (value === k ? " on" : "")} onClick={() => onChange(k)}>{label}</button>
      ))}
    </div>
  );
}
