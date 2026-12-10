import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { configureApiClient } from "@/lib/api/client";
import type { Invoice } from "@/lib/billing/api";
import { PaymentForm } from "./PaymentForm";

const fetchMock = vi.fn();
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const OUTLET = "11111111-1111-1111-1111-111111111111";
const PAY = "/api/v1/invoices/i1/payments";

const invoice = {
  public_id: "i1",
  outlet: OUTLET,
  invoice_no: "DRV/2627/00012",
  grand_total: "356.00",
  amount_due: "356.00",
  status: "ISSUED",
} as unknown as Invoice;

const posts = (path: string) =>
  fetchMock.mock.calls.filter(([url, init]) => url === path && (init as RequestInit | undefined)?.method === "POST") as [string, RequestInit][];
const body = (call: [string, RequestInit]) => JSON.parse(call[1].body as string);
const key = (call: [string, RequestInit]) => (call[1].headers as Record<string, string>)["Idempotency-Key"];
const paid = (change: string) => ({
  invoice: { ...invoice, amount_paid: "356.00", amount_due: "0.00", status: "PAID" },
  payments: [],
  change,
});

beforeEach(() => {
  fetchMock.mockReset();
  document.cookie = "csrftoken=abc";
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch, onUnauthorized: null });
});

describe("PaymentForm", () => {
  it("splits a bill between cash and UPI and shows the change to give back", async () => {
    fetchMock.mockImplementation((url: string) => {
      if (url === `/api/v1/outlets/${OUTLET}/settings/`) return Promise.resolve(json(200, { payment_methods: ["CASH", "UPI"] }));
      if (url === PAY) return Promise.resolve(json(201, paid("300.00")));
      throw new Error(`unexpected ${url}`);
    });
    const onPaid = vi.fn();
    render(<PaymentForm invoice={invoice} onPaid={onPaid} />);
    expect(await screen.findByRole("radio", { name: "UPI" })).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "Card" })).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Amount"), { target: { value: "200" } });
    fireEvent.change(screen.getByLabelText("Cash handed over"), { target: { value: "500" } });
    expect(screen.getByTestId("change-preview")).toHaveTextContent("Change ₹300.00");
    expect(screen.getByText("Still to pay: ₹156.00")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Split: add a payment" }));
    expect(screen.getAllByLabelText("Amount")[1]).toHaveValue("156.00");
    expect(screen.getByRole("radiogroup", { name: "Method 2" })).toHaveTextContent("UPI");
    fireEvent.change(screen.getByLabelText("Reference (optional)"), { target: { value: "UTR 4411" } });
    fireEvent.click(screen.getByRole("button", { name: "Take ₹356.00" }));

    expect(await screen.findByTestId("change")).toHaveTextContent("Give back ₹300.00");
    expect(screen.getByText("Bill DRV/2627/00012 is paid.")).toBeInTheDocument();
    expect(onPaid).toHaveBeenCalledTimes(1);
    const [sent] = posts(PAY);
    expect(body(sent!)).toEqual({
      payments: [
        { method: "CASH", amount: "200", reference: "", note: "", tendered: "500" },
        { method: "UPI", amount: "156.00", reference: "UTR 4411", note: "" },
      ],
    });
    expect(key(sent!)).toBeTruthy();
  });

  it("opens the cashier's drawer when there is none and retries with the same key", async () => {
    let attempt = 0;
    fetchMock.mockImplementation((url: string) => {
      if (url === `/api/v1/outlets/${OUTLET}/settings/`) return Promise.resolve(json(200, { payment_methods: ["CASH"] }));
      if (url === "/api/v1/cash-sessions/") return Promise.resolve(json(201, { public_id: "s1", status: "OPEN" }));
      if (url === PAY) {
        attempt += 1;
        if (attempt === 1) {
          return Promise.resolve(
            json(409, { error: { code: "session_not_open", message: "Open your cash drawer before taking payment.", details: {} } }),
          );
        }
        return Promise.resolve(json(201, paid("0.00")));
      }
      throw new Error(`unexpected ${url}`);
    });
    render(<PaymentForm invoice={invoice} onPaid={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Take ₹356.00" }));
    expect(await screen.findByText("Open your cash drawer before taking payment.")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Cash in the drawer now"), { target: { value: "2000" } });
    fireEvent.click(screen.getByRole("button", { name: "Open drawer and take ₹356.00" }));
    expect(await screen.findByText("Bill DRV/2627/00012 is paid.")).toBeInTheDocument();

    const [opened] = posts("/api/v1/cash-sessions/");
    expect(body(opened!)).toEqual({ outlet: OUTLET, opening_cash: "2000" });
    const [first, second] = posts(PAY);
    await waitFor(() => expect(key(second!)).toBe(key(first!)));
  });

  it("warns when a non-cash payment is more than the bill", async () => {
    fetchMock.mockResolvedValue(json(200, { payment_methods: ["CASH", "UPI"] }));
    render(<PaymentForm invoice={invoice} onPaid={() => {}} />);
    fireEvent.click(await screen.findByRole("radio", { name: "UPI" }));
    fireEvent.change(screen.getByLabelText("Amount"), { target: { value: "400" } });
    expect(screen.getByText("Only cash can be more than the bill. Lower the last amount.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Take/ })).toBeDisabled();
  });
});
