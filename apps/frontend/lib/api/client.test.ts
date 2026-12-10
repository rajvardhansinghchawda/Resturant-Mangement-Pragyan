import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { apiFetch, configureApiClient } from "./client";
import { ApiError } from "./errors";

function json(status: number, body: unknown, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

const envelope = (code: string, message = "x", details = {}) => ({
  error: { code, message, details, request_id: "req-123" },
});

let fetchMock: ReturnType<typeof vi.fn>;
const sleep = vi.fn(() => Promise.resolve());

beforeEach(() => {
  fetchMock = vi.fn();
  sleep.mockClear();
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch, sleep, onUnauthorized: null });
  document.cookie = "csrftoken=csrf-abc";
});

afterEach(() => {
  document.cookie = "csrftoken=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

const init = (call = 0) => fetchMock.mock.calls[call]![1] as RequestInit;
const headers = (call = 0) => init(call).headers as Record<string, string>;

describe("requests", () => {
  it("prefixes /api/v1 and parses JSON", async () => {
    fetchMock.mockResolvedValue(json(200, { ok: true }));
    await expect(apiFetch("/orders/")).resolves.toEqual({ ok: true });
    expect(fetchMock.mock.calls[0]![0]).toBe("/api/v1/orders/");
    expect(init().credentials).toBe("same-origin");
  });

  it("sends CSRF and idempotency headers on writes", async () => {
    fetchMock.mockResolvedValue(json(201, { id: 1 }));
    await apiFetch("/orders/1/place", { method: "POST", body: {}, idempotencyKey: "key-1" });
    expect(headers()["X-CSRFToken"]).toBe("csrf-abc");
    expect(headers()["Idempotency-Key"]).toBe("key-1");
    expect(headers()["Content-Type"]).toBe("application/json");
  });

  it("sends FormData untouched, letting the browser set the multipart boundary", async () => {
    fetchMock.mockResolvedValue(json(200, { ok: true }));
    const form = new FormData();
    form.append("dry_run", "true");
    await apiFetch("/menu/import", { method: "POST", body: form });
    expect(init().body).toBe(form);
    expect(headers()["Content-Type"]).toBeUndefined();
    expect(headers()["X-CSRFToken"]).toBe("csrf-abc");
  });

  it("does not send CSRF on reads", async () => {
    fetchMock.mockResolvedValue(json(200, {}));
    await apiFetch("/orders/");
    expect(headers()["X-CSRFToken"]).toBeUndefined();
  });

  it("returns undefined for 204", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
    await expect(apiFetch("/x", { method: "DELETE" })).resolves.toBeUndefined();
  });

  it("returns undefined for an empty 202 (password reset request)", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 202 }));
    await expect(apiFetch("/auth/password/reset", { method: "POST", body: {} })).resolves.toBeUndefined();
  });
});

describe("errors", () => {
  it("normalises the error envelope", async () => {
    fetchMock.mockResolvedValue(
      json(400, envelope("validation_error", "Some fields are invalid.", {
        field_errors: { price: ["Enter a number."] },
      })),
    );
    const err = (await apiFetch("/x", { method: "POST", body: {} }).catch((e) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(400);
    expect(err.code).toBe("validation_error");
    expect(err.requestId).toBe("req-123");
    expect(err.fieldErrors).toEqual({ price: ["Enter a number."] });
  });

  it("handles a non-JSON error body", async () => {
    fetchMock.mockResolvedValue(new Response("<html>bad gateway</html>", { status: 500 }));
    const err = (await apiFetch("/x", { method: "POST" }).catch((e) => e)) as ApiError;
    expect(err.code).toBe("bad_response");
    expect(err.status).toBe(500);
  });

  it("calls the unauthorized handler on 401", async () => {
    const onUnauthorized = vi.fn();
    configureApiClient({ onUnauthorized });
    fetchMock.mockResolvedValue(json(401, envelope("not_authenticated")));
    await expect(apiFetch("/me")).rejects.toBeInstanceOf(ApiError);
    expect(onUnauthorized).toHaveBeenCalledOnce();
  });
});

describe("retries (build plan §6.8)", () => {
  it("retries reads on network errors, then succeeds", async () => {
    fetchMock
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValue(json(200, { ok: true }));
    await expect(apiFetch("/orders/")).resolves.toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(sleep.mock.calls.map((c) => (c as unknown[])[0])).toEqual([300, 600]);
  });

  it("retries an idempotent write with the SAME key", async () => {
    fetchMock
      .mockResolvedValueOnce(json(503, {}))
      .mockResolvedValue(json(201, { id: 1 }));
    await apiFetch("/payments", { method: "POST", body: {}, idempotencyKey: "pay-1" });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(headers(0)["Idempotency-Key"]).toBe("pay-1");
    expect(headers(1)["Idempotency-Key"]).toBe("pay-1");
  });

  it("never retries a write without an idempotency key", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    const err = (await apiFetch("/x", { method: "POST", body: {} }).catch((e) => e)) as ApiError;
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(err.code).toBe("network_error");
    expect(err.status).toBe(0);
  });

  it("gives up after 3 retries", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(apiFetch("/orders/")).rejects.toMatchObject({ code: "network_error" });
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });

  it("does not retry business errors such as 409", async () => {
    fetchMock.mockResolvedValue(json(409, envelope("invalid_transition")));
    await expect(
      apiFetch("/orders/1/place", { method: "POST", idempotencyKey: "k" }),
    ).rejects.toMatchObject({ code: "invalid_transition" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("reports a timeout distinctly", async () => {
    fetchMock.mockImplementation(
      (_url: string, opts: RequestInit) =>
        new Promise((_resolve, reject) => {
          opts.signal!.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
        }),
    );
    const err = (await apiFetch("/x", { timeoutMs: 5, retries: 0 }).catch((e) => e)) as ApiError;
    expect(err.code).toBe("timeout");
  });
});
