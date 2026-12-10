import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { configureApiClient } from "@/lib/api/client";
import { PosScreen } from "./PosScreen";

vi.mock("@/components/session/SessionProvider", () => ({ useCan: () => true }));

const fetchMock = vi.fn();
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const page = (results: unknown[]) => ({ count: results.length, next: null, previous: null, results });
const OUTLET = "11111111-1111-1111-1111-111111111111";
const TABLE = "33333333-3333-3333-3333-333333333333";

const naan = {
  id: "naan",
  name: "Butter Naan",
  short_code: "BN",
  food_type: "VEG",
  price: "40.00",
  is_available: true,
  station: null,
  tax_category: "t",
  hsn_sac: "996331",
  allow_fractional_qty: false,
  variants: [],
  modifier_groups: [],
};
const menu = {
  outlet: OUTLET,
  revision: 1,
  business_date: "2026-12-09",
  generated_at: "2026-12-09T10:00:00Z",
  registration_type: "REGULAR",
  prices_include_tax: false,
  stations: [],
  tax_categories: [],
  modifier_groups: [],
  categories: [{ id: "c", name: "Breads", items: [naan] }],
};
const floor = {
  outlet: OUTLET,
  areas: [{ public_id: "a", name: "Hall", tables: [{ public_id: TABLE, code: "T1", seats: 4, state: "FREE", order: null }] }],
};

function order(id: string, over: Record<string, unknown> = {}) {
  return {
    public_id: id,
    outlet: OUTLET,
    order_no: null,
    order_type: "DINE_IN",
    table: TABLE,
    table_code: "T1",
    status: "DRAFT",
    is_on_hold: false,
    version: 1,
    subtotal: "0.00",
    items: [],
    tickets: [],
    ...over,
  };
}

const posts = (suffix: string) =>
  fetchMock.mock.calls.filter(([url, init]) => String(url).endsWith(suffix) && (init as RequestInit | undefined)?.method === "POST") as [
    string,
    RequestInit,
  ][];
const keyOf = (call: [string, RequestInit]) => (call[1].headers as Record<string, string>)["Idempotency-Key"];

let placeFails = true;

beforeEach(() => {
  placeFails = true;
  window.localStorage.clear();
  fetchMock.mockReset();
  fetchMock.mockImplementation((url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    if (url.startsWith("/api/v1/outlets/")) return Promise.resolve(json(200, page([{ public_id: OUTLET, name: "Vijaynagar" }])));
    if (url.startsWith("/api/v1/menu/pos-menu/")) return Promise.resolve(json(200, menu));
    if (url.startsWith("/api/v1/floor/")) return Promise.resolve(json(200, floor));
    if (url.startsWith("/api/v1/orders/?")) return Promise.resolve(json(200, page([])));
    if (method === "POST" && url === "/api/v1/orders/") {
      const body = JSON.parse(init!.body as string) as { public_id: string };
      return Promise.resolve(json(201, order(body.public_id)));
    }
    const id = url.split("/")[4]!;
    if (url.endsWith("/items/")) {
      return Promise.resolve(json(200, order(id, { version: 2, subtotal: "80.00" })));
    }
    if (url.endsWith("/place")) {
      if (placeFails) return Promise.reject(new TypeError("Failed to fetch"));
      return Promise.resolve(
        json(200, order(id, { status: "PLACED", order_no: 12, version: 3, tickets: [{ public_id: "t1", kot_no: 1, kind: "NEW", status: "NEW", station_name: "Kitchen", created_at: "" }] })),
      );
    }
    return Promise.resolve(json(404, { error: { code: "not_found", message: "Not found.", details: {} } }));
  });
  document.cookie = "csrftoken=abc";
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch, onUnauthorized: null, sleep: () => Promise.resolve() });
});

describe("PosScreen", () => {
  it("takes a dine-in order and survives a failed send without duplicating anything", async () => {
    render(<PosScreen />);
    fireEvent.click(await screen.findByRole("button", { name: /T1/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Butter Naan/ }));
    fireEvent.click(screen.getByRole("button", { name: "One more Butter Naan" }));
    expect(screen.getAllByText("₹80.00")).toHaveLength(2); // the line and the total

    fireEvent.click(screen.getByRole("button", { name: "Send to kitchen" }));
    expect(await screen.findByText(/Nothing was lost: tap again to retry/)).toBeInTheDocument();
    expect(posts("/api/v1/orders/")).toHaveLength(1);
    expect(posts("/items/")).toHaveLength(1);

    placeFails = false;
    fireEvent.click(screen.getByRole("button", { name: "Send to kitchen" }));
    expect(await screen.findByText(/Order #12 sent to the kitchen/)).toBeInTheDocument();
    // The order and its lines were created once; the place retried with the same key.
    expect(posts("/api/v1/orders/")).toHaveLength(1);
    expect(posts("/items/")).toHaveLength(1);
    const places = posts("/place");
    expect(new Set(places.map(keyOf)).size).toBe(1);
    const create = JSON.parse(posts("/api/v1/orders/")[0]![1].body as string) as Record<string, unknown>;
    expect(create).toMatchObject({ outlet: OUTLET, order_type: "DINE_IN", table: TABLE });
    const items = JSON.parse(posts("/items/")[0]![1].body as string) as { add: unknown[] };
    expect(items.add).toEqual([{ menu_item: "naan", variant: null, modifiers: [], quantity: "2", notes: "" }]);
    await waitFor(() => expect(screen.getByRole("button", { name: "Print KOT" })).toBeInTheDocument());
  });

  it("keeps the cart in this browser across a reload", async () => {
    const { unmount } = render(<PosScreen />);
    fireEvent.click(await screen.findByRole("button", { name: /T1/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Butter Naan/ }));
    unmount();
    render(<PosScreen />);
    expect(await screen.findByRole("button", { name: "One more Butter Naan" })).toBeInTheDocument();
  });
});
