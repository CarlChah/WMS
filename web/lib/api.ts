"use client";
import { useCallback, useEffect, useRef, useState } from "react";

export function apiBase(): string {
  const env = process.env.NEXT_PUBLIC_API_URL;
  // A bare host name (as a hosting service hands it over) means https.
  if (env) return (env.includes("://") ? env : "https://" + env).replace(/\/$/, "");
  if (typeof window === "undefined") return "http://localhost:8000";
  return `${window.location.protocol}//${window.location.hostname}:8000`;
}

const TOKEN_KEY = "wms_token";
/** One browser can hold two sign-ins at once: the office's and one person's floor screen. Opening somebody's floor link in
 * the browser the office uses must not sign the office out, so each keeps its own slot. */
export type Area = "staff" | "floor";
export function areaOf(path: string): Area {
  return path === "/floor" || path.startsWith("/floor/") ? "floor" : "staff";
}
/** Set once the office has signed in on this browser, so signing out leads to the office sign-in and not to a floor screen opened here earlier. */
export const OFFICE_SEEN = "wms_office_seen";
export const tokenKey = (area: Area) => (area === "staff" ? TOKEN_KEY : `${TOKEN_KEY}_${area}`);
function here(): Area {
  return typeof window === "undefined" ? "staff" : areaOf(window.location.pathname);
}
/** The sign-in for the page being shown. A floor screen with no sign-in of its own uses the office's, which is how staff open one. */
export function getToken(): string | null {
  try {
    if (typeof window === "undefined") return null;
    return window.localStorage.getItem(tokenKey(here())) || window.localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}
export function setToken(token: string | null, area: Area = here()) {
  try {
    if (token) {
      window.localStorage.setItem(tokenKey(area), token);
      if (area === "staff") window.localStorage.setItem(OFFICE_SEEN, "1");
    } else window.localStorage.removeItem(tokenKey(area));
  } catch {}
  window.dispatchEvent(new Event("wms-auth"));
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export async function api<T = any>(path: string, opts?: { method?: string; body?: any }): Promise<T> {
  const headers: Record<string, string> = {};
  if (opts?.body !== undefined) headers["Content-Type"] = "application/json";
  const token = getToken();
  if (token) headers["Authorization"] = "Bearer " + token;
  const res = await fetch(apiBase() + path, {
    method: opts?.method || (opts?.body !== undefined ? "POST" : "GET"),
    headers,
    body: opts?.body !== undefined ? JSON.stringify(opts.body) : undefined,
    cache: "no-store",
  });
  if (!res.ok) {
    let msg = `The server answered ${res.status}.`;
    try {
      const j = await res.json();
      if (typeof j?.detail === "string") msg = j.detail;
    } catch {}
    // A sign-in that has ended sends the person back to the sign-in page (see lib/auth.tsx).
    if (res.status === 401 && token && getToken() === token && !path.startsWith("/api/auth/")) setToken(null);
    throw new ApiError(msg, res.status);
  }
  return res.json();
}

/** Headers that identify the signed-in person, for requests that cannot go through `api()` (file bodies, downloads). */
export function authHeaders(): Record<string, string> {
  const token = getToken();
  return token ? { Authorization: "Bearer " + token } : {};
}

/** Download a file from the API. A plain link cannot carry the sign-in, so the file is fetched and then saved. */
export async function download(path: string, fallbackName = "download"): Promise<void> {
  const res = await fetch(apiBase() + path, { headers: authHeaders(), cache: "no-store" });
  if (!res.ok) throw new ApiError(`The server answered ${res.status}.`, res.status);
  const m = /filename\*=UTF-8''([^;]+)/i.exec(res.headers.get("content-disposition") || "");
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = m ? decodeURIComponent(m[1]) : fallbackName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

/** Fetch a path, and fetch it again every `refreshMs` while the page is visible. */
export function useApi<T = any>(path: string | null, refreshMs = 0): { data: T | undefined; error: string; loading: boolean; reload: () => void } {
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(!!path);
  const seq = useRef(0);
  const load = useCallback(() => {
    if (!path) return;
    const mine = ++seq.current;
    api<T>(path)
      .then((d) => {
        if (mine === seq.current) {
          setData(d);
          setError("");
        }
      })
      .catch((e) => mine === seq.current && setError(e.message === "Failed to fetch" ? "Cannot reach the server." : e.message))
      .finally(() => mine === seq.current && setLoading(false));
  }, [path]);
  useEffect(() => {
    setLoading(!!path);
    load();
    if (!refreshMs || !path) return;
    const id = setInterval(() => document.visibilityState === "visible" && load(), refreshMs);
    return () => clearInterval(id);
  }, [load, refreshMs, path]);
  return { data, error, loading, reload: load };
}

const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** Times from the server are network time (US Eastern) with no zone; parse them as written. */
export function parseT(s?: string | null): Date | null {
  if (!s) return null;
  const m = /^(\d+)-(\d+)-(\d+)T(\d+):(\d+)(?::(\d+))?/.exec(s);
  if (!m) return null;
  return new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +(m[6] || 0)));
}
const p2 = (n: number) => String(n).padStart(2, "0");
export function fmtT(s?: string | null, mode: "full" | "time" | "day" | "short" = "short"): string {
  const d = parseT(s);
  if (!d) return "";
  const hm = `${p2(d.getUTCHours())}:${p2(d.getUTCMinutes())}`;
  if (mode === "time") return hm;
  if (mode === "day") return `${DOW[d.getUTCDay()]} ${d.getUTCDate()} ${MON[d.getUTCMonth()]}`;
  if (mode === "full") return `${DOW[d.getUTCDay()]} ${d.getUTCDate()} ${MON[d.getUTCMonth()]} ${d.getUTCFullYear()}, ${hm}`;
  return `${DOW[d.getUTCDay()]} ${hm}`;
}
/** Minutes as "1 h 20" or "35 min". */
export function span(min?: number | null): string {
  if (min == null) return "";
  const m = Math.round(Math.abs(min));
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? " " + p2(m % 60) : ""}`;
}
/** Minutes from one server time to another. */
export const minsBetween = (a?: string | null, b?: string | null) => {
  const x = parseT(a), y = parseT(b);
  return x && y ? (y.getTime() - x.getTime()) / 60000 : 0;
};
/** Minutes after midnight as a clock time. */
export const clock = (m: number) => `${p2(Math.floor(m / 60) % 24)}:${p2(m % 60)}`;
export const money = (v?: number | null, digits = 0) =>
  v == null || isNaN(v) ? "" : (v < 0 ? "-$" : "$") + Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
export const num = (v?: number | null, digits = 0) =>
  v == null || isNaN(v) ? "" : v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
export const compact = (v: number) =>
  Math.abs(v) >= 1e6 ? (v / 1e6).toFixed(1) + "M" : Math.abs(v) >= 1e4 ? (v / 1e3).toFixed(1) + "K" : Math.round(v).toLocaleString("en-US");
export const hrs = (min?: number | null) => (min == null ? "" : min >= 60 ? `${(min / 60).toFixed(1)} h` : `${Math.round(min)} min`);

export const STATUS_LABEL: Record<string, string> = {
  future: "Not in yet", open: "Open", working: "Being picked", packed: "Packed", loaded: "Loaded", shipped: "Shipped", hold: "On hold", cancelled: "Cancelled",
  planned: "Planned", released: "Released", active: "Under way", done: "Done",
  due: "Expected", waiting: "In the yard", unloading: "At the door", received: "Received", departed: "Left",
  out: "Out today", off: "Off shift", break: "On break", free: "Free",
  available: "Available", expired: "Past its date",
};
export function statusTone(s: string): string {
  if (["loaded", "shipped", "done", "received", "departed", "available"].includes(s)) return "good";
  if (["cancelled", "out", "expired"].includes(s)) return "bad";
  if (["working", "packed", "active", "unloading"].includes(s)) return "acc";
  if (["hold", "waiting", "break"].includes(s)) return "warn";
  return "";
}
export const KIND_LABEL: Record<string, string> = { receive: "Receive", putaway: "Put away", replen: "Refill", pallet: "Pick a pallet", case: "Pick cases", each: "Pick pieces", pack: "Pack", load: "Load", count: "Count", move: "Re-slot" };
export const KIND_COLOR: Record<string, string> = { receive: "#8f7bea", putaway: "#00a888", replen: "#d28e05", pallet: "#2f6fc4", case: "#4b92f1", each: "#e24d8b", pack: "#e76624", load: "#8e8d89", count: "#7fb34a", move: "#5fb8c9" };
export const SKILL_LABEL: Record<string, string> = { dock: "Dock", lift: "Lift truck", case: "Cases", each: "Pieces", pack: "Packing", count: "Counting" };
export const SKILL_COLOR: Record<string, string> = { dock: "#8f7bea", lift: "#00a888", case: "#4b92f1", each: "#e24d8b", pack: "#e76624", count: "#7fb34a" };
export const PRIORITY = ["", "Standard", "Preferred", "Key account"];
export const CHANNEL: Record<string, string> = { store: "Stores", wholesale: "Wholesale", online: "Online" };

/** Send a chosen file as the request body. The server reads it; nothing is parsed in the browser. */
export async function sendFile(path: string, file: File | Blob): Promise<any> {
  const res = await fetch(`${apiBase()}${path}`, { method: "POST", body: file, headers: { "Content-Type": "application/octet-stream", ...authHeaders() }, cache: "no-store" });
  if (!res.ok) {
    let msg = `The server answered ${res.status}.`;
    try { const j = await res.json(); if (typeof j?.detail === "string") msg = j.detail; } catch {}
    throw new Error(msg);
  }
  return res.json();
}
