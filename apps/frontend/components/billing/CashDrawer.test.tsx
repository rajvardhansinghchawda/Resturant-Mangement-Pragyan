import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { configureApiClient } from "@/lib/api/client";
import type { CashierSession } from "@/lib/billing/api";
import { DrawerDetail, beyondLimit, varianceOf } from "./CashDrawer";

let manages = false;
vi.mock("@/components/session/SessionProvider", () => ({ useCan: () => manages }));

const fetchMock = vi.fn();
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const OUTLET = "11111111-1111-1111-1111-111111111111";
const MANAGER = "22222222-2222-2222-2222-222222222222";
const CLOSE = "/api/v1/cash-sessions/s1/close";

/** The §11 example: 1000 float + 500 cash - 100 refund + 200 in - 480 out = 1120 expected. */
const session: CashierSession = {
  public_id: "s1",
  outlet: OUTLET,
  outlet_name: "Main outlet",
  user_name: "Cashier Person",
  is_mine: true,
  business_date: "2026-12-10",
  status: "OPEN",
  opened_at: "2026-12-10T04:30:00Z",
  opening_cash: "1000.00",
  closed_at: null,
  expected_cash: "1120.00",
  counted_cash: null,
  variance: null,
  variance_limit: "100.00",
  notes: "",
  totals: {
    opening_cash: "1000.00",
    pay_ins: "200.00",
    pay_outs: "480.00",
    payment_count: 2,
    cash_payments: "500.00",
    cash_refunds: "100.00",
    expected_cash: "1120.00",
    by_method: [
      { method: "CASH", payments: "500.00", refunds: "100.00", net: "400.00" },
      { method: "UPI", payments: "300.00", refunds: "0.00", net: "300.00" },
    ],
  },
  movements: [],
  version: 3,
};

const posts = (path: string) =>
  fetchMock.mock.calls.filter(([url, init]) => url === path && (init as RequestInit | undefined)?.method === "POST") as [string, RequestInit][];
const body = (call: [string, RequestInit]) => JSON.parse(call[1].body as string);

beforeEach(() => {
  manages = false;
  fetchMock.mockReset();
  document.cookie = "csrftoken=abc";
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch, onUnauthorized: null });
});

describe("variance helpers", () => {
  it("is counted minus expected, and past the limit either way", () => {
    expect(varianceOf("1120.00", "")).toBeNull();
    expect(varianceOf("1120.00", "abc")).toBeNull();
    expect(varianceOf("1120.00", "1120")).toBe("0.00");
    expect(varianceOf("1120.00", "970")).toBe("-150.00");
    expect(varianceOf("1120.00", "1130.50")).toBe("10.50");
    expect(beyondLimit("-150.00", "100.00")).toBe(true);
    expect(beyondLimit("100.00", "100.00")).toBe(false);
    expect(beyondLimit("-100.01", "100.00")).toBe(true);
  });
});

describe("DrawerDetail", () => {
  it("shows the expected cash and closes a matching count without a PIN", async () => {
    fetchMock.mockResolvedValue(json(200, { ...session, status: "CLOSED", counted_cash: "1120.00", variance: "0.00", version: 4 }));
    render(<DrawerDetail session={session} onChanged={() => {}} />);
    expect(screen.getByTestId("expected-cash")).toHaveTextContent("₹1,120.00");
    expect(screen.getByText("UPI").nextSibling).toHaveTextContent("₹300.00");

    const close = screen.getByRole("button", { name: "Close drawer" });
    expect(close).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Cash counted"), { target: { value: "1120" } });
    expect(screen.getByTestId("variance")).toHaveTextContent("Matches the expected cash.");
    expect(screen.queryByLabelText("Their PIN")).not.toBeInTheDocument();
    fireEvent.click(close);
    expect(await screen.findByText("Closed")).toBeInTheDocument();
    expect(body(posts(CLOSE)[0]!)).toEqual({ counted_cash: "1120", notes: "" });
  });

  it("asks for a note and a manager's PIN when the count is short by more than the limit", async () => {
    fetchMock.mockImplementation((url: string) => {
      if (url.startsWith("/api/v1/approvals/approvers")) {
        return Promise.resolve(json(200, { count: 1, next: null, previous: null, results: [{ public_id: MANAGER, full_name: "Meera", role: "MANAGER" }] }));
      }
      if (url === CLOSE) {
        return Promise.resolve(json(200, { ...session, status: "CLOSED", counted_cash: "970.00", variance: "-150.00", notes: "Gave change twice", version: 4 }));
      }
      throw new Error(`unexpected ${url}`);
    });
    render(<DrawerDetail session={session} onChanged={() => {}} />);
    fireEvent.change(screen.getByLabelText("Cash counted"), { target: { value: "970" } });
    expect(screen.getByTestId("variance")).toHaveTextContent("Short by ₹150.00");
    expect(screen.getByRole("button", { name: "Close drawer" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Notes (required)"), { target: { value: "Gave change twice" } });
    fireEvent.change(await screen.findByLabelText("Their PIN"), { target: { value: "1357" } });
    fireEvent.click(screen.getByRole("button", { name: "Close drawer" }));

    expect(await screen.findByText("-₹150.00")).toBeInTheDocument();
    expect(body(posts(CLOSE)[0]!)).toEqual({
      counted_cash: "970",
      notes: "Gave change twice",
      approval: { approver_id: MANAGER, pin: "1357" },
    });
  });

  it("lets a manager close a short drawer with a note and no PIN", async () => {
    manages = true;
    render(<DrawerDetail session={session} onChanged={() => {}} />);
    fireEvent.change(screen.getByLabelText("Cash counted"), { target: { value: "970" } });
    expect(screen.queryByLabelText("Their PIN")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Notes (required)")).toBeInTheDocument();
  });
});
