/**
 * Dashboard, reports and day-end (build plan Sprint 6, §11, §13). Every figure comes from
 * the server, which sums it from the bills; nothing is added up here.
 */
import { apiFetch } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { formatDate, formatTime } from "@/lib/format/date";
import { formatINR } from "@/lib/money";

type S = components["schemas"];
export type Dashboard = S["Dashboard"];
export type Report = Omit<S["Report"], "rows" | "totals"> & {
  rows: Record<string, string | number>[];
  totals: Record<string, string> | null;
};
export type ReportColumn = S["Column"];

export type ReportDef = { slug: string; title: string; anyOf: string[]; usesDates: boolean };

const SALES = ["reports.view"];
const STOCK = ["reports.inventory"];

/** The order on screen; `anyOf` mirrors the API's permission for each report. */
export const REPORTS: ReportDef[] = [
  { slug: "daily-sales", title: "Daily sales", anyOf: SALES, usesDates: true },
  { slug: "items", title: "Item-wise sales", anyOf: SALES, usesDates: true },
  { slug: "categories", title: "Category-wise sales", anyOf: SALES, usesDates: true },
  { slug: "order-types", title: "Order types", anyOf: SALES, usesDates: true },
  { slug: "payments", title: "Payments", anyOf: SALES, usesDates: true },
  { slug: "tax", title: "Tax summary", anyOf: SALES, usesDates: true },
  { slug: "exceptions", title: "Discounts, voids and refunds", anyOf: SALES, usesDates: true },
  { slug: "cash-sessions", title: "Cash drawers", anyOf: ["reports.view", "reports.own_session"], usesDates: true },
  { slug: "kitchen-timing", title: "Kitchen timing", anyOf: SALES, usesDates: true },
  { slug: "stock-on-hand", title: "Stock on hand", anyOf: STOCK, usesDates: false },
  { slug: "stock-movements", title: "Stock movements", anyOf: STOCK, usesDates: true },
  { slug: "wastage", title: "Wastage", anyOf: STOCK, usesDates: true },
  { slug: "consumption", title: "Consumption and recipe coverage", anyOf: STOCK, usesDates: true },
];

export const CSV_MAX_ROWS = 5000;
export const MAX_DAYS = 31;

export function reportQuery(outlet: string, from: string, to: string, page = 1): string {
  const params = new URLSearchParams({ outlet, from, to });
  if (page > 1) params.set("page", String(page));
  return params.toString();
}

/** One cell as shown on screen. Empty stays empty. */
export function formatCell(value: string | number | undefined, kind: string): string {
  if (value === undefined || value === "") return "";
  const text = String(value);
  if (kind === "money") return formatINR(text);
  if (kind === "date") return formatDate(`${text}T12:00:00+05:30`);
  if (kind === "datetime") return `${formatDate(text)} ${formatTime(text)}`;
  if (kind === "qty" && text.includes(".")) return text.replace(/\.?0+$/, "");
  return text;
}

/**
 * Today's business date in India with the default 4 a.m. cut-off: at 1 a.m. it is still
 * yesterday. Used only to pre-fill date boxes; the server decides what counts.
 */
export function businessToday(now: Date = new Date()): string {
  const shifted = new Date(now.getTime() - 4 * 60 * 60 * 1000);
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(shifted);
}

export function addDays(day: string, days: number): string {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

// --- Day-end ----------------------------------------------------------------------------

export type MethodAmounts = { method: string; received: string; refunded: string; net: string };

export type DaySummary = {
  sales: {
    gross: string;
    discounts: string;
    complimentary: string;
    net: string;
    tax: string;
    service_charge: string;
    round_off: string;
    total_billed: string;
    outstanding: string;
    aov: string;
    invoices: number;
    paid_invoices: number;
    outstanding_count: number;
  };
  first_invoice_no: string | null;
  last_invoice_no: string | null;
  tax: { component: string; rate: string; taxable: string; amount: string }[];
  discounted_bills: number;
  complimentary_bills: number;
  voids: { count: number; total: string };
  cancelled_after_kot: { count: number; total: string };
  refunds: { count: number; total: string };
  payments: MethodAmounts[];
  collections: string;
  from_other_sessions: { session_date: string; method: string; amount: string }[];
  cash_sessions: {
    session: string;
    cashier: string;
    status: string;
    opening_cash: string;
    expected_cash: string;
    counted_cash: string | null;
    variance: string | null;
    notes: string;
  }[];
  cash_variance: string;
  top_items: { name: string; quantity: string; net: string }[];
  kitchen: { tickets: number; average_prep_minutes: string | null };
};

export type OpenOrder = {
  order: string;
  order_no: number | null;
  status: string;
  order_type: string;
  table: string;
  on_hold: boolean;
};

export type DayEnd = {
  business_date: string;
  outlet_name: string;
  status: "OPEN" | "CLOSED";
  summary: DaySummary;
  blockers: { open_sessions: { session: string; cashier: string }[]; open_orders: OpenOrder[] } | null;
  close: {
    closed_at: string;
    closed_by: string;
    note: string;
    carried_orders: { order: string; order_no: number | null; reason: string }[];
    printed_count: number;
  } | null;
  changes: { label: string; at_close: string; now: string }[];
  duplicate?: boolean;
};

export const dayEndPath = (outlet: string, date: string) =>
  `/day-end?${new URLSearchParams({ outlet, date }).toString()}`;

export const closeDay = (
  body: { outlet: string; business_date: string; carry_over: { order: string; reason: string }[]; note: string },
  idempotencyKey: string,
) => apiFetch<DayEnd>("/day-end/close", { method: "POST", body, idempotencyKey });

export const printDay = (outlet: string, business_date: string) =>
  apiFetch<DayEnd>("/day-end/print", { method: "POST", body: { outlet, business_date } });
