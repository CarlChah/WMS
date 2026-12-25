"use client";
import Link from "next/link";
import { useRef, useState } from "react";
import { Loading, Tile } from "@/components/ui";
import { api, apiBase, authHeaders, download as downloadFile, fmtT, num, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";

type Problem = { sheet: string; row: number | null; column: string | null; message: string };
type Report = { ok: boolean; errors: Problem[]; notes: string[]; error_count: number; summary: any; loaded?: boolean };

/** Send the chosen file as the request body. The server reads the workbook; nothing is parsed in the browser. */
async function sendFile(path: string, file: File): Promise<Report> {
  const res = await fetch(`${apiBase()}${path}?filename=${encodeURIComponent(file.name)}`, {
    method: "POST", body: file, headers: { "Content-Type": "application/octet-stream", ...authHeaders() }, cache: "no-store",
  });
  if (!res.ok) {
    let msg = `The server answered ${res.status}.`;
    try { const j = await res.json(); if (typeof j?.detail === "string") msg = j.detail; } catch {}
    throw new Error(msg);
  }
  return res.json();
}

function Problems({ rows, total }: { rows: Problem[]; total: number }) {
  return (
    <div className="scroll" style={{ maxHeight: 360 }}>
      <table style={{ minWidth: 560 }}>
        <thead><tr><th style={{ width: 110 }}>Sheet</th><th style={{ width: 60 }} className="num">Row</th><th style={{ width: 130 }}>Column</th><th>Problem</th></tr></thead>
        <tbody>
          {rows.map((p, i) => (
            <tr key={i}><td className="mono">{p.sheet}</td><td className="num mono">{p.row ?? ""}</td><td className="mono">{p.column ?? ""}</td>
              <td style={{ color: "var(--bad2)", whiteSpace: "normal" }}>{p.message}</td></tr>
          ))}
          {total > rows.length && <tr><td colSpan={4} className="muted">And {num(total - rows.length)} more. Fix these first and check the file again.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

function Counts({ s }: { s: any }) {
  return (
    <div className="grid g6">
      <Tile label="Products" value={num(s.products)} />
      <Tile label="Orders" value={num(s.orders)} sub={s.lines ? `${num(s.lines)} lines` : undefined} />
      <Tile label="Customers" value={num(s.customers)} />
      <Tile label="Locations" value={num(s.locations)} />
      <Tile label="Stock records" value={num(s.stock)} />
      <Tile label="People" value={num(s.people)} sub={s.start ? `from ${fmtT(s.start, "day")}` : undefined} />
    </div>
  );
}

export default function Data() {
  const { data, error, reload } = useApi<any>("/api/data");
  const format = useApi<any[]>("/api/data/format");
  const { toast } = useLive();
  const [file, setFile] = useState<File | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [busy, setBusy] = useState("");
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const choose = async (f: File | null | undefined) => {
    if (!f) return;
    setFile(f);
    setReport(null);
    setBusy("check");
    try {
      setReport(await sendFile("/api/data/check", f));
    } catch (e: any) {
      toast(e.message === "Failed to fetch" ? "Cannot reach the server." : e.message, true);
      setFile(null);
    }
    setBusy("");
    if (input.current) input.current.value = "";
  };
  const load = async () => {
    if (!file || !report?.ok) return;
    if (!window.confirm(`Load ${report.summary.company} in place of ${data.company}? The current run is cleared. The sample warehouse stays one click away.`)) return;
    setBusy("load");
    try {
      const r = await sendFile("/api/data/upload", file);
      setReport(r);
      if (r.loaded) {
        toast(`${r.summary.company} is loaded. Press Run to start its first morning.`);
        setTimeout(() => { window.location.href = "/"; }, 900);
        return;
      }
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy("");
  };
  const switchTo = async (source: "sample" | "upload", name: string) => {
    if (!window.confirm(`Load ${name} from its first morning? The current run is cleared.`)) return;
    setBusy(source);
    try {
      await api("/api/data/activate", { body: { source } });
      toast(`${name} is loaded.`);
      setTimeout(() => { window.location.href = "/"; }, 700);
      return;
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy("");
  };
  const live = async (on: boolean) => {
    if (!window.confirm(on
      ? `Start ${data.company} for real, now? It starts again from your saved workbook with every order open. Orders and changes you made while practicing are not carried over.`
      : "Leave live mode? The orders, tasks and stock changes recorded since you went live are erased. Download them first under Reports if you need them.")) return;
    setBusy("live");
    try {
      await api("/api/data/live", { body: { on, tz: Intl.DateTimeFormat().resolvedOptions().timeZone } });
      toast(on ? "You are live. Open the floor screen for your people." : "Back to practice.");
      setTimeout(() => { window.location.href = on ? "/team" : "/"; }, 900);
      return;
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy("");
  };
  const download = (path: string) => { downloadFile(path, path.split("/").pop() || "download.xlsx").catch((e) => toast(e.message, true)); };

  if (!data) return <div className="page"><Loading error={error} /></div>;
  const up = data.upload;
  return (
    <div className="page">
      <div className="pagehead">
        <div className="grow">
          <h1>Your data</h1>
          <p>Run the system on your own warehouse instead of the sample. Fill in one Excel file and the planner, the map and every report work from it. The sample is never lost.</p>
        </div>
      </div>

      <div className="panel" style={{ marginBottom: 14 }}>
        <div className="ph">
          <h3>Loaded now: {data.company}</h3>
          <span className={"chip " + (data.source === "upload" ? "acc" : "")}>{data.live ? "running for real" : data.source === "upload" ? "uploaded data" : "sample warehouse"}</span>
        </div>
        <div className="pb">
          <Counts s={data.loaded} />
          <div className="row wrap" style={{ marginTop: 14 }}>
            {data.source === "upload" && !data.live && <button className="pill" disabled={!!busy} onClick={() => switchTo("sample", data.sample_company)}>Load the sample warehouse</button>}
            {data.source === "sample" && up && <button className="pill" disabled={!!busy} onClick={() => switchTo("upload", up.company)}>Load {up.company}</button>}
            <span className="small muted">
              {up ? `Saved upload: ${up.company}${up.filename ? ` (${up.filename})` : ""}. Switching starts the chosen one from its first morning.` : "No upload is saved yet."}
            </span>
          </div>
        </div>
      </div>

      {data.source === "upload" && <div className="panel" style={{ marginBottom: 14 }}>
        <div className="ph"><h3>{data.live ? "You are live" : "Ready to run it for real?"}</h3>{data.live && <span className="chip good">since {fmtT(data.loaded.start)}</span>}</div>
        <div className="pb">
          {data.live ? <p className="ink2">The clock is the real one ({data.live.tz.replace("_", " ")}). Work goes to people who have the floor screen open, and the office can confirm the rest on the Tasks screen. A truck has arrived or left when somebody says so. Loading another workbook is switched off so nothing is erased by mistake.</p>
            : <>
              <p className="ink2">Until now the clock is simulated and people do their tasks by themselves, which is right for trying things out. In live mode:</p>
              <ul className="ink2" style={{ paddingLeft: 20, marginTop: 0 }}>
                <li>the clock is the real one, and nothing is made up;</li>
                <li>each person opens the floor screen on a phone, gets one task at a time and confirms it;</li>
                <li>work done from paper is confirmed by the office on the Tasks screen;</li>
                <li>a truck has arrived or left when somebody says so.</li>
              </ul></>}
          <div className="row wrap">{data.live ? <><Link className="pill cta" href="/team">Give people their screen</Link><button className="pill" disabled={!!busy} onClick={() => live(false)}>Leave live mode</button></>
            : <button className="pill cta" disabled={!!busy} onClick={() => live(true)}>{busy === "live" ? "Starting" : "Go live now"}</button>}</div>
        </div>
      </div>}

      {!data.live && <><div className="grid steps" style={{ alignItems: "start", marginBottom: 14 }}>
        <div className="panel">
          <div className="ph"><h3>1. Get the workbook</h3></div>
          <div className="pb">
            <p className="ink2">The template has one sheet for each kind of data and a small example already filled in. It loads as it is, so you can try an upload before typing anything.</p>
            <div className="row wrap">
              <button className="pill cta" onClick={() => download("/api/data/template.xlsx")}>Download the template</button>
              <button className="pill" onClick={() => download("/api/data/sample.xlsx")}>Download the full sample as a workbook</button>
            </div>
            <p className="small muted" style={{ margin: "12px 0 0" }}>
              Only two sheets are needed: Products and Orders. Leave the others empty and the system builds racks that fit your products, puts stock in them, and staffs the shifts.
              Add your own locations, stock, people, trucks and rules when you have them. The names of columns are recognized in many spellings, so an export from another system often works with little change.
            </p>
          </div>
        </div>
        <div className="panel">
          <div className="ph"><h3>2. Check your file</h3>{file && <span className="chip mono">{file.name}</span>}</div>
          <div className="pb">
            <div
              className="dropzone" data-over={over || undefined} role="button" tabIndex={0} aria-label="Choose an Excel workbook to check"
              onClick={() => input.current?.click()} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
              onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
              onDrop={(e) => { e.preventDefault(); setOver(false); choose(e.dataTransfer.files?.[0]); }}
            >
              <b>{busy === "check" ? "Checking the workbook" : "Drop an .xlsx file here, or click to choose one"}</b>
              <span className="small muted">Up to {data.limits.megabytes} MB, {num(data.limits.Products)} products and {num(data.limits.Orders)} orders. Checking saves nothing.</span>
            </div>
            <input ref={input} type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" hidden onChange={(e) => choose(e.target.files?.[0])} />
          </div>
        </div>
      </div>

      {report && (
        <div className="panel" style={{ marginBottom: 14 }}>
          <div className="ph">
            <h3>3. {report.ok ? `Ready to load: ${report.summary.company}` : "Fix these and check again"}</h3>
            {report.ok ? <span className="chip good">no problems</span> : <span className="chip bad">{num(report.error_count)} problem{report.error_count === 1 ? "" : "s"}</span>}
          </div>
          <div className="pb">
            {report.ok && report.summary && <Counts s={report.summary} />}
            {report.ok && report.notes.map((n, i) => <div key={i} className="note" style={{ marginTop: 10 }}>{n}</div>)}
            {!report.ok && <div className="note bad" style={{ marginBottom: 10 }}>Nothing was loaded. Each line below names the sheet, the Excel row and the column to fix.</div>}
            {report.errors.length > 0 && <Problems rows={report.errors} total={report.error_count} />}
            {report.ok && (
              <div className="row wrap" style={{ marginTop: 14 }}>
                <button className="pill cta" disabled={!!busy} onClick={load}>{busy === "load" ? "Loading" : `Load ${report.summary.company}`}</button>
                <span className="small muted">Takes the place of {data.company} on every screen. The file is kept, so Restart brings it back.</span>
              </div>
            )}
          </div>
        </div>
      )}

      </>}
      <div className="panel">
        <div className="ph"><h3>What goes in the workbook</h3><span className="small muted">the same list is on the template&apos;s first sheet</span></div>
        <div className="pb">
          {!format.data ? <Loading error={format.error} /> : format.data.map((s) => (
            <details key={s.sheet} className="fmt">
              <summary><b className="mono">{s.sheet}</b> <span className={"chip " + (s.needed ? "acc" : "")}>{s.needed ? "needed" : "optional"}</span> <span className="ink2">{s.help}</span></summary>
              <div className="scroll"><table>
                <thead><tr><th style={{ width: 150 }}>Column</th><th style={{ width: 90 }}>Needed</th><th style={{ width: 200 }}>Example</th><th>What it means</th></tr></thead>
                <tbody>{s.columns.map((c: any) => (
                  <tr key={c.name}><td className="mono">{c.name}</td><td>{c.needed ? <span className="chip acc">needed</span> : <span className="muted">optional</span>}</td>
                    <td className="small mono">{c.choices.length ? c.choices.join(", ") : c.example}</td>
                    <td className="small ink2" style={{ whiteSpace: "normal" }}>{c.help}</td></tr>
                ))}</tbody>
              </table></div>
            </details>
          ))}
        </div>
      </div>
    </div>
  );
}
