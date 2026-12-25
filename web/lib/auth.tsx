"use client";
import { usePathname } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, areaOf, getToken, setToken } from "./api";

export type Me = {
  user: { id: number; name: string; email: string | null; role: "owner" | "manager" | "associate"; worker_id: number | null; staff: boolean };
  company: { name: string; public_id: string; guest: boolean; source: string };
};
type Auth = {
  /** undefined while checking, null when signed out */
  me: Me | null | undefined;
  /** Store the reply of a sign-in call and become that person. */
  signIn: (reply: Me & { token: string }) => void;
  signOut: () => Promise<void>;
  reload: () => void;
};
const Ctx = createContext<Auth>({ me: undefined, signIn: () => {}, signOut: async () => {}, reload: () => {} });
export const useAuth = () => useContext(Ctx);

/** Where a person lands after signing in, by role. */
export function homeFor(me: Me): string {
  return me.user.role === "associate" ? "/floor" : "/";
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const load = useCallback(() => {
    if (!getToken()) {
      setMe(null);
      return;
    }
    api<Me>("/api/auth/me")
      .then(setMe)
      .catch((e) => {
        // Only a refused token signs the person out; a server that cannot be reached keeps them where they are.
        if (e?.status === 401) {
          setToken(null);
          setMe(null);
        } else setMe((old) => (old === undefined ? null : old));
      });
  }, []);
  // the office and the floor screen have a sign-in each: moving from one to the other means asking again who this is
  const area = areaOf(usePathname() || "/");
  useEffect(() => {
    setMe(undefined);
    load();
  }, [area, load]);
  useEffect(() => {
    const onChange = () => {
      if (!getToken()) setMe(null);
    };
    window.addEventListener("wms-auth", onChange);
    window.addEventListener("storage", onChange);
    return () => {
      window.removeEventListener("wms-auth", onChange);
      window.removeEventListener("storage", onChange);
    };
  }, []);
  const signIn = useCallback((reply: Me & { token: string }) => {
    setToken(reply.token, areaOf(homeFor(reply)));  // an associate's account goes in its own slot
    setMe({ user: reply.user, company: reply.company });
  }, []);
  const signOut = useCallback(async () => {
    try {
      await api("/api/auth/logout", { method: "POST" });
    } catch {}
    setToken(null);
    setMe(null);
  }, []);
  return <Ctx.Provider value={{ me, signIn, signOut, reload: load }}>{children}</Ctx.Provider>;
}
