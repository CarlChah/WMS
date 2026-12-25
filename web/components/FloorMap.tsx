"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { KIND_COLOR, KIND_LABEL, num, parseT, useApi } from "@/lib/api";
import { useLive, type Person } from "@/lib/live";
import { useDetail } from "./detailctx";

export type Cell = { aisle: number; bay: number; x: number; y: number; zone: string; shelf: boolean; hazmat: boolean; lines: number; n: number; used: number };
const TOP = 9, BOTTOM = 14;

/** From quiet to busy, on the dark floor. */
const heat = (v: number) => {
  const k = Math.min(1, Math.sqrt(Math.max(0, v)));
  const a = [32, 36, 44], b = [75, 146, 241], c = [250, 206, 110];
  const mix = (p: number[], q: number[], t: number) => p.map((x, i) => Math.round(x + (q[i] - x) * t));
  const [r, g, bl] = k < 0.6 ? mix(a, b, k / 0.6) : mix(b, c, (k - 0.6) / 0.4);
  return `rgb(${r},${g},${bl})`;
};

/** Where a person is at one moment, from the walk the server sent with their task. */
function place(p: Person, now: number): [number, number] {
  const t = p.task, path = t?.path;
  if (!t || !path?.length) return [p.x, p.y];
  const s = (now - (parseT(t.start)?.getTime() ?? now)) / 1000;
  if (s <= path[0][0]) return [path[0][1], path[0][2]];
  for (let i = 1; i < path.length; i++) {
    const [t1, x1, y1] = path[i], [t0, x0, y0] = path[i - 1];
    if (s <= t1) {
      const k = t1 > t0 ? (s - t0) / (t1 - t0) : 1;
      return [x0 + (x1 - x0) * k, y0 + (y1 - y0) * k];
    }
  }
  const last = path[path.length - 1];
  return [last[1], last[2]];
}

/** The floor from above: racks colored by how much picking happens there, doors with trucks, and people moving. */
export default function FloorMap({ mark, onCell }: { mark?: { x: number; y: number; label?: string }[]; onCell?: (c: Cell) => void }) {
  const { meta, people, trucks, sim, tickAt } = useLive();
  const { open } = useDetail();
  const cells = useApi<Cell[]>("/api/map", 60000);
  const [tip, setTip] = useState<{ x: number; y: number; body: React.ReactNode } | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const dots = useRef<Record<number, SVGGElement | null>>({});
  const live = useRef({ people, sim });
  live.current = { people, sim };
  const lay = meta?.layout;
  const H = lay ? lay.back + TOP + BOTTOM : 200;
  const Y = (y: number) => H - BOTTOM - y;

  useEffect(() => {
    let id = 0;
    const frame = () => {
      const { people, sim } = live.current;
      if (sim) {
        const ahead = sim.running ? Math.min(2500, performance.now() - tickAt.current) * sim.speed : 0;
        const now = (parseT(sim.now)?.getTime() ?? 0) + ahead;
        const seen: Record<string, number> = {};
        for (const p of people) {
          const el = dots.current[p.id];
          if (!el) continue;
          let [x, y] = place(p, now);
          const key = `${Math.round(x / 4)}:${Math.round(y / 4)}`; // people at the same spot stand side by side
          const n = (seen[key] = (seen[key] || 0) + 1) - 1;
          x += (n % 4) * 5.4;
          y += Math.floor(n / 4) * 5.4;
          el.setAttribute("transform", `translate(${x.toFixed(2)} ${(H - BOTTOM - y).toFixed(2)})`);
        }
      }
      id = requestAnimationFrame(frame);
    };
    id = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(id);
  }, [H, tickAt]);

  const show = (e: React.MouseEvent, body: React.ReactNode) => {
    const r = box.current!.getBoundingClientRect();
    setTip({ x: e.clientX - r.left, y: e.clientY - r.top, body });
  };
  const racks = useMemo(() => {
    if (!cells.data || !lay) return null;
    const max = Math.max(1, ...cells.data.map((c) => c.lines));
    const xs = Object.values(lay.xs as Record<string, number>);
    return { max, xs };
  }, [cells.data, lay]);
  if (!lay) return <div className="empty">Drawing the floor</div>;
  const on = people.filter((p) => p.state === "working" || p.state === "free" || p.state === "break");
  return (
    <div>
      <div className="wmap" ref={box} onMouseLeave={() => setTip(null)}>
        <svg viewBox={`0 0 ${lay.width} ${H}`} role="img" aria-label="Map of the warehouse floor with people and trucks">
          <rect x="0" y={Y(lay.back + 8)} width={lay.width} height={lay.back + 8} fill="#0f1013" />
          {racks && cells.data!.map((c) => {
            const w = c.shelf ? 2.6 : 5, gap = c.shelf ? 2.1 : 4.6;
            const left = c.bay % 2 === 1;
            return (
              <rect key={`${c.aisle}-${c.bay}`} x={left ? c.x - gap - w : c.x + gap} y={Y(c.y) - 4.1} width={w} height={8.2} rx="0.7" fill={heat(c.lines / racks.max)}
                stroke={c.zone === "chilled" ? "#5fb8c9" : c.hazmat ? "#fab219" : "none"} strokeWidth={0.5} style={onCell ? { cursor: "pointer" } : undefined}
                onClick={onCell ? () => onCell(c) : undefined}
                onMouseMove={(e) => show(e, <><b>Aisle {c.aisle}, bay {c.bay}</b><br />{num(c.lines, 1)} pick lines a day<br />{c.used} of {c.n} locations in use{c.zone === "chilled" && <><br />Chilled</>}{c.hazmat && <><br />Hazardous goods</>}</>)} />
            );
          })}
          {Object.entries(lay.xs as Record<string, number>).map(([a, x]) => <text key={a} x={x} y={Y(lay.back + 1.5)} fontSize="4.6" textAnchor="middle" fill="#8e8d89" fontFamily="var(--mono)">{a}</text>)}
          {(["case_start", "each_start", "pack", "stage"] as const).map((k) => lay.places?.[k] && (
            <g key={k}>
              <text x={lay.places[k][0] - (k.endsWith("start") ? 12 : 0)} y={Y(lay.places[k][1]) + (k === "stage" ? 8 : k === "pack" ? 9 : 1.5)} fontSize="4.4" textAnchor={k.endsWith("start") ? "end" : "middle"} fill="#6d6c69" fontFamily="var(--mono)">{{ case_start: "pick start", each_start: "carts", pack: "packing", stage: "staging" }[k]}</text>
            </g>
          ))}
          {meta.doors.map((d: any) => {
            const t = trucks.find((x) => x.door_id === d.id);
            return (
              <g key={d.id} onMouseMove={(e) => show(e, t ? <><b>{d.name}: {t.number}</b><br />{t.supplier}<br />{t.left} of {t.pallets} pallets left on it</> : <><b>{d.name}</b><br />{d.kind === "in" ? "Receiving" : "Shipping"} door{d.chilled ? ", chilled" : ""}</>)}
                onClick={t ? () => open("inbound", t.id) : undefined} style={t ? { cursor: "pointer" } : undefined}>
                <rect x={d.x - 5} y={Y(0) - 1.4} width={10} height={2.4} fill={t ? "#4b92f1" : d.kind === "in" ? "#33506f" : "#4a4740"} />
                {t && <rect x={d.x - 4} y={Y(0) + 1.6} width={8} height={11} rx="1" fill="#4b92f1" opacity={0.85} />}
                <text x={d.x} y={Y(0) + 9} fontSize="4.4" textAnchor="middle" fill={t ? "#07101d" : "#8e8d89"} fontFamily="var(--mono)">{d.name}</text>
              </g>
            );
          })}
          {mark?.map((m, i) => <g key={i}><circle cx={m.x} cy={Y(m.y)} r="4" fill="none" stroke="#fff" strokeWidth="1" />{m.label && <text x={m.x} y={Y(m.y) - 5.5} fontSize="4.6" textAnchor="middle" fill="#fff">{m.label}</text>}</g>)}
          {on.map((p) => (
            <g key={p.id} ref={(el) => { dots.current[p.id] = el; }} className="person" onClick={() => open("worker", p.id)}
              onMouseMove={(e) => show(e, <><b>{p.name}</b><br />{p.task ? `${KIND_LABEL[p.task.kind]}, ${p.task.number}` : p.state === "break" ? "On break" : "Free for the next task"}{p.task?.lines ? <><br />{num(p.task.lines)} lines, {num(p.task.units)} units</> : null}</>)}>
              <circle r="4.6" fill="transparent" />
              <circle r="2.9" fill={p.task ? KIND_COLOR[p.task.kind] : p.state === "break" ? "#5a5a5a" : "#ecebe8"} stroke="#0a0b0d" strokeWidth="0.8" />
              <text y="1.25" fontSize="3.1" fontWeight="700" textAnchor="middle" fill="#0a0b0d" style={{ pointerEvents: "none" }}>{p.name.split(" ").map((s) => s[0]).join("").slice(0, 2)}</text>
            </g>
          ))}
        </svg>
        {tip && <div className="wmaptip" style={{ left: tip.x, top: tip.y, transform: `translate(${tip.x > (box.current?.clientWidth || 0) * 0.65 ? "calc(-100% - 12px)" : "14px"}, ${tip.y > (box.current?.clientHeight || 0) * 0.6 ? "-105%" : "10px"})` }}>{tip.body}</div>}
      </div>
      <div className="wmapfoot">
        <span>Picking per bay: quiet<i className="heat" style={{ background: `linear-gradient(90deg,${heat(0)},${heat(0.36)},${heat(1)})` }} />busy</span>
        {["replen", "putaway", "case", "each", "pack", "receive", "load", "pallet", "count"].filter((k) => people.some((p) => p.task?.kind === k)).map((k) => <span key={k}><i className="kdot" style={{ background: KIND_COLOR[k] }} />{KIND_LABEL[k]}</span>)}
        {people.some((p) => p.state === "free") && <span><i className="kdot" style={{ background: "#ecebe8" }} />Free</span>}
      </div>
    </div>
  );
}
