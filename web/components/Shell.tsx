"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { api, fmtT } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useLive } from "@/lib/live";
import JumpTo from "./JumpTo";
import TopNav, { useDismiss } from "./TopNav";

const SPEEDS = [1, 10, 60, 300, 1200];
/** The switches behind "Run settings": setting key, name, and what it does in plain words. */
const SWITCHES: [string, string, string][] = [
  ["autopilot", "Autopilot", "Rush, delay and count decisions with a clear answer are made without asking. Off, they wait for you as alerts."],
  ["auto_replan", "Re-plan by itself", "A new order, a late truck or a missing person changes the plan at once. Off, you press Plan again."],
  ["surprises", "Surprises", "Trucks run late, stock is missing and people call in sick, like on a real day."],
  ["sample_feed", "Sample orders", "New orders and deliveries keep arriving by themselves."],
];

export default function Shell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const { me, signOut } = useAuth();
  const { sim, connected, control, setSetting, openAlerts, refresh, toast, meta, bump } = useLive();
  const own = meta?.source === "upload"; // a company's uploaded data is loaded, not the sample
  const real = !!sim?.live; // on the wall clock, with people confirming their own work
  const [busy, setBusy] = useState(false);
  const [searching, setSearching] = useState(false);
  const [setup, setSetup] = useState(false);
  const setupRef = useDismiss(setup, () => setSetup(false));
  // Ctrl or Cmd + K opens search from anywhere; so does "/" when the cursor is not in a box.
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target as HTMLElement)?.tagName || "");
      if ((e.key.toLowerCase() === "k" && (e.metaKey || e.ctrlKey)) || (e.key === "/" && !typing && !e.metaKey && !e.ctrlKey && !e.altKey)) {
        e.preventDefault();
        setSearching(true);
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  const reset = async () => {
    if (!window.confirm(`Restart ${meta?.company || "the warehouse"} from its first morning? Everything that happened since is cleared. Your account, team and uploaded data stay.`)) return;
    setBusy(true);
    try {
      await api("/api/sim/reset", { body: {} });
      toast(`${own ? meta.company : "The sample warehouse"} is back at its first morning.`);
      setTimeout(() => window.location.reload(), 600);
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy(false);
  };
  const replan = async () => {
    setBusy(true);
    try {
      const p = await api("/api/plans", { method: "POST" });
      toast(p.changes.length ? `Planned again in ${p.seconds} s. ${p.changes[0].text}` : `Planned again in ${p.seconds} s. The plan was already the best one found.`);
      refresh();
      bump();
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy(false);
  };
  const step = async (minutes: number) => {
    setBusy(true);
    try {
      await api("/api/sim/step", { body: { minutes } });
      refresh();
      bump();
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy(false);
  };
  return (
    <>
      <header className="nav">
        <Link href="/" className="brand" aria-label="Gehirn WMS home">
          <svg width="26" height="26" viewBox="0 0 64 64" aria-hidden="true">
            <rect width="64" height="64" rx="14" fill="#16171a" />
            <path d="M10 27 32 13l22 14v24H10z" fill="none" stroke="#4b92f1" strokeWidth="4.5" strokeLinejoin="round" />
            <g fill="#ecebe8"><rect x="19" y="39" width="11" height="12" rx="1.5" /><rect x="33" y="39" width="11" height="12" rx="1.5" /><rect x="26" y="26" width="11" height="11" rx="1.5" /></g>
          </svg>
          <span>Gehirn <small>WMS</small></span>
        </Link>
        <TopNav guest={!!me?.company.guest} alerts={openAlerts} onSearch={() => setSearching(true)} onSignOut={() => signOut()} />
        <span className="grow" />
        <div className="acct">
          <span className="who" title={me?.user.email || "Guest demo"}>
            <b>{me?.company.guest ? "Guest demo" : me?.company.name}</b>
            <small>{me?.company.guest ? "not saved to an account" : me?.user.name}{meta?.company && meta.company !== me?.company.name ? ` · ${meta.company}` : ""}</small>
          </span>
          {me?.company.guest
            ? <Link href="/signin?mode=create" className="pill sm cta" title="Create an account and keep everything in this demo">Save to an account</Link>
            : <Link href="/team" className="pill sm" aria-current={path === "/team" ? "page" : undefined}>Team</Link>}
          <button className="pill sm signout" onClick={() => signOut()}>{me?.company.guest ? "Leave" : "Sign out"}</button>
        </div>
      </header>
      <div className="simbar" role="region" aria-label={real ? "Clock" : "Simulation clock"}>
        <div className="clock">
          <small>{sim ? real ? "Running for real" : `Day ${sim.day} · warehouse time` : "Connecting"}</small>
          {sim ? fmtT(sim.now, "full") : "··"}
        </div>
        {!real && <><button className={"pill " + (sim?.running ? "" : "cta")} onClick={() => control({ running: !sim?.running })} disabled={!sim}>
          {sim?.running ? "Pause" : "Run"}
        </button>
        <div className="seg" role="group" aria-label="Clock speed">
          {SPEEDS.map((s) => (
            <button key={s} className={sim?.speed === s ? "on" : ""} onClick={() => control({ speed: s })} title={`${s} simulated seconds per real second`}>
              {s}×
            </button>
          ))}
        </div>
        <button className="pill sm" onClick={() => step(60)} disabled={busy || !sim} title="Jump the clock forward one hour">+1 h</button>
        <button className="pill sm" onClick={() => step(240)} disabled={busy || !sim} title="Jump the clock forward four hours">+4 h</button></>}
        <button className="pill sm" onClick={replan} disabled={busy || !sim} title="Look for a better plan with more computing time">Plan again</button>
        <span className="grow" />
        <span className="row small muted" style={{ gap: 6 }}>
          <i className={"dot " + (connected ? "live" : "off")} /> {connected ? "Live" : "Reconnecting"}
        </span>
        <div className="menu" ref={setupRef}>
          <button className="pill sm menutrigger" aria-haspopup="true" aria-expanded={setup} onClick={() => setSetup(!setup)} title="Autopilot, re-planning, surprises, sample orders and restart">
            Run settings
            <span className={"chip " + (sim?.settings?.autopilot !== false ? "acc" : "")}>Autopilot {sim?.settings?.autopilot !== false ? "on" : "off"}</span>
            <svg className="caret" width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><path d="M2 3.5 5 6.5 8 3.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" /></svg>
          </button>
          {setup && (
            <div className="menupanel end runsettings" role="group" aria-label="Run settings">
              {SWITCHES.filter(([key]) => !real || (key !== "surprises" && key !== "sample_feed")).map(([key, label, hint]) => (
                <label key={key} className="switchrow">
                  <input type="checkbox" checked={key === "sample_feed" && own ? !!sim?.settings?.[key] : sim?.settings?.[key] !== false} onChange={(e) => setSetting({ [key]: e.target.checked })} />
                  <span><b>{label}</b><small>{hint}</small></span>
                </label>
              ))}
              {real ? <div className="switchrow"><span><b>Live mode</b><small>Leaving it is done on the Your data screen.</small></span><Link className="pill sm" href="/data">Open</Link></div>
                : <div className="switchrow">
                  <span><b>Start over</b><small>Go back to the first morning. Your account, team and uploaded data stay.</small></span>
                  <button className="pill sm" onClick={reset} disabled={busy}>Restart</button>
                </div>}
            </div>
          )}
        </div>
        {sim?.error && <div className="note bad" style={{ flexBasis: "100%" }}>The clock hit a problem and is retrying: {sim.error}</div>}
      </div>
      <main>{children}</main>
      {searching && <JumpTo guest={!!me?.company.guest} onClose={() => setSearching(false)} />}
    </>
  );
}
