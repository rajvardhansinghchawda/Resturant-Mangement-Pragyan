import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { configureApiClient } from "@/lib/api/client";
import { businessToday, type DayEnd } from "@/lib/reports/api";
import { DayEndScreen } from "./DayEndScreen";
import { ZSlip } from "./ZSlip";

vi.mock("@/components/session/SessionProvider", () => ({ useCan: () => true }));

const fetchMock = vi.fn();
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const OUTLET = "11111111-1111-1111-1111-111111111111";
const ORDER = "22222222-2222-2222-2222-222222222222";

const day = (over: Partial<DayEnd> = {}): DayEnd => ({
  business_date: businessToday(),
  outlet_name: "Main",
  status: "OPEN",
  summary: {
    sales: {
      gross: "280.00", discounts: "0.00", complimentary: "0.00", net: "280.00", tax: "14.00",
      service_charge: "0.00", round_off: "0.00", total_billed: "294.00", outstanding: "0.00",
      aov: "280.00", invoices: 1, paid_invoices: 1, outstanding_count: 0,
    },
    first_invoice_no: "MAIN/2627/00001",
    last_invoice_no: "MAIN/2627/00001",
    tax: [{ component: "CGST", rate: "2.5", taxable: "280.00", amount: "7.00" }],
    discounted_bills: 0,
    complimentary_bills: 0,
    voids: { count: 0, total: "0.00" },
    cancelled_after_kot: { count: 0, total: "0.00" },
    refunds: { count: 0, total: "0.00" },
    payments: [{ method: "CASH", received: "294.00", refunded: "0.00", net: "294.00" }],
    collections: "294.00",
    from_other_sessions: [],
    cash_sessions: [],
    cash_variance: "0.00",
    top_items: [{ name: "Paneer Tikka", quantity: "1.000", net: "250.00" }],
    kitchen: { tickets: 1, average_prep_minutes: null },
  },
  blockers: { open_sessions: [], open_orders: [] },
  close: null,
  changes: [],
  ...over,
});

let current: DayEnd;
beforeEach(() => {
  window.localStorage.clear();
  document.cookie = "csrftoken=abc";
  fetchMock.mockReset();
  fetchMock.mockImplementation(async (url: string) => {
    if (url.startsWith("/api/v1/outlets/")) {
      return json(200, { count: 1, next: null, previous: null, results: [{ public_id: OUTLET, name: "Main" }] });
    }
    if (url === "/api/v1/day-end/close") return json(201, { ...current, status: "CLOSED" });
    return json(200, current);
  });
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch, onUnauthorized: null });
});

describe("DayEndScreen", () => {
  it("will not close until every open order has a reason, then sends it", async () => {
    current = day({
      blockers: {
        open_sessions: [],
        open_orders: [{ order: ORDER, order_no: 7, status: "SERVED", order_type: "DINE_IN", table: "T1", on_hold: false }],
      },
    });
    render(<DayEndScreen />);
    const button = await screen.findByRole("button", { name: "Close the day" });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Why order 7 at table T1 stays open"), { target: { value: "Still eating" } });
    expect(button).toBeEnabled();
    fireEvent.click(button);
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => url === "/api/v1/day-end/close")).toBe(true));
    const [, init] = fetchMock.mock.calls.find(([url]) => url === "/api/v1/day-end/close") as [string, RequestInit];
    expect(JSON.parse(init.body as string).carry_over).toEqual([{ order: ORDER, reason: "Still eating" }]);
    expect((init.headers as Record<string, string>)["Idempotency-Key"]).toBeTruthy();
  });

  it("is blocked by an open cash drawer", async () => {
    current = day({ blockers: { open_sessions: [{ session: "s1", cashier: "Asha" }], open_orders: [] } });
    render(<DayEndScreen />);
    expect(await screen.findByRole("button", { name: "Close the day" })).toBeDisabled();
    expect(screen.getByRole("alert")).toHaveTextContent("Close these cash drawers first: Asha.");
  });
});

describe("ZSlip", () => {
  it("prints the totals and says when the day was revised after close", () => {
    render(
      <ZSlip
        paper="80"
        day={day({ status: "CLOSED", duplicate: true, changes: [{ label: "Total billed", at_close: "588.00", now: "294.00" }] })}
      />,
    );
    const slip = screen.getByTestId("z-slip");
    expect(slip).toHaveTextContent("DUPLICATE");
    expect(slip).toHaveTextContent("REVISED AFTER CLOSE");
    expect(slip).toHaveTextContent("Total billed: was 588.00, now 294.00");
    expect(slip).toHaveTextContent("TOTAL BILLED₹294.00");
  });
});
