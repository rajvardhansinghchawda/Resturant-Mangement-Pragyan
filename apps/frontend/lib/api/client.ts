/**
 * The one API client (PRD §17.2). Every call to Django goes through `apiFetch`.
 *
 * - Same-origin `/api/v1/*` with the HttpOnly session cookie; JS never sees auth tokens.
 * - CSRF header on unsafe methods, from Django's `csrftoken` cookie.
 * - `Idempotency-Key` when the caller passes one (build plan §6.2).
 * - Errors normalised to `ApiError` (PRD §15.5 envelope).
 * - Flaky network (build plan §6.8): timeouts, network errors and 502/503/504 are retried
 *   up to 3 times with backoff, but ONLY for reads or writes that carry an idempotency
 *   key, so a retry can never create a second order or payment.
 * - 401 calls the registered unauthorized handler: the tenant app's SessionProvider
 *   registers one that sends the user to /login (components/session/SessionProvider.tsx).
 */

import { ApiError, apiErrorFromResponse, CLIENT_ERROR_CODES } from "./errors";

export const API_BASE = "/api/v1";
const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);
const RETRYABLE_STATUS = new Set([502, 503, 504]);

export type HttpMethod = "GET" | "HEAD" | "OPTIONS" | "POST" | "PUT" | "PATCH" | "DELETE";

export type ApiRequestOptions = {
  method?: HttpMethod;
  body?: unknown;
  idempotencyKey?: string;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  timeoutMs?: number;
  /** Retries after the first attempt. Default 3 when retrying is safe, else 0. */
  retries?: number;
};

type ClientConfig = {
  fetch: typeof fetch;
  sleep: (ms: number) => Promise<void>;
  onUnauthorized: ((error: ApiError) => void) | null;
  baseBackoffMs: number;
};

const config: ClientConfig = {
  fetch: (...args) => globalThis.fetch(...args),
  sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  onUnauthorized: null,
  baseBackoffMs: 300,
};

/** Test seam and app wiring (e.g. the 401 -> login redirect). */
export function configureApiClient(overrides: Partial<ClientConfig>): void {
  Object.assign(config, overrides);
}

export function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  for (const part of document.cookie.split(";")) {
    const [key, ...rest] = part.trim().split("=");
    if (key === name) return decodeURIComponent(rest.join("="));
  }
  return null;
}

class TimeoutError extends Error {}

async function attempt(url: string, init: RequestInit, timeoutMs: number, outer?: AbortSignal) {
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const onOuterAbort = () => controller.abort();
  outer?.addEventListener("abort", onOuterAbort);
  try {
    return await config.fetch(url, { ...init, signal: controller.signal });
  } catch (err) {
    if (timedOut) throw new TimeoutError();
    throw err;
  } finally {
    clearTimeout(timer);
    outer?.removeEventListener("abort", onOuterAbort);
  }
}

export async function apiFetch<T>(path: string, options: ApiRequestOptions = {}): Promise<T> {
  const method = options.method ?? "GET";
  const url = path.startsWith("http") || path.startsWith(API_BASE) ? path : `${API_BASE}${path}`;
  const safe = SAFE_METHODS.has(method);
  const canRetry = safe || Boolean(options.idempotencyKey);
  const retries = options.retries ?? (canRetry ? 3 : 0);

  const headers: Record<string, string> = { Accept: "application/json", ...options.headers };
  // FormData (file uploads) sets its own multipart Content-Type with the boundary.
  const isForm = typeof FormData !== "undefined" && options.body instanceof FormData;
  if (options.body !== undefined && !isForm) headers["Content-Type"] = "application/json";
  if (!safe) {
    const csrf = readCookie("csrftoken");
    if (csrf) headers["X-CSRFToken"] = csrf;
  }
  if (options.idempotencyKey) headers["Idempotency-Key"] = options.idempotencyKey;

  const init: RequestInit = {
    method,
    headers,
    credentials: "same-origin",
    body:
      options.body === undefined
        ? undefined
        : isForm
          ? (options.body as FormData)
          : JSON.stringify(options.body),
  };

  let lastError: ApiError | null = null;
  for (let attemptNo = 0; attemptNo <= retries; attemptNo++) {
    if (attemptNo > 0) await config.sleep(config.baseBackoffMs * 2 ** (attemptNo - 1));
    let response: Response;
    try {
      response = await attempt(url, init, options.timeoutMs ?? 15_000, options.signal);
    } catch (err) {
      if (options.signal?.aborted) throw err; // caller cancelled: don't retry or wrap
      lastError = new ApiError({
        status: 0,
        code: err instanceof TimeoutError ? CLIENT_ERROR_CODES.timeout : CLIENT_ERROR_CODES.network,
        message:
          err instanceof TimeoutError
            ? "The server took too long to answer."
            : "Can't reach the server. Check the connection.",
      });
      continue;
    }

    if (response.ok) {
      // 204, and 202 "accepted" answers like password reset, have no body.
      const text = response.status === 204 ? "" : await response.text();
      return (text ? JSON.parse(text) : undefined) as T;
    }

    const body: unknown = await response.json().catch(() => null);
    const error = apiErrorFromResponse(response.status, body, response.headers.get("X-Request-ID"));
    if (RETRYABLE_STATUS.has(response.status) && attemptNo < retries) {
      lastError = error;
      continue;
    }
    if (response.status === 401) config.onUnauthorized?.(error);
    throw error;
  }
  throw lastError!;
}
