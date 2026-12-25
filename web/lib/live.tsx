"use client";
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api, apiBase, getToken } from "./api";

export type Person = {
  id: number; name: string; x: number; y: number; state: "working" | "free" | "break" | "off" | "out";
  task?: { id: number; number: string; kind: string; start: string; end: string | null; path: [number, number, number][]; units: number; lines: number } | null;
};
export type DockTruck = { id: number; number: string; supplier: string; status: string; door_id: number | null; left: number; pallets: number };
export type Sim = { now: string; start: string; speed: number; running: boolean; day: number; settings: Record<string, any>; dirty: string; error: string; live?: { tz: string } | null };
export type Ev = { id?: number; ts: string; kind: string; entity: string; entity_id: number | null; actor: string; message: string };
type Live = {
  sim: Sim | null; people: Person[]; trucks: DockTruck[]; orders: Record<string, number>; late: number; openAlerts: number; events: Ev[]; connected: boolean; meta: any;
  /** When the last message came in (performance.now), to move things smoothly between two messages. */
  tickAt: React.RefObject<number>;
  /** Goes up whenever the server made a new plan or something changed by hand. Screens reload on it. */
  version: number; bump: () => void; reloadMeta: () => void;
  control: (b: { running?: boolean; speed?: number }) => Promise<void>; setSetting: (b: any) => Promise<void>; refresh: () => void;
  toast: (msg: string, bad?: boolean) => void; tip: (term: string) => string;
};
// Outside the office screens (sign-in, the floor screen) there is no live feed; these are harmless stand-ins.
const NONE: Live = {
  sim: null, people: [], trucks: [], orders: {}, late: 0, openAlerts: 0, events: [], connected: false, meta: null, tickAt: { current: 0 }, version: 0, bump: () => {}, reloadMeta: () => {},
  control: async () => {}, setSetting: async () => {}, refresh: () => {}, toast: () => {}, tip: () => "",
};
const Ctx = createContext<Live>(NONE);
export const useLive = () => useContext(Ctx);

export function LiveProvider({ children }: { children: React.ReactNode }) {
  const [sim, setSim] = useState<Sim | null>(null);
  const [people, setPeople] = useState<Person[]>([]);
  const [trucks, setTrucks] = useState<DockTruck[]>([]);
  const [orders, setOrders] = useState<Record<string, number>>({});
  const [late, setLate] = useState(0);
  const [openAlerts, setOpenAlerts] = useState(0);
  const [events, setEvents] = useState<Ev[]>([]);
  const [connected, setConnected] = useState(false);
  const [meta, setMeta] = useState<any>(null);
  const [toastMsg, setToast] = useState<{ msg: string; bad: boolean } | null>(null);
  const tickAt = useRef(0);
  const [version, setVersion] = useState(0);
  const reloadMeta = useCallback(() => { api("/api/meta").then(setMeta).catch(() => {}); }, []);
  const bump = useCallback(() => setVersion((n) => n + 1), []);

  const apply = useCallback((p: any) => {
    if (!p || p.type !== "tick") return;
    tickAt.current = performance.now();
    setSim(p.sim);
    setPeople(p.people);
    setTrucks(p.trucks);
    setOrders(p.orders);
    setLate(p.late);
    setOpenAlerts(p.open_alerts);
    if (p.events?.length) setEvents((old) => [...p.events.reverse(), ...old].slice(0, 120));
  }, []);

  const refresh = useCallback(() => {
    api("/api/live").then(apply).catch(() => setConnected(false));
  }, [apply]);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let stop = false;
    let retry: any;
    let poll: any;
    api("/api/meta").then(setMeta).catch(() => {});
    api("/api/events?limit=60").then((ev: Ev[]) => setEvents(ev)).catch(() => {});
    const open = () => {
      if (stop) return;
      try {
        ws = new WebSocket(apiBase().replace(/^http/, "ws") + "/ws");
      } catch {
        retry = setTimeout(open, 3000);
        return;
      }
      ws.onopen = () => {
        ws?.send(JSON.stringify({ token: getToken() }));
        setConnected(true);
        refresh();
        api("/api/meta").then(setMeta).catch(() => {});
      };
      ws.onmessage = (m) => {
        try {
          apply(JSON.parse(m.data));
        } catch {}
      };
      ws.onclose = () => {
        setConnected(false);
        if (!stop) retry = setTimeout(open, 2500);
      };
      ws.onerror = () => ws?.close();
    };
    open();
    refresh();
    // fallback when a proxy blocks websockets
    poll = setInterval(() => {
      if (!ws || ws.readyState !== WebSocket.OPEN) refresh();
    }, 3000);
    return () => {
      stop = true;
      clearTimeout(retry);
      clearInterval(poll);
      ws?.close();
    };
  }, [apply, refresh]);

  const toast = useCallback((msg: string, bad = false) => {
    setToast({ msg, bad });
    setTimeout(() => setToast((t) => (t && t.msg === msg ? null : t)), bad ? 6000 : 3500);
  }, []);
  const control = useCallback(async (b: any) => {
    try {
      setSim(await api("/api/sim/control", { body: b }));
    } catch (e: any) {
      toast(e.message, true);
    }
  }, [toast]);
  const setSetting = useCallback(async (b: any) => {
    try {
      setSim((await api("/api/settings", { method: "PATCH", body: b })).sim);
      bump();
    } catch (e: any) {
      toast(e.message, true);
    }
  }, [toast, bump]);
  const tip = useCallback((term: string) => meta?.glossary?.[term] || "", [meta]);

  return (
    <Ctx.Provider value={{ sim, people, trucks, orders, late, openAlerts, events, connected, tickAt, version, bump, reloadMeta, meta, control, setSetting, refresh, toast, tip }}>
      {children}
      {toastMsg && <div className={"toast" + (toastMsg.bad ? " bad" : "")} role="status">{toastMsg.msg}</div>}
    </Ctx.Provider>
  );
}
