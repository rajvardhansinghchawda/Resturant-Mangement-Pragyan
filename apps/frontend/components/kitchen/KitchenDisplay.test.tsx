import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { configureApiClient } from "@/lib/api/client";
import { KitchenDisplay } from "./KitchenDisplay";

vi.mock("@/components/session/SessionProvider", () => ({ useCan: () => true }));

const fetchMock = vi.fn();
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const page = (results: unknown[]) => ({ count: results.length, next: null, previous: null, results });
const OUTLET = "11111111-1111-1111-1111-111111111111";

const ticket = (id: string, kot: number, status: string, minutesOld: number) => ({
  public_id: id,
  order: "o1",
  order_no: 42,
  order_type: "DINE_IN",
  order_notes: "",
  customer_name: "",
  table_code: "T4",
  outlet: OUTLET,
  station: "s1",
  station_name: "Tandoor",
  kot_no: kot,
  kind: "NEW",
  status,
  printed_count: 0,
  sent_by: "Waiter Person",
  created_at: new Date(Date.now() - (minutesOld + 0.5) * 60_000).toISOString(),
  preparing_at: null,
  ready_at: null,
  done_at: null,
  lines: [{ name: "Butter Naan", variant_name: "", modifiers: [], quantity: "3.000", notes: "well done", cancelled: false }],
});

let statusAnswer: Response;

beforeEach(() => {
  fetchMock.mockReset();
  statusAnswer = json(200, {});
  fetchMock.mockImplementation((url: string, init?: RequestInit) => {
    if (url.startsWith("/api/v1/outlets/?")) return Promise.resolve(json(200, page([{ public_id: OUTLET, name: "Vijaynagar" }])));
    if (url.includes("/settings/")) return Promise.resolve(json(200, { kot_age_amber_min: 10, kot_age_red_min: 20 }));
    if (url.startsWith("/api/v1/stations/")) return Promise.resolve(json(200, page([{ public_id: "s1", name: "Tandoor", is_active: true }])));
    if (url.endsWith("/status") && init?.method === "POST") return Promise.resolve(statusAnswer);
    return Promise.resolve(json(200, page([ticket("t1", 1, "PREPARING", 3), ticket("t2", 2, "NEW", 25)])));
  });
  document.cookie = "csrftoken=abc";
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch, onUnauthorized: null, sleep: () => Promise.resolve() });
});

describe("KitchenDisplay", () => {
  it("lists live tickets with their age and moves one a step per tap", async () => {
    render(<KitchenDisplay />);
    expect(await screen.findByText("KOT 1 · #42")).toBeInTheDocument();
    expect(screen.getAllByText("3 × Butter Naan")).toHaveLength(2);
    expect(screen.getByText("25 min")).toHaveClass("text-red");
    fireEvent.click(screen.getByRole("button", { name: "Ready" }));
    await waitFor(() => {
      const post = fetchMock.mock.calls.find(([url, init]) => String(url).endsWith("/t1/status") && (init as RequestInit)?.method === "POST");
      expect(post).toBeDefined();
      expect(JSON.parse(post![1].body as string)).toEqual({ status: "READY" });
    });
  });

  it("tells the second cook the ticket is already ready (O6)", async () => {
    statusAnswer = json(409, { error: { code: "invalid_transition", message: "This ticket is already ready.", details: { current_status: "READY" } } });
    render(<KitchenDisplay />);
    fireEvent.click(await screen.findByRole("button", { name: "Ready" }));
    expect(await screen.findByText(/KOT 1: This ticket is already ready\. The screen has been refreshed\./)).toBeInTheDocument();
  });

  it("keeps the last tickets on screen and says so when the connection drops", async () => {
    render(<KitchenDisplay />);
    await screen.findByText("KOT 1 · #42");
    fetchMock.mockImplementation((url: string) => {
      if (url.startsWith("/api/v1/kitchen/")) return Promise.reject(new TypeError("Failed to fetch"));
      return Promise.resolve(json(200, page([])));
    });
    fireEvent(document, new Event("visibilitychange")); // forces a read now
    expect(await screen.findByText(/Connection lost/)).toBeInTheDocument();
    expect(screen.getByText("KOT 1 · #42")).toBeInTheDocument();
  });
});
