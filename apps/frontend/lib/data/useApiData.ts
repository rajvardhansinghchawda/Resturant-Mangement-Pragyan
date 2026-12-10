"use client";
/**
 * Load one API resource in a Client Component (Sprint 2 settings and menu screens).
 *
 *     const { data, error, loading, reload } = useApiData<Page<Item>>("/menu/items/?search=pa");
 *
 * - `path === null` means "nothing to load yet" (e.g. no outlet chosen).
 * - While a new path loads, the previous data stays on screen and `loading` is true, so
 *   lists don't flash empty on every keystroke.
 * - `reload()` fetches the same path again (after a save).
 * - Errors arrive as ApiError; 401 has already been handled by SessionProvider.
 */
import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "@/lib/api/client";
import { ApiError, isApiError } from "@/lib/api/errors";

type State<T> = { key: string | null; data: T | undefined; error: ApiError | null };

export type ApiData<T> = {
  data: T | undefined;
  error: ApiError | null;
  loading: boolean;
  reload: () => void;
};

export function useApiData<T>(path: string | null): ApiData<T> {
  const [nonce, setNonce] = useState(0);
  const [state, setState] = useState<State<T>>({ key: null, data: undefined, error: null });
  const key = path === null ? null : `${nonce}:${path}`;

  useEffect(() => {
    if (path === null || key === null) return;
    let cancelled = false;
    apiFetch<T>(path).then(
      (data) => {
        if (!cancelled) setState({ key, data, error: null });
      },
      (err: unknown) => {
        if (cancelled) return;
        const error = isApiError(err)
          ? err
          : new ApiError({ status: 0, code: "client_error", message: String(err) });
        setState((prev) => ({ key, data: prev.data, error }));
      },
    );
    return () => {
      cancelled = true;
    };
  }, [path, key]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  return {
    data: state.data,
    error: state.key === key ? state.error : null,
    loading: key !== null && state.key !== key,
    reload,
  };
}

/** DRF page-number pagination envelope. */
export type Page<T> = { count: number; next: string | null; previous: string | null; results: T[] };
