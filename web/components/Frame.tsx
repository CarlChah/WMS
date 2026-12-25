"use client";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { homeFor, useAuth } from "@/lib/auth";
import { OFFICE_SEEN, tokenKey } from "@/lib/api";
import { LiveProvider } from "@/lib/live";
import { DetailProvider } from "./details";
import Shell from "./Shell";

/** Pages that draw themselves, without the office's navigation and live feed. A signed-out visitor may open them. */
const BARE = ["/signin", "/join", "/enter", "/floor"];
export const isBare = (path: string) => BARE.some((p) => path === p || path.startsWith(p + "/"));

/** Decides what surrounds a page: nothing, or the office's shell for signed-in staff. Signed-out visitors go to sign-in. */
export default function Frame({ children }: { children: React.ReactNode }) {
  const path = usePathname() || "/";
  const router = useRouter();
  const { me } = useAuth();
  const bare = isBare(path);
  useEffect(() => {
    if (bare || me === undefined) return;
    if (me === null) {
      // an associate who wanders onto an office address goes back to the floor screen, not to the office sign-in
      let own = "";
      try {
        own = !window.localStorage.getItem(OFFICE_SEEN) && window.localStorage.getItem(tokenKey("floor")) ? "/floor" : "";
      } catch {}
      router.replace(own || "/signin" + (path !== "/" ? "?next=" + encodeURIComponent(path) : ""));
    }
    else if (!me.user.staff) router.replace(homeFor(me));
  }, [bare, me, path, router]);
  if (bare) return <>{children}</>;
  if (!me || !me.user.staff) return <div className="gatewait" aria-busy="true">{me === undefined ? "Loading" : "Opening sign-in"}</div>;
  if (path === "/print") return <>{children}</>;
  return (
    <LiveProvider key={me.company.public_id}>
      <DetailProvider><Shell>{children}</Shell></DetailProvider>
    </LiveProvider>
  );
}
