"use client";
import Link from "next/link";
import { useRef, useState } from "react";
import { Loading, Tile } from "@/components/ui";
import { api, download as downloadFile, fmtT, num, sendFile, useApi } from "@/lib/api";
import { useLive } from "@/lib/live";

type Problem = { sheet: string; row: number | null; column: string | null; message: string };
type Table = { label: string; sheet: string; sure: boolean; head: string[]; at: Record<string, number>; sample: string[][] };
type Match = Record<string, { sheet: string; at?: Record<string, number> }>;
type Report = { tables?: Table[];  ok: boolean; errors: Problem[]; notes: string[]; error_count: number; summary: any; loaded?: boolean };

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

/** How every sheet or file was understood, to correct with a click: which table it is and what each column means. */
function Columns({ tables, format, busy, onChange }: { tables: Table[]; format: any[]; busy: boolean; onChange: (label: string, m: Match[string]) => void }) {
  return (
    <div style={{ display: "grid", gap: 18 }}>
      {tables.map((t) => {
        const cols: any[] = format.find((s) => s.sheet === t.sheet)?.columns || [];
        const by = Object.fromEntries(Object.entries(t.at).map(([k, i]) => [i, k]));
        const miss = cols.filter((c) => c.needed && !(c.key in t.at));
        const pick = (i: number, k: string) => {
          const at = Object.fromEntries(Object.entries(t.at).filter(([key, at]) => key !== k && at !== i));
          onChange(t.label, { sheet: t.sheet, at: k ? { ...at, [k]: i } : at });
        };
        return (
          <div key={t.label}>
            <div className="row wrap" style={{ marginBottom: 8 }}>
              <b>{t.label}</b><span className="muted small">is read as</span>
              <select className="pillsel" aria-label={`What ${t.label} is`} value={t.sheet} disabled={busy} onChange={(e) => onChange(t.label, { sheet: e.target.value })}>
                <option value="">Not used</option>{format.map((s) => <option key={s.sheet}>{s.sheet}</option>)}</select>
              {miss.length > 0 && <span className="chip bad">missing: {miss.map((c) => c.name).join(", ")}</span>}
            </div>
            {t.sheet && <div className="scroll"><table>
              <thead><tr>{t.head.map((h, i) => <th key={i} style={{ minWidth: 150, textTransform: "none", letterSpacing: 0 }}>{h || "(no heading)"}<br />
                <select className="pillsel" style={{ marginTop: 5, width: "100%" }} aria-label={`What ${h} means`} value={by[i] || ""} disabled={busy} onChange={(e) => pick(i, e.target.value)}>
                  <option value="">Not used</option>{cols.map((c) => <option key={c.key} value={c.key}>{c.name}</option>)}</select></th>)}</tr></thead>
              <tbody>{t.sample.map((r, n) => <tr key={n}>{t.head.map((_, i) => <td key={i} className={"small mono" + (i in by ? "" : " muted")}>{r[i]}</td>)}</tr>)}</tbody>
            </table></div>}
          </div>);
      })}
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
  const [files, setFiles] = useState<File[]>([]);
  const [match, setMatch] = useState<Match>({});
  const [report, setReport] = useState<Report | null>(null);
  const [busy, setBusy] = useState("");
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const send = (to: "check" | "upload", fs: File[], m: Match) => {
    const q = new URLSearchParams({ filename: fs.map((f) => f.name).join(", ").slice(0, 200) });
    if (fs.length > 1) q.set("parts", JSON.stringify(fs.map((f) => ({ name: f.name, size: f.size }))));
    if (Object.keys(m).length) q.set("match", JSON.stringify(m));
    return sendFile(`/api/data/${to}?${q}`, fs.length > 1 ? new Blob(fs) : fs[0]);
  };
  const choose = async (list: File[], m: Match = {}) => {
    if (!list.length) return;
    setFiles(list);
    setMatch(m);
    if (!Object.keys(m).length) setReport(null);
    setBusy("check");
    try {
      setReport(await send("check", list, m));
    } catch (e: any) {
      toast(e.message === "Failed to fetch" ? "Cannot reach the server." : e.message, true);
      if (!Object.keys(m).length) setFiles([]);
    }
    setBusy("");
    if (input.current) input.current.value = "";
  };
  const load = async () => {
    if (!files.length || !report?.ok) return;
    if (!window.confirm(`Load ${report.summary.company} in place of ${data.company}? The current run is cleared. The sample warehouse stays one click away.`)) return;
    setBusy("load");
    try {
      const r = await send("upload", files, match);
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
      : "Leave live mode? The orders, tasks and stock changes recorded since you went live are erased, invoices included. Download them first under Reports if you need them.")) return;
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
          <p>Run the system on your own warehouse instead of the sample. Drop in the exports you already have, or fill in one Excel file, and the planner, the map and every report work from it. The sample is never lost.</p>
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
          {data.live ? <p className="ink2">The clock is the real one ({data.live.tz.replace("_", " ")}). Work goes to people who have the floor screen open, and the office can confirm the rest on the Tasks screen. A truck has arrived or left when somebody says so. Loading another workbook is switched off so nothing is erased by mistake; more orders come in on the Orders screen, from a file or by hand.</p>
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
          <div className="ph"><h3>Check your files</h3>{files.length > 0 && <span className="chip mono">{files.length > 1 ? `${files.length} files` : files[0].name}</span>}</div>
          <div className="pb">
            <div
              className="dropzone" data-over={over || undefined} role="button" tabIndex={0} aria-label="Choose files to check"
              onClick={() => input.current?.click()} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
              onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
              onDrop={(e) => { e.preventDefault(); setOver(false); choose([...e.dataTransfer.files]); }}
            >
              <b>{busy === "check" ? "Checking" : "Drop Excel or CSV files here, or click to choose them"}</b>
              <span className="small muted">Up to {data.limits.megabytes} MB, {num(data.limits.Products)} products and {num(data.limits.Orders)} orders. Checking saves nothing.</span>
              <span className="small muted">For example the product list and the order lines from your shop, ERP or accounting program, as they are.</span>
            </div>
            <input ref={input} type="file" multiple accept=".xlsx,.csv,.txt,.tsv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" hidden onChange={(e) => choose([...(e.target.files || [])])} />
          </div>
        </div>
        <div className="panel">
          <div className="ph"><h3>No export? Start from the template</h3></div>
          <div className="pb">
            <p className="ink2">The template has one sheet for each kind of data and a small example already filled in. It loads as it is, so you can try an upload before typing anything.</p>
            <div className="row wrap">
              <button className="pill cta" onClick={() => download("/api/data/template.xlsx")}>Download the template</button>
              <button className="pill" onClick={() => download("/api/data/sample.xlsx")}>Download the full sample as a workbook</button>
            </div>
            <p className="small muted" style={{ margin: "12px 0 0" }}>
              Only orders are needed. Everything left out is filled in with something sensible: racks that fit your products, stock to put in them, a crew for the shifts.
              Add your own products, locations, stock, people, trucks and rules when you have them.
            </p>
          </div>
        </div>
      </div>

      {report && (
        <div className="panel" style={{ marginBottom: 14 }}>
          <div className="ph">
            <h3>{report.ok ? `Ready to load: ${report.summary.company}` : "Fix these and check again"}</h3>
            {report.ok ? <span className="chip good">no problems</span> : <span className="chip bad">{num(report.error_count)} problem{report.error_count === 1 ? "" : "s"}</span>}
          </div>
          <div className="pb">
            {report.ok && report.summary && <Counts s={report.summary} />}
            {report.ok && report.notes.map((n, i) => <div key={i} className="note" style={{ marginTop: 10 }}>{n}</div>)}
            {!report.ok && <div className="note bad" style={{ marginBottom: 10 }}>Nothing was loaded. Each line below names the sheet or file, the row and the column to fix.</div>}
            {report.errors.length > 0 && <Problems rows={report.errors} total={report.error_count} />}
            {!!report.tables?.length && format.data && (
              <details className="fmt" style={{ marginTop: 14 }} open={!report.ok || undefined}>
                <summary><b>How your data was read</b> <span className="ink2">{report.tables.some((t) => t.sheet) ? `${report.tables.filter((t) => t.sheet).map((t) => `${t.label} as ${t.sheet.toLowerCase()}`).join(", ")}. Change it here if something is wrong.` : "Say here what your file is, and what each column means."}</span></summary>
                <div style={{ paddingTop: 12 }}><Columns tables={report.tables} format={format.data} busy={!!busy} onChange={(label, m) => {
                  const now = Object.fromEntries(report.tables!.map((t) => [t.label, { sheet: t.sheet, at: t.at }]));  // everything on screen stays as it is
                  if (m.sheet) for (const k in now) if (k !== label && now[k].sheet === m.sheet) now[k] = { sheet: "", at: {} };
                  choose(files, { ...now, [label]: m } as Match);
                }} /></div>
              </details>
            )}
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
