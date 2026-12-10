import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { configureApiClient } from "@/lib/api/client";
import type { Count } from "@/lib/inventory/api";
import { CountSheet, varianceOf } from "./StockCounts";

vi.mock("@/components/session/SessionProvider", () => ({ useCan: () => false }));

const fetchMock = vi.fn();
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const OUTLET = "11111111-1111-1111-1111-111111111111";
const MANAGER = "22222222-2222-2222-2222-222222222222";

const line = (ingredient: string, name: string, system: string, counted: string | null = null) => ({
  ingredient,
  ingredient_name: name,
  category: "Dairy",
  base_uom: "g",
  system_qty_at_start: system,
  counted_qty: counted,
});
const count = (lines: ReturnType<typeof line>[], extra: Partial<Count> = {}): Count => ({
  public_id: "c1",
  outlet: OUTLET,
  outlet_name: "Vijaynagar",
  status: "OPEN",
  note: "",
  started_at: "2026-12-10T04:30:00Z",
  variance_value: "0.00",
  version: 1,
  lines_total: lines.length,
  lines_counted: lines.filter((l) => l.counted_qty !== null).length,
  lines,
  ...extra,
});
const posts = (path: string) =>
  fetchMock.mock.calls.filter(([url, init]) => url === path && (init as RequestInit | undefined)?.method === "POST") as [string, RequestInit][];

beforeEach(() => {
  fetchMock.mockReset();
  document.cookie = "csrftoken=abc";
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch, onUnauthorized: null });
});

it("variance is counted minus the system quantity", () => {
  expect(varianceOf("1000.000", "")).toBeNull();
  expect(varianceOf("1000.000", "990")).toBe("-10.000");
  expect(varianceOf("1000.000", "1000.5")).toBe("0.500");
  expect(varianceOf("0.100", "0.3")).toBe("0.200"); // no float noise
});

describe("CountSheet", () => {
  it("saves counts, then posts with a manager's PIN when asked", async () => {
    let current = count([line("i1", "Paneer", "1000.000"), line("i2", "Butter", "500.000")]);
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/inventory/counts/c1/entries")) {
        current = count([line("i1", "Paneer", "1000.000", "990.000"), line("i2", "Butter", "500.000")]);
        return json(200, current);
      }
      if (url.endsWith("/inventory/counts/c1/post")) {
        const body = JSON.parse(init!.body as string);
        if (!body.approval) return json(403, { error: { code: "approval_required", message: "Above the limit: a manager must approve.", details: {} } });
        current = { ...current, status: "POSTED", variance_value: "-3.80" };
        return json(200, current);
      }
      if (url.endsWith("/inventory/counts/c1/")) return json(200, current);
      if (url.includes("/approvals/approvers")) {
        return json(200, { count: 1, next: null, previous: null, results: [{ public_id: MANAGER, full_name: "Meera Manager", role: "MANAGER" }] });
      }
      throw new Error(`unexpected ${url}`);
    });
    const onChanged = vi.fn();
    render(<CountSheet id="c1" onChanged={onChanged} />);
    const [paneer] = await screen.findAllByLabelText("Counted (g)");
    fireEvent.change(paneer!, { target: { value: "990" } });
    expect(screen.getByText("· -10 g")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Post the count" })).toBeDisabled(); // save first
    fireEvent.click(screen.getByRole("button", { name: "Save counts" }));
    await waitFor(() => expect(screen.getByText("Counts saved.")).toBeInTheDocument());
    expect(JSON.parse(posts("/api/v1/inventory/counts/c1/entries")[0]![1].body as string)).toEqual({ entries: [{ ingredient: "i1", quantity: "990" }] });
    await waitFor(() => expect(screen.getByRole("button", { name: "Post the count" })).toBeEnabled()); // reloaded: 1 counted

    fireEvent.click(screen.getByRole("button", { name: "Post the count" }));
    await waitFor(() => expect(screen.getByLabelText("Their PIN")).toBeInTheDocument());
    await waitFor(() => expect(screen.getByLabelText("Approved by")).toHaveDisplayValue("Meera Manager (manager)"));
    fireEvent.change(screen.getByLabelText("Their PIN"), { target: { value: "4321" } });
    fireEvent.click(screen.getByRole("button", { name: "Post the count" }));
    await waitFor(() => expect(screen.getByText(/Posted\. Differences were booked as adjustments worth -₹3\.80/)).toBeInTheDocument());
    const [first, second] = posts("/api/v1/inventory/counts/c1/post");
    const key = (c: [string, RequestInit]) => (c[1].headers as Record<string, string>)["Idempotency-Key"];
    expect(key(first!)).toBe(key(second!)); // one action, one key
    expect(JSON.parse(second![1].body as string)).toEqual({ approval: { approver_id: MANAGER, pin: "4321" } });
    expect(onChanged).toHaveBeenCalled();
  });
});
