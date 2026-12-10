import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { configureApiClient } from "@/lib/api/client";
import type { Order } from "@/lib/orders/api";
import { BillDialog } from "./BillDialog";

let canComp = true;
vi.mock("@/components/session/SessionProvider", () => ({ useCan: () => canComp }));

const fetchMock = vi.fn();
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const OUTLET = "11111111-1111-1111-1111-111111111111";
const MANAGER = "22222222-2222-2222-2222-222222222222";

const order = { public_id: "o1", outlet: OUTLET, order_no: 23, status: "SERVED", items: [], tickets: [] } as unknown as Order;

/** What the server would say for 660.00 with an optional percent discount. */
function bill(pct = 0, limit = "10.00") {
  const discount = (660 * pct) / 100;
  const taxable = 660 - discount;
  const tax = Math.round(taxable * 2.5) / 100;
  const total = Math.round(taxable + 2 * tax);
  const money = (n: number) => n.toFixed(2);
  return {
    bill_type: "TAX_INVOICE",
    prices_include_tax: false,
    lines: [{ order_item: "l1", name: "Paneer", variant_name: "", quantity: "2.000", unit_price: "330.00", gross: "660.00" }],
    subtotal: "660.00",
    discount_total: money(discount),
    order_discount_total: money(discount),
    discount_pct: money(pct),
    discount_limit_pct: limit,
    needs_approval: pct > Number(limit),
    taxable_total: money(taxable),
    service_charge_pct: "0.0000",
    service_charge: "0.00",
    service_charge_tax: "0.00",
    service_charge_removable: true,
    taxes: [
      { component: "CGST", rate: "2.5000", taxable: money(taxable), amount: money(tax) },
      { component: "SGST", rate: "2.5000", taxable: money(taxable), amount: money(tax) },
    ],
    tax_total: money(2 * tax),
    total_before_round: money(taxable + 2 * tax),
    round_off: money(total - (taxable + 2 * tax)),
    grand_total: money(total),
  };
}

const posts = (path: string) =>
  fetchMock.mock.calls.filter(([url, init]) => url === path && (init as RequestInit | undefined)?.method === "POST") as [string, RequestInit][];
const body = (call: [string, RequestInit]) => JSON.parse(call[1].body as string);
const key = (call: [string, RequestInit]) => (call[1].headers as Record<string, string>)["Idempotency-Key"];

beforeEach(() => {
  canComp = true;
  fetchMock.mockReset();
  document.cookie = "csrftoken=abc";
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch, onUnauthorized: null });
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.setAttribute("open", "");
  };
});

describe("BillDialog", () => {
  it("shows the server's totals and issues the bill once", async () => {
    fetchMock.mockImplementation((url: string, init?: RequestInit) => {
      if (url === "/api/v1/orders/o1/bill-preview") {
        const pct = Number(JSON.parse(init!.body as string).discount?.value ?? 0);
        return Promise.resolve(json(200, bill(pct)));
      }
      if (url === "/api/v1/orders/o1/invoice") {
        return Promise.resolve(
          json(201, { public_id: "i1", outlet: OUTLET, invoice_no: "DRV/2627/00012", grand_total: "624.00", amount_due: "624.00", status: "ISSUED" }),
        );
      }
      if (url === `/api/v1/outlets/${OUTLET}/settings/`) return Promise.resolve(json(200, { payment_methods: ["CASH", "UPI"] }));
      throw new Error(`unexpected ${url}`);
    });
    const onIssued = vi.fn();
    render(<BillDialog order={order} open onClose={() => {}} onIssued={onIssued} />);

    expect(await screen.findByRole("button", { name: "Generate bill · ₹693.00" })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Type"), { target: { value: "PERCENT" } });
    fireEvent.change(screen.getByLabelText("Percent"), { target: { value: "10" } });
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "Regular guest" } });
    expect(await screen.findByRole("button", { name: "Generate bill · ₹624.00" })).toBeInTheDocument();
    expect(screen.getByText("Discount (10.00%)")).toBeInTheDocument();
    expect(screen.queryByText("Manager approval")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Generate bill/ }));
    await waitFor(() => expect(onIssued).toHaveBeenCalled());
    expect(await screen.findByText(/Bill DRV\/2627\/00012 issued/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Print bill" })).toBeInTheDocument();
    // Payment can be taken straight away (Sprint 4.3).
    expect(await screen.findByRole("button", { name: "Take ₹624.00" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "UPI" })).toBeInTheDocument();
    const [issued] = posts("/api/v1/orders/o1/invoice");
    expect(body(issued!)).toEqual({
      discount: { kind: "PERCENT", value: "10", reason: "Regular guest" },
      remove_service_charge: false,
    });
    expect(key(issued!)).toBeTruthy();
  });

  it("asks for a manager's PIN above the cashier's limit and retries with the same key", async () => {
    let attempt = 0;
    fetchMock.mockImplementation((url: string, init?: RequestInit) => {
      if (url.startsWith("/api/v1/approvals/approvers")) {
        return Promise.resolve(json(200, { count: 1, next: null, previous: null, results: [{ public_id: MANAGER, full_name: "Meera", role: "MANAGER" }] }));
      }
      if (url === "/api/v1/orders/o1/bill-preview") {
        const pct = Number(JSON.parse(init!.body as string).discount?.value ?? 0);
        return Promise.resolve(json(200, bill(pct)));
      }
      attempt += 1;
      if (attempt === 1) {
        return Promise.resolve(
          json(403, { error: { code: "approval_required", message: "Wrong PIN.", details: { permission: "billing.discount.above_limit", reason: "invalid_pin", attempts_left: 4 } } }),
        );
      }
      return Promise.resolve(json(201, { public_id: "i1", invoice_no: "DRV/2627/00013", grand_total: "589.00", amount_due: "0.00", status: "PAID" }));
    });
    render(<BillDialog order={order} open onClose={() => {}} onIssued={() => {}} />);
    await screen.findByRole("button", { name: /Generate bill · / });
    fireEvent.change(screen.getByLabelText("Type"), { target: { value: "PERCENT" } });
    fireEvent.change(screen.getByLabelText("Percent"), { target: { value: "15" } });
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "Birthday" } });

    expect(await screen.findByText("This discount is above your limit. A manager must approve it.")).toBeInTheDocument();
    fireEvent.change(await screen.findByLabelText("Their PIN"), { target: { value: "0000" } });
    fireEvent.click(screen.getByRole("button", { name: /Generate bill/ }));
    expect(await screen.findByText("Wrong PIN.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Their PIN"), { target: { value: "1357" } });
    fireEvent.click(screen.getByRole("button", { name: /Generate bill/ }));
    expect(await screen.findByText(/Bill DRV\/2627\/00013 issued/)).toBeInTheDocument();

    const [first, second] = posts("/api/v1/orders/o1/invoice");
    expect(body(second!).approval).toEqual({ approver_id: MANAGER, pin: "1357" });
    expect(key(second!)).toBe(key(first!));
  });

  it("explains why an order can't be billed yet", async () => {
    fetchMock.mockResolvedValue(
      json(409, { error: { code: "invalid_transition", message: "1 item(s) haven't gone to the kitchen yet. Send them or remove them before billing.", details: {} } }),
    );
    render(<BillDialog order={order} open onClose={() => {}} onIssued={() => {}} />);
    expect(await screen.findByText(/haven't gone to the kitchen yet/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate bill" })).toBeDisabled();
  });

  it("issues a complimentary bill with a reason and a manager's PIN", async () => {
    canComp = false;
    fetchMock.mockImplementation((url: string) => {
      if (url.startsWith("/api/v1/approvals/approvers")) {
        return Promise.resolve(json(200, { count: 1, next: null, previous: null, results: [{ public_id: MANAGER, full_name: "Meera", role: "MANAGER" }] }));
      }
      if (url === "/api/v1/orders/o1/bill-preview") return Promise.resolve(json(200, bill()));
      if (url === "/api/v1/orders/o1/invoice") {
        return Promise.resolve(
          json(201, { public_id: "i1", outlet: OUTLET, invoice_no: "DRV/2627/00014", grand_total: "0.00", amount_due: "0.00", status: "PAID", is_complimentary: true }),
        );
      }
      throw new Error(`unexpected ${url}`);
    });
    render(<BillDialog order={order} open onClose={() => {}} onIssued={() => {}} />);
    await screen.findByRole("button", { name: /Generate bill · / });
    fireEvent.click(screen.getByRole("switch", { name: /Complimentary/ }));
    expect(screen.queryByLabelText("Type")).not.toBeInTheDocument();
    const issue = screen.getByRole("button", { name: "Issue complimentary bill · ₹0.00" });
    expect(issue).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Why is it complimentary?"), { target: { value: "Owner's guest" } });
    fireEvent.change(await screen.findByLabelText("Their PIN"), { target: { value: "1357" } });
    fireEvent.click(issue);
    expect(await screen.findByText(/Bill DRV\/2627\/00014 issued: ₹0.00 \(nothing to pay\)/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Take/ })).not.toBeInTheDocument();
    const [sent] = posts("/api/v1/orders/o1/invoice");
    expect(body(sent!)).toEqual({ complimentary_reason: "Owner's guest", approval: { approver_id: MANAGER, pin: "1357" } });
  });
});
