"use client";
/**
 * Re-read one API resource every `intervalMs` (the kitchen display polls every 5 s,
 * build plan task 3.6; WebSockets come later).
 *
 * - Polling pauses while the tab is hidden and resumes, with an immediate read, when it
 *   comes back.
 * - `offline` turns true after a failed read (network down, server unreachable) and back
 *   to false on the next good one; the last good data stays on screen meanwhile.
 * - `refresh()` reads now (after a tap, so the cook sees the change at once).
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch } from "@/lib/api/client";
import { ApiError, isApiError } from "@/lib/api/errors";

export type Polled<T> = {
  data: T | undefined;
  error: ApiError | null;
  offline: boolean;
  lastUpdated: number | null;
  refresh: () => void;
};

export function usePolling<T>(path: string | null, intervalMs = 5000): Polled<T> {
  const [state, setState] = useState<{ path: string | null; data: T | undefined; error: ApiError | null; at: number | null }>({
    path: null,
    data: undefined,
    error: null,
    at: null,
  });
  const [tick, setTick] = useState(0);
  const inFlight = useRef(false);

  useEffect(() => {
    if (path === null) return;
    let cancelled = false;
    const read = async () => {
      if (inFlight.current || (typeof document !== "undefined" && document.hidden)) return;
      inFlight.current = true;
      try {
        const data = await apiFetch<T>(path, { retries: 0, timeoutMs: Math.max(3000, intervalMs - 500) });
        if (!cancelled) setState({ path, data, error: null, at: Date.now() });
      } catch (err) {
        if (cancelled) return;
        const error = isApiError(err) ? err : new ApiError({ status: 0, code: "client_error", message: String(err) });
        setState((prev) => ({ path, data: prev.path === path ? prev.data : undefined, error, at: prev.at }));
      } finally {
        inFlight.current = false;
      }
    };
    void read();
    const timer = setInterval(() => void read(), intervalMs);
    const onVisible = () => {
      if (!document.hidden) void read();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      cancelled = true;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [path, intervalMs, tick]);

  const refresh = useCallback(() => setTick((n) => n + 1), []);
  const current = state.path === path;
  return {
    data: current ? state.data : undefined,
    error: current ? state.error : null,
    offline: current && state.error !== null && state.error.status === 0,
    lastUpdated: current ? state.at : null,
    refresh,
  };
}
