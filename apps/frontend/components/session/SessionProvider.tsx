"use client";

/**
 * Who is signed in, on which restaurant, and what they may do (build plan Sprint 1.8).
 *
 * Loads GET /tenant/context (branding) and GET /auth/me (user, role, permission codes,
 * outlets) in the browser once the shell is on screen, then renders the app.
 *
 * - 401 (not signed in, session expired, or a session from another restaurant): go to
 *   /login?next=<this page>. The same happens for any later API call that gets a 401,
 *   because this provider registers itself as the API client's unauthorized handler.
 * - 423 tenant_suspended: a full-page notice; nothing else loads.
 * - anything else: an error screen with "Try again".
 *
 * Why the browser and not a Server Component: Django owns the session cookie, and every
 * other API call is already same-origin from the browser. Reading the session on the
 * Next server would mean forwarding cookie and Host to Django for no security gain: the
 * API enforces every permission on every request anyway.
 */

import { usePathname, useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { configureApiClient } from "@/lib/api/client";
import { isApiError, type ApiError } from "@/lib/api/errors";
import { fetchMe, fetchTenantContext, logout as apiLogout, type Me } from "@/lib/auth/api";
import { canAny, permissionSet, type PermissionSet } from "@/lib/auth/permissions";
import { loginHref } from "@/lib/auth/redirect";
import { brandingFromApi, type Branding } from "@/lib/branding";
import { StatusScreen } from "./StatusScreen";

export type Session = {
  me: Me;
  branding: Branding;
  tenantSlug: string;
  permissions: PermissionSet;
  /** Re-read /auth/me (after setting a PIN, for example). */
  refresh: () => Promise<void>;
  logout: () => Promise<void>;
};

type State =
  | { status: "loading" }
  | { status: "ready"; me: Me; branding: Branding; tenantSlug: string }
  | { status: "suspended"; message: string }
  | { status: "error"; error: ApiError | null };

const SessionContext = createContext<Session | null>(null);

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("useSession must be used inside <SessionProvider>");
  return session;
}

/** True when the user holds at least one of the codes. Display only; the API decides. */
export function useCan(...anyOf: string[]): boolean {
  return canAny(useSession().permissions, anyOf);
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [state, setState] = useState<State>({ status: "loading" });
  const leaving = useRef(false);

  const toLogin = useCallback(() => {
    if (leaving.current) return; // several calls can fail at once; redirect once
    leaving.current = true;
    router.replace(loginHref(window.location.pathname + window.location.search));
  }, [router]);

  const load = useCallback(async () => {
    try {
      const [context, me] = await Promise.all([fetchTenantContext(), fetchMe()]);
      setState({
        status: "ready",
        me,
        branding: brandingFromApi(context.branding),
        tenantSlug: context.tenant.slug,
      });
    } catch (err) {
      if (isApiError(err) && err.status === 401) return toLogin();
      if (isApiError(err) && err.status === 423) {
        return setState({ status: "suspended", message: err.message });
      }
      setState({ status: "error", error: isApiError(err) ? err : null });
    }
  }, [toLogin]);

  // When Next.js <Activity> hides this layout (e.g. on logout), clear the previous user's
  // session state so re-login doesn't flash stale permissions or stay stuck with leaving=true.
  useLayoutEffect(() => {
    return () => {
      leaving.current = false;
      setState({ status: "loading" });
    };
  }, []);

  useEffect(() => {
    leaving.current = false;
    configureApiClient({ onUnauthorized: toLogin });
    return () => configureApiClient({ onUnauthorized: null });
  }, [toLogin]);

  useEffect(() => {
    // Fetching on mount (and when re-shown from Next.js <Activity>) is the point of this component.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const refresh = useCallback(async () => {
    const me = await fetchMe();
    setState((prev) => (prev.status === "ready" ? { ...prev, me } : prev));
  }, []);

  const logout = useCallback(async () => {
    configureApiClient({ onUnauthorized: null }); // calls still in flight may 401 now
    try {
      await apiLogout();
    } finally {
      setState({ status: "loading" });
      // /login is outside this layout, so this provider hides/unmounts and must not
      // show the previous user while the next session loads.
      router.replace("/login");
    }
  }, [router]);

  const session = useMemo<Session | null>(
    () =>
      state.status === "ready"
        ? {
            me: state.me,
            branding: state.branding,
            tenantSlug: state.tenantSlug,
            permissions: permissionSet(state.me.permissions),
            refresh,
            logout,
          }
        : null,
    [state, refresh, logout],
  );

  if (state.status === "suspended") {
    return (
      <StatusScreen
        tone="warning"
        title="This restaurant's account is suspended"
        description={state.message}
      />
    );
  }
  if (state.status === "error" && state.error?.status === 404) {
    return (
      <StatusScreen
        tone="warning"
        title="No restaurant at this address"
        description="Check the address you typed: each restaurant has its own."
      />
    );
  }
  if (state.status === "error") {
    return (
      <StatusScreen
        tone="error"
        title="Couldn't load the app"
        description={state.error?.message ?? "Something went wrong. Check the connection and try again."}
        requestId={state.error?.requestId ?? null}
        action={
          <button
            type="button"
            className="rounded-button bg-green px-4 py-2 font-semibold text-white"
            onClick={() => {
              setState({ status: "loading" });
              void load();
            }}
          >
            Try again
          </button>
        }
      />
    );
  }
  if (!session) {
    return (
      <StatusScreen
        tone="loading"
        title="Loading…"
        description={`Opening ${pathname === "/" ? "your workspace" : "the page"}.`}
      />
    );
  }
  return <SessionContext value={session}>{children}</SessionContext>;
}
