/**
 * Bills and invoices (build plan Sprint 4.2, §10). Types come from the generated OpenAPI
 * schema; every amount is a string from the server and is only formatted here.
 *
 * - `previewBill` shows the bill as it would be issued now (nothing is saved).
 * - `issueInvoice` gives the bill its number. It carries an Idempotency-Key made when the
 *   bill screen opens, so "Generate bill" tapped twice, or retried on bad Wi-Fi, gives one
 *   invoice and one number (edge case B1).
 * - `printInvoice` counts a print; from the second print on the server says `duplicate`.
 */
import { apiFetch } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { STATES } from "@/lib/india";
import { parseMoney, toMoneyString } from "@/lib/money";
import type { Approval } from "@/lib/orders/api";

type S = components["schemas"];
export type BillPreview = S["BillPreview"];
export type Invoice = S["Invoice"];
export type InvoicePrint = S["InvoicePrint"];
export type InvoiceSummary = S["InvoiceSummary"];
export type OrderInvoice = S["OrderInvoice"];
export type InvoiceStatus = Invoice["status"];
export type DiscountKind = "PERCENT" | "FLAT";

export const DISCOUNT_ABOVE_LIMIT = "billing.discount.above_limit";

export type BillRequest = {
  discount?: { kind: DiscountKind; value: string; reason: string } | null;
  remove_service_charge?: boolean;
  /** Set to issue a complimentary bill (§10.8): total ₹0.00, paid at once. */
  complimentary_reason?: string;
};

export const previewBill = (orderId: string, body: BillRequest) =>
  apiFetch<BillPreview>(`/orders/${orderId}/bill-preview`, { method: "POST", body });

export const issueInvoice = (
  orderId: string,
  body: BillRequest & { approval?: Approval; device_id?: string | null },
  idempotencyKey: string,
) => apiFetch<Invoice>(`/orders/${orderId}/invoice`, { method: "POST", body, idempotencyKey, retries: 3 });

export const printInvoice = (id: string) => apiFetch<InvoicePrint>(`/invoices/${id}/print`, { method: "POST" });

export const invoicePaths = {
  invoice: (id: string) => `/invoices/${id}/`,
  invoices: (params: Record<string, string>) =>
    `/invoices/?${new URLSearchParams({ page_size: "50", ...params }).toString()}`,
};

export const INVOICE_STATUS_LABELS: Record<InvoiceStatus, string> = {
  ISSUED: "Unpaid",
  PARTIALLY_PAID: "Partly paid",
  PAID: "Paid",
  VOIDED: "Voided",
};

/**
 * The discount part of a bill request from what the cashier typed. An empty or zero
 * value means no discount, so the bill screen can send it on every change.
 */
export function discountBody(kind: DiscountKind | "", value: string, reason: string): BillRequest["discount"] {
  const trimmed = value.trim();
  if (!kind || !trimmed || !/^\d+(\.\d{1,2})?$/.test(trimmed) || Number(trimmed) === 0) return null;
  return { kind, value: trimmed, reason: reason.trim() };
}

/** "2.5000" -> "2.5", "18.0000" -> "18" (tax rates on the bill). */
export function formatRate(rate: string): string {
  return String(Number(rate));
}

const STATE_NAMES = new Map(STATES);

/** "23" -> "23-Madhya Pradesh", as printed after "Place of supply". */
export function placeOfSupply(code: string): string {
  if (!code) return "";
  const name = STATE_NAMES.get(code);
  return name ? `${code}-${name}` : code;
}

// --- Sprint 4.3-4.5: payments, voids, credit notes, the cash drawer ---------------------

export type Payment = S["Payment"];
export type PaymentResult = S["PaymentResult"];
export type PaymentMethod = Payment["method"];
export type Tender = S["TenderRequest"];
export type CreditNote = S["CreditNote"];
export type CreditNotePrint = S["CreditNotePrint"];
export type CreditNoteSummary = S["CreditNoteSummary"];
export type CreditPreview = S["CreditPreview"];
export type CreditMode = CreditNote["mode"];
export type CreditRequest = S["CreditRequestRequest"];
export type CashierSession = S["CashierSession"];
export type CashMovementKind = S["CashMovement"]["kind"];
export type CurrentSession = S["CurrentSession"];
export const OWN_DRAWER = "cash_session.own";

export const VOID_PERMISSION = "billing.void";
export const COMP_PERMISSION = "billing.complimentary";
export const MANAGE_DRAWERS = "cash_session.manage";

export const PAYMENT_METHOD_LABELS: Record<PaymentMethod, string> = {
  CASH: "Cash",
  UPI: "UPI",
  CARD: "Card",
  OTHER: "Other",
};

/** B22: a bill this big is probably a typo; the payment screen asks to check it. */
export const LARGE_BILL_WARNING = "100000.00";

export const payInvoice = (
  invoiceId: string,
  body: { payments: Tender[]; device_id?: string | null },
  idempotencyKey: string,
) =>
  apiFetch<PaymentResult>(`/invoices/${invoiceId}/payments`, { method: "POST", body, idempotencyKey, retries: 3 });

export const reversePayment = (paymentId: string, body: { reason: string; approval?: Approval }, idempotencyKey: string) =>
  apiFetch<Invoice>(`/payments/${paymentId}/reverse`, { method: "POST", body, idempotencyKey, retries: 3 });

export type VoidBody = { reason: string; then: "REBILL" | "END"; food_made?: boolean; approval?: Approval };

export const voidInvoice = (invoiceId: string, body: VoidBody, idempotencyKey: string) =>
  apiFetch<Invoice>(`/invoices/${invoiceId}/void`, { method: "POST", body, idempotencyKey, retries: 3 });

export const previewCreditNote = (invoiceId: string, body: CreditRequest) =>
  apiFetch<CreditPreview>(`/invoices/${invoiceId}/credit-note-preview`, { method: "POST", body });

export const issueCreditNote = (
  invoiceId: string,
  body: CreditRequest & { reason: string; approval?: Approval },
  idempotencyKey: string,
) => apiFetch<CreditNote>(`/invoices/${invoiceId}/credit-notes`, { method: "POST", body, idempotencyKey, retries: 3 });

export const printCreditNote = (id: string) =>
  apiFetch<CreditNotePrint>(`/credit-notes/${id}/print`, { method: "POST" });

export const openDrawer = (body: { outlet: string; opening_cash: string; device_id?: string | null }, idempotencyKey: string) =>
  apiFetch<CashierSession>("/cash-sessions/", { method: "POST", body, idempotencyKey, retries: 3 });

export const addCashMovement = (
  sessionId: string,
  body: { kind: CashMovementKind; amount: string; reason: string },
  idempotencyKey: string,
) => apiFetch<CashierSession>(`/cash-sessions/${sessionId}/movements`, { method: "POST", body, idempotencyKey, retries: 3 });

export const closeDrawer = (
  sessionId: string,
  body: { counted_cash: string; notes: string; approval?: Approval },
  idempotencyKey: string,
) => apiFetch<CashierSession>(`/cash-sessions/${sessionId}/close`, { method: "POST", body, idempotencyKey, retries: 3 });

export const cashPaths = {
  current: (outlet: string) => `/cash-sessions/current?outlet=${outlet}`,
  sessions: (params: Record<string, string>) =>
    `/cash-sessions/?${new URLSearchParams({ page_size: "50", ...params }).toString()}`,
  session: (id: string) => `/cash-sessions/${id}/`,
};

/** A money string the server will accept ("12", "12.5", "12.50"), or null. */
export function moneyInput(value: string): string | null {
  const trimmed = value.trim();
  return /^\d+(\.\d{1,2})?$/.test(trimmed) ? trimmed : null;
}

/** What the guest still owes after the tenders typed so far (never below zero). */
export function remainingAfter(due: string, amounts: string[]): string {
  const paise = amounts.reduce((sum, a) => sum - parseMoney(moneyInput(a) ?? "0"), parseMoney(due));
  return toMoneyString(paise > 0n ? paise : 0n);
}

/** Cash change: tendered - amount, or "0.00" when not enough was handed over. */
export function changeFor(amount: string, tendered: string): string {
  const a = moneyInput(amount);
  const t = moneyInput(tendered);
  if (!a || !t) return "0.00";
  const diff = parseMoney(t) - parseMoney(a);
  return toMoneyString(diff > 0n ? diff : 0n);
}
