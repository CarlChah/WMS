"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { KIND_LABEL, api, fmtT, hrs, num } from "@/lib/api";
import { useAuth } from "@/lib/auth";

/** A short sound and buzz, so a picker does not have to look at the screen. */
function beep(ok = true) {
  try {
    navigator.vibrate?.(ok ? 40 : [80, 60, 80]);
    const C = window.AudioContext || (window as any).webkitAudioContext;
    const c = new C(), o = c.createOscillator(), g = c.createGain();
    o.frequency.value = ok ? 880 : 220;
    g.gain.value = 0.06;
    o.connect(g).connect(c.destination);
    o.start();
    o.stop(c.currentTime + (ok ? 0.08 : 0.3));
    o.onended = () => c.close();
  } catch {}
}
const norm = (s: string) => s.toUpperCase().replace(/[^A-Z0-9]/g, "");

/** Scan or type a code. A hardware scanner types the code and presses Enter, so this box is all it needs. */
function Scan({ expect, label, onOk }: { expect: string[]; label: string; onOk: () => void }) {
  const [v, setV] = useState("");
  const [bad, setBad] = useState("");
  const go = (e: React.FormEvent) => {
    e.preventDefault();
    if (expect.some((x) => norm(x) === norm(v))) { beep(); setBad(""); setV(""); onOk(); }
    else { beep(false); setBad(v); setV(""); }
  };
  return (
    <form onSubmit={go}>
      <label className="field"><span>{label}</span><input type="text" autoComplete="off" autoCapitalize="characters" value={v} onChange={(e) => setV(e.target.value)} placeholder={`Scan or type ${expect[0]}`} style={{ height: 52, fontSize: 18 }} /></label>
      {bad && <div className="note bad" style={{ marginTop: 8 }}>{bad} is not right. Look for {expect[0]}.</div>}
    </form>
  );
}

function Pick({ t, busy, act }: { t: any; busy: boolean; act: (a: string, b?: any) => Promise<any> }) {
  const stops: any[] = t.data.stops;
  const at = stops.findIndex((s) => s.got === undefined);
  const s = stops[at];
  const [q, setQ] = useState<number>(s?.qty ?? 0);
  useEffect(() => setQ(s?.qty ?? 0), [at, s?.qty]);
  if (!s) return (
    <>
      <div className="fcard"><div className="big" style={{ font: "600 30px/1.1 var(--display)" }}>All {stops.length} stops picked</div><p className="ink2">Bring it to {t.kind === "case" ? "wrapping and staging" : "packing"} and confirm.</p></div>
      <div className="fbar"><button className="fbtn go" disabled={busy} onClick={() => act("done")}>Dropped off</button></div>
    </>);
  const ok = () => act("stop", { index: at, qty: q }).then((r) => r && beep(q === s.qty));
  return (
    <>
      <div className="prog">{stops.map((x, i) => <i key={i} className={x.got !== undefined ? "done" : i === at ? "now" : ""} />)}</div>
      <div className="fcard">
        <div className="muted">Stop {at + 1} of {stops.length}</div>
        <div className="loc">{s.loc}</div>
        <div style={{ fontSize: 19, margin: "8px 0 2px" }}>{s.name}</div>
        <div className="muted mono small">{s.sku}</div>
        <div className="step" style={{ margin: "16px 0 6px" }}><button aria-label="One less" onClick={() => setQ(Math.max(0, q - 1))}>−</button><div><div className="qty">{num(q)}</div><div className="muted small">{q < s.qty ? `${num(s.qty - q)} missing` : s.tote && stops.some((x) => x.tote !== s.tote) ? <>into <b style={{ color: "var(--ink)", fontSize: 18 }}>tote {s.tote}</b></> : `for ${s.order}`}</div></div><button aria-label="One more" onClick={() => setQ(Math.min(s.qty, q + 1))}>+</button></div>
      </div>
      <div className="fcard"><Scan key={at} expect={[s.loc, s.sku]} label="Scan the location or the product" onOk={ok} /></div>
      {stops[at + 1] && <div className="muted small center">Then {stops[at + 1].loc}, {stops[at + 1].qty} × {stops[at + 1].name}</div>}
      <div className="fbar"><button className="fbtn go" disabled={busy} onClick={ok}>{q === 0 ? "Nothing there" : q < s.qty ? `Only ${num(q)} there` : `Picked ${num(q)}`}</button></div>
    </>);
}

function Other({ t, busy, act }: { t: any; busy: boolean; act: (a: string, b?: any) => Promise<any> }) {
  const d = t.data;
  const [got, setGot] = useState<Record<number, string>>({});
  const [off, setOff] = useState<Record<number, { qty?: string; status?: string }>>({});
  if (t.kind === "count") {
    const all = t.expect || [];
    const ready = all.every((x: any) => got[x.stock_id] !== undefined && got[x.stock_id] !== "");
    return (
      <>
        <div className="fcard"><div className="muted">Count what is really here</div><div className="loc">{d.loc}</div></div>
        {all.map((x: any) => <div key={x.stock_id} className="fcard"><div style={{ fontSize: 19 }}>{x.name}</div><div className="muted mono small">{x.sku}{x.lot && ` · lot ${x.lot}`}</div><input type="number" inputMode="numeric" min={0} aria-label={`Quantity of ${x.name}`} style={{ height: 56, fontSize: 26, marginTop: 10 }} value={got[x.stock_id] ?? ""} onChange={(e) => setGot({ ...got, [x.stock_id]: e.target.value })} /></div>)}
        {!all.length && <div className="fcard">The record says this location is empty. If something is there, tell your manager.</div>}
        <div className="fbar"><button className="fbtn go" disabled={busy || !ready} onClick={() => act("done", { counts: Object.fromEntries(Object.entries(got).map(([k, v]) => [k, Number(v)])) })}>That is what is here</button></div>
      </>);
  }
  const word: Record<string, string> = { receive: "All pallets are off", putaway: "Put down", replen: "Refilled", pallet: "At the truck lane", pack: "Packed and labeled", load: "Loaded", move: "Moved" };
  return (
    <>
      {(d.from || d.to) && <div className="fcard">
        {d.from && <><div className="muted">Take from</div><div className="loc" style={{ fontSize: d.to ? 44 : undefined }}>{d.from}</div></>}
        {d.to && <><div className="muted" style={{ marginTop: 10 }}>Bring to</div><div className="loc">{d.to}</div></>}
      </div>}
      {d.name && <div className="fcard"><div style={{ fontSize: 19 }}>{d.name}</div><div className="muted mono small">{d.sku}{d.lpn && ` · pallet ${d.lpn}`}</div>{d.qty > 0 && <div className="qty" style={{ marginTop: 8 }}>{num(d.qty)}</div>}{d.swap && <div className="note" style={{ marginTop: 8 }}>The two products trade places.</div>}{d.cross && <div className="note good" style={{ marginTop: 8 }}>An order waits for this pallet. It goes straight there.</div>}</div>}
      {t.kind === "receive" && <div className="fcard"><div className="muted">Door {typeof d.door === "string" ? d.door : ""} {d.number}</div>{(d.pallets || []).map((p: any, i: number) => { const x = off[i]; return <div key={i} style={{ padding: "9px 0", borderBottom: "1px solid var(--line)" }}>
        <div className="row between"><button className="linklike" style={{ textDecoration: "none", color: "inherit" }} aria-expanded={!!x} onClick={() => setOff(x ? Object.fromEntries(Object.entries(off).filter(([k]) => Number(k) !== i)) : { ...off, [i]: {} })}>{p.name}<div className="muted mono tiny">{p.sku}{p.lot && ` · lot ${p.lot}`} · <span style={{ textDecoration: "underline" }}>{x ? "as announced" : "not right?"}</span></div></button><b className="mono">{num(p.qty)}</b></div>
        {x && <div className="row" style={{ marginTop: 8 }}><input type="number" inputMode="numeric" min={0} aria-label={`How many ${p.name} came off`} style={{ height: 48, fontSize: 20, width: 120 }} value={x.qty ?? String(p.qty)} onChange={(e) => setOff({ ...off, [i]: { ...x, qty: e.target.value } })} />
          <button className={"pill" + (x.status ? " on" : "")} style={{ height: 48 }} aria-pressed={!!x.status} onClick={() => setOff({ ...off, [i]: { ...x, status: x.status ? "" : "damaged" } })}>Damaged</button></div>}</div>; })}</div>}
      {t.kind === "pack" && (t.orders_ || []).map((o: any) => <div key={o.id} className="fcard"><b>{o.number}</b><div className="muted small">{o.ship_to}</div>{o.boxes.length > 0 && <div className="note good" style={{ margin: "10px 0" }}>Use: {o.boxes.join(", ")}</div>}{o.kits.map((k: any) => <div key={k.code} className="note" style={{ margin: "10px 0" }}><b>Put together {num(k.qty)} × {k.name}</b>{k.parts.map((p: any) => <div key={p.sku}>{p.qty} {p.name} in each</div>)}</div>)}{o.items.map((i: any) => <div key={i.sku} className="row between" style={{ padding: "7px 0" }}><span>{i.name}</span><b className="mono">{i.qty}</b></div>)}</div>)}
      {t.kind === "load" && <div className="fcard">{t.truck && <><div className="muted">Bring to {t.truck.door ? "door" : "the truck"}</div><div className="loc">{t.truck.door || t.truck.route}</div><div className="muted" style={{ margin: "6px 0 14px" }}>{t.truck.route}, leaves {fmtT(t.truck.leaves, "time")}</div></>}<div style={{ fontSize: 19 }}>{t.what}</div>{t.truck && <div className="muted small">{t.truck.customer}</div>}</div>}
      {d.to && t.kind !== "load" && <div className="fcard"><Scan key={t.id} expect={[d.to]} label="Scan the location to confirm" onOk={() => act("done")} /></div>}
      <div className="fbar"><button className="fbtn go" disabled={busy} onClick={() => act("done", t.kind === "receive" ? { pallets: d.pallets.map((p: any, i: number) => ({ qty: Number(off[i]?.qty ?? p.qty), status: off[i]?.status || "" })) } : {})}>{t.kind === "receive" && Object.keys(off).length ? "Off, with these differences" : word[t.kind] || "Done"}</button></div>
    </>);
}

/** Something is wrong at a location: have it counted, or tell the office. */
function Report({ busy, act, at }: { busy: boolean; act: (a: string, b?: any) => Promise<any>; at: string }) {
  const [open, setOpen] = useState(false);
  const [loc, setLoc] = useState("");
  const [note, setNote] = useState("");
  const [said, setSaid] = useState("");
  const send = async (what: string) => { if (await act("report", { loc, note, what })) { setSaid(what === "count" ? `${loc} will be counted soon. Thank you.` : "The office sees it now. Thank you."); setOpen(false); setNote(""); beep(true); } };
  if (!open) return <div style={{ marginTop: 16 }}>{said && <div className="note good" style={{ marginBottom: 8 }}>{said}</div>}<button className="pill" style={{ height: 44 }} onClick={() => { setLoc(at); setSaid(""); setOpen(true); }}>Something wrong at a location?</button></div>;
  const big = { height: 48, fontSize: 18, width: "100%" };
  return (
    <div className="fcard" style={{ marginTop: 16, display: "grid", gap: 10 }}>
      <label className="field"><span>Location, scanned or typed</span><input type="text" style={big} value={loc} autoCapitalize="characters" onChange={(e) => setLoc(e.target.value.toUpperCase())} /></label>
      <label className="field"><span>What is wrong</span><input type="text" style={big} maxLength={200} placeholder="Empty, wrong product, damaged rack" value={note} onChange={(e) => setNote(e.target.value)} /></label>
      <div className="row wrap"><button className="pill" style={{ height: 48 }} disabled={busy || !loc} onClick={() => send("count")}>The stock is not right</button><button className="pill" style={{ height: 48 }} disabled={busy || !loc || !note} onClick={() => send("office")}>Tell the office</button><button className="pill" style={{ height: 48 }} onClick={() => setOpen(false)}>Cancel</button></div>
    </div>);
}

/** One person's screen: one task at a time, big enough to read at arm's length. */
export default function Floor() {
  const { me, signOut } = useAuth();
  const [s, setS] = useState<any>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [who, setWho] = useState("");
  const working = useRef(false);
  useEffect(() => setWho(new URLSearchParams(window.location.search).get("worker") || ""), []);
  const qs = me?.user.role !== "associate" && who ? `?worker_id=${who}` : "";
  const load = useCallback(() => {
    if (working.current) return;
    api("/api/floor/me" + qs).then((r) => { if (!working.current) { setS(r); setErr(""); } }).catch((e) => setErr(e.message === "Failed to fetch" ? "No connection. Your work is kept, trying again." : e.message));
  }, [qs]);
  useEffect(() => {
    if (!me) return;
    load();
    const id = setInterval(load, 3000);
    return () => clearInterval(id);
  }, [me, load]);
  const act = async (a: string, body?: any) => {
    setBusy(true);
    working.current = true;
    try {
      const r = await api(`/api/floor/${a}${qs}`, { body: body ?? {} });
      setS(r);
      setErr("");
      return r;
    } catch (e: any) {
      setErr(e.message === "Failed to fetch" ? "No connection. Try again." : e.message);
      beep(false);
      return null;
    } finally {
      working.current = false;
      setBusy(false);
    }
  };
  if (me === undefined) return <div className="gatewait">Loading</div>;
  if (me === null) return <div className="floor"><div className="fcard"><h2>You are signed out</h2><p className="ink2">Ask your manager for a new link, or sign in.</p><a className="fbtn go" style={{ display: "grid", placeItems: "center", textDecoration: "none" }} href="/signin">Sign in</a></div></div>;
  if (!s) return <div className="floor">{err ? <div className="note bad">{err}</div> : <div className="empty">Loading your work</div>}</div>;
  const t = s.task, w = s.worker;
  return (
    <div className="floor">
      <div className="fhead"><div className="grow"><b>{w.name}</b><div className="muted small mono">{fmtT(s.now, "time")} · until {fmtT(w.end, "time")}</div></div>
        {w.manual ? <button className="pill" disabled={busy} onClick={() => window.confirm(s.live ? "Sign off? The task you have goes back on the list." : "Stop confirming work on this phone? The task under way finishes by itself.") && act("signout")}>Sign off</button> : me.user.role === "associate" && <button className="pill" onClick={signOut}>Close</button>}</div>
      {err && <div className="note bad" style={{ marginBottom: 12 }} role="alert">{err}</div>}
      {!s.running && <div className="note warn" style={{ marginBottom: 12 }}>The warehouse clock is paused. New work arrives when it runs.</div>}
      {!w.manual ? (
        <>
          <div className="fcard"><h2>Ready to work?</h2><p className="ink2">Take over {w.name.split(" ")[0]}&apos;s work on this phone. You get one task at a time, already in the best order, and confirm each step here.</p>{t && <p className="muted">Under way: {KIND_LABEL[t.kind]}, {t.what}.</p>}</div>
          <div className="fbar"><button className="fbtn go" disabled={busy} onClick={() => act("signin")}>Start working</button></div>
        </>
      ) : t ? (
        <>
          <div className="row between" style={{ marginBottom: 8 }}><h2>{KIND_LABEL[t.kind]}</h2><button className="pill sm" disabled={busy} onClick={() => { const r = window.prompt("Why can't you do this now?", "Aisle blocked"); if (r) act("skip", { reason: r }); }}>Can&apos;t do it</button></div>
          {t.data.stops ? <Pick key={t.id} t={t} busy={busy} act={act} /> : <Other key={t.id} t={t} busy={busy} act={act} />}
        </>
      ) : (
        <>
          <div className="fcard"><h2>{!w.on ? "Your shift is not on right now" : w.break ? "Break time" : s.next.length ? "Ready for the next one" : "Nothing waiting right now"}</h2><p className="ink2">{s.next.length ? `Next: ${KIND_LABEL[s.next[0].kind]}, ${s.next[0].what}. About ${hrs(s.next[0].std_s / 60)}.` : "New work shows up here by itself."}</p></div>
          <div className="fbar"><button className="fbtn go" disabled={busy || !w.on} onClick={() => act("next")}>Give me the next task</button></div>
        </>
      )}
      {w.manual && <Report busy={busy} act={act} at={t?.data.stops?.find((x: any) => x.got === undefined)?.loc || t?.data.from || t?.data.loc || ""} />}
      <div className="row between muted small" style={{ marginTop: 16 }}><span>{num(s.today.tasks)} tasks, {num(s.today.lines)} lines today</span><span>{s.today.perf ? `${s.today.perf}% of standard` : ""}</span><span>{num(s.today.miles, 1)} mi</span></div>
    </div>
  );
}
