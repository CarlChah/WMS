"use client";
import { useState } from "react";
import { Chip, Loading } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useLive } from "@/lib/live";

const ROLE: Record<string, string> = { owner: "Owner", manager: "Manager", associate: "Associate" };
const when = (s?: string | null) => (s ? new Date(s + "Z").toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "never");

function LinkBox({ path, note, qr }: { path: string; note: string; qr?: string }) {
  const [copied, setCopied] = useState(false);
  const url = typeof window === "undefined" ? path : window.location.origin + path;
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {}
  };
  return (
    <div style={{ display: "grid", gap: 6 }}>
      <div className="linkbox"><code>{url}</code><button className="btn sm" onClick={copy}>{copied ? "Copied" : "Copy"}</button><a className="btn sm" href={path} target="_blank" rel="noreferrer">Open</a></div>
      {qr && <img src={qr} width={180} height={180} alt="QR code for this link" style={{ borderRadius: 8 }} />}
      <div className="muted small">{note}</div>
    </div>
  );
}

export default function Team() {
  const { me } = useAuth();
  const { meta, toast } = useLive();
  const team = useApi<any>("/api/team");
  const [role, setRole] = useState("manager");
  const [ref, setRef] = useState("");
  const [made, setMade] = useState<{ path: string; note: string; qr?: string } | null>(null);
  const [pw, setPw] = useState({ current: "", new: "" });
  const [busy, setBusy] = useState(false);
  if (!team.data) return <div className="page"><Loading error={team.error} /></div>;
  const can = team.data.can_manage;
  const guest = !!me?.company.guest;
  const people: any[] = meta?.workers || [];
  const target = () => (role === "associate" ? { worker_id: Number(ref) } : {});
  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    try {
      await fn();
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy(false);
  };
  const invite = () => run(async () => {
    const r = await api("/api/team/invites", { body: { role, ...target() } });
    setMade({ path: r.path, note: `Send this link to ${r.label || "the person"}. They choose their own password. It works once and expires in 14 days.` });
    team.reload();
  });
  const preview = () => run(async () => {
    const r = await api("/api/team/preview", { body: { role, ...target() } });
    const png = await import("qrcode").then((q) => q.toDataURL(window.location.origin + r.path, { margin: 1, width: 220 })).catch(() => "");
    setMade({ path: r.path, qr: png, note: `Opens the floor screen as ${r.name}, with no password, for 24 hours. Scan it with a phone, or open it here in a new tab. You stay signed in.` });
  });
  const setActive = (u: any, active: boolean) => run(async () => {
    await api(`/api/team/users/${u.id}`, { method: "PATCH", body: { active } });
    team.reload();
  });
  const changePw = (e: React.FormEvent) => {
    e.preventDefault();
    run(async () => {
      await api("/api/auth/password", { body: pw });
      setPw({ current: "", new: "" });
      toast("Password changed. Other browsers were signed out.");
    });
  };
  const needsRef = role !== "manager";
  return (
    <div className="page">
      <div className="pagehead"><div className="grow"><h1>Team and access</h1>
        <p>Who can sign in to {me?.company.name}. Managers and owners see every screen. An associate sees only their own work, on a screen made for a phone or a scanner.</p></div></div>
      {guest && <div className="note warn" style={{ marginBottom: 14 }}>This is a guest demo. Create an account with the button at the top to invite people and keep your work.</div>}
      <div className="grid g2 stack">
        <div className="panel">
          <div className="ph"><h3>People</h3></div>
          <div className="pb tight scroll">
            {team.data.users.length === 0 ? <div className="empty">Nobody has an account here yet.</div> :
              <table>
                <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Last sign-in</th><th /></tr></thead>
                <tbody>{team.data.users.map((u: any) => (
                  <tr key={u.id}>
                    <td>{u.name}{u.id === team.data.you && <span className="muted"> (you)</span>}</td>
                    <td className="mono small">{u.email}</td>
                    <td><Chip label={ROLE[u.role] || u.role} tone={u.role === "owner" ? "acc" : ""} />{!u.active && <> <Chip label="Switched off" tone="bad" /></>}</td>
                    <td className="small">{when(u.last_login)}</td>
                    <td className="right">{can && u.id !== team.data.you && <button className="btn sm" disabled={busy} onClick={() => setActive(u, !u.active)}>{u.active ? "Switch off" : "Switch on"}</button>}</td>
                  </tr>))}</tbody>
              </table>}
          </div>
        </div>
        <div className="panel">
          <div className="ph"><h3>Give someone access</h3></div>
          <div className="pb" style={{ display: "grid", gap: 12 }}>
            <div className="row wrap" style={{ alignItems: "flex-end" }}>
              <label className="field" style={{ flex: "1 1 150px" }}><span>They are a</span>
                <select value={role} onChange={(e) => { setRole(e.target.value); setRef(""); setMade(null); }}>
                  <option value="manager">Manager</option><option value="associate">Associate on the floor</option>
                </select></label>
              {needsRef && <label className="field" style={{ flex: "2 1 220px" }}><span>Which person</span>
                <select value={ref} onChange={(e) => { setRef(e.target.value); setMade(null); }}>
                  <option value="">Choose</option>
                  {people.map((x: any) => <option key={x.id} value={x.id}>{x.name}</option>)}
                </select></label>}
            </div>
            <div className="row wrap">
              <button className="btn primary" disabled={busy || !can || (needsRef && !ref)} onClick={invite} title={can ? "" : "Only the account owner can invite people"}>Make an invite link</button>
              {needsRef && <button className="btn" disabled={busy || !ref} onClick={preview}>Open their floor screen</button>}
            </div>
            {!can && !guest && <div className="muted small">Only the account owner can invite people. You can still open floor screens.</div>}
            {made && <LinkBox {...made} />}
            {team.data.invites.length > 0 && <div>
              <div className="eyebrow" style={{ marginBottom: 6 }}>Invites not used yet</div>
              <table><tbody>{team.data.invites.map((i: any) => (
                <tr key={i.id}><td>{ROLE[i.role]}</td><td>{i.label}</td><td className="small muted">expires {when(i.expires)}</td>
                  <td className="right">{can && <button className="btn sm" disabled={busy} onClick={() => run(async () => { await api(`/api/team/invites/${i.id}`, { method: "DELETE" }); team.reload(); })}>Cancel</button>}</td></tr>))}</tbody></table>
            </div>}
          </div>
        </div>
        {me?.user.email && <div className="panel">
          <div className="ph"><h3>Your password</h3></div>
          <form className="pb" style={{ display: "grid", gap: 12, maxWidth: 380 }} onSubmit={changePw}>
            <label className="field"><span>Current password</span><input type="password" autoComplete="current-password" required value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} /></label>
            <label className="field"><span>New password</span><input type="password" autoComplete="new-password" required minLength={10} value={pw.new} onChange={(e) => setPw({ ...pw, new: e.target.value })} /></label>
            <div><button className="btn" disabled={busy}>Change password</button></div>
          </form>
        </div>}
      </div>
    </div>
  );
}
