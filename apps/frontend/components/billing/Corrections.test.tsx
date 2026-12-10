import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { configureApiClient } from "@/lib/api/client";
import type { Invoice } from "@/lib/billing/api";
import { RefundDialog, VoidInvoiceDialog } from "./Corrections";

let canVoid = false;
vi.mock("@/components/session/SessionProvider", () => ({ useCan: () => canVoid }));

const fetchMock = vi.fn();
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const OUTLET = "11111111-1111-1111-1111-111111111111";
const MANAGER = "22222222-2222-2222-2222-222222222222";
const APPROVERS = { count: 1, next: null, previous: null, results: [{ public_id: MANAGER, full_name: "Meera", role: "MANAGER" }] };

const invoice = {
  public_id: "i1",
  outlet: OUTLET,
  invoice_no: "DRV/2627/00012",
  grand_total: "624.00",
  amount_paid: "624.00",
  amount_due: "0.00",
  status: "PAID",
  lines: [
    { line_no: 1, name: "Paneer", variant_name: "", quantity: "2.000" },
    { line_no: 2, name: "Naan", variant_name: "", quantity: "4.000" },
  ],
  payments: [],
  credit_notes: [],
} as unknown as Invoice;

const posts = (path: string) =>
  fetchMock.mock.calls.filter(([url, init]) => url === path && (init as RequestInit | undefined)?.method === "POST") as [string, RequestInit][];
const body = (call: [string, RequestInit]) => JSON.parse(call[1].body as string);

beforeEach(() => {
  canVoid = false;
  fetchMock.mockReset();
  document.cookie = "csrftoken=abc";
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch, onUnauthorized: null });
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.setAttribute("open", "");
  };
});

describe("RefundDialog", () => {
  it("previews a refund by line and issues the credit note with a manager's PIN", async () => {
    fetchMock.mockImplementation((url: string) => {
      if (url.startsWith("/api/v1/approvals/approvers")) return Promise.resolve(json(200, APPROVERS));
      if (url === "/api/v1/invoices/i1/credit-note-preview") {
        return Promise.resolve(
          json(200, {
            parts: [{ part: "LINE", line_no: 1, name: "Paneer", quantity: "1.000", taxable: "225.00", tax: "11.26", total: "236.26" }],
            taxable_total: "225.00",
            tax_total: "11.26",
            round_off: "0.00",
            total: "236.26",
            refundable: "624.00",
            refund_paid: "236.26",
          }),
        );
      }
      if (url === "/api/v1/invoices/i1/credit-notes") {
        return Promise.resolve(
          json(201, { public_id: "c1", credit_note_no: "DRVC/2627/00001", total: "236.26", refund_paid: "236.26", refund_method: "CASH" }),
        );
      }
      throw new Error(`unexpected ${url}`);
    });
    const onDone = vi.fn();
    render(<RefundDialog invoice={invoice} open onClose={() => {}} onDone={onDone} />);
    fireEvent.click(screen.getByRole("radio", { name: "Some items" }));
    fireEvent.change(screen.getByLabelText("Refund qty, line 1"), { target: { value: "1" } });
    expect(await screen.findByRole("button", { name: "Refund ₹236.26" })).toBeDisabled();
    expect(screen.getByText("GST reversed").nextSibling).toHaveTextContent("₹11.26");

    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "Too spicy" } });
    fireEvent.change(await screen.findByLabelText("Their PIN"), { target: { value: "1357" } });
    fireEvent.click(screen.getByRole("button", { name: "Refund ₹236.26" }));

    expect(await screen.findByText(/Credit note DRVC\/2627\/00001 for ₹236.26: give back ₹236.26 by Cash/)).toBeInTheDocument();
    expect(onDone).toHaveBeenCalledTimes(1);
    const [sent] = posts("/api/v1/invoices/i1/credit-notes");
    expect(body(sent!)).toEqual({
      mode: "LINES",
      refund_method: "CASH",
      lines: [{ line_no: 1, quantity: "1" }],
      reason: "Too spicy",
      approval: { approver_id: MANAGER, pin: "1357" },
    });
  });
});

describe("VoidInvoiceDialog", () => {
  it("voids with a reason and no PIN for a user who may void", async () => {
    canVoid = true;
    fetchMock.mockResolvedValue(json(200, { ...invoice, status: "VOIDED", amount_paid: "0.00" }));
    const onDone = vi.fn();
    const unpaid = { ...invoice, amount_paid: "0.00", amount_due: "624.00", status: "ISSUED" } as Invoice;
    render(<VoidInvoiceDialog invoice={unpaid} open onClose={() => {}} onDone={onDone} />);
    expect(screen.queryByLabelText("Their PIN")).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: "Wrong table" } });
    fireEvent.click(screen.getByRole("button", { name: /Void/ }));
    await vi.waitFor(() => expect(onDone).toHaveBeenCalled());
    const [sent] = posts("/api/v1/invoices/i1/void");
    expect(body(sent!)).toMatchObject({ reason: "Wrong table", then: "REBILL" });
  });
});
