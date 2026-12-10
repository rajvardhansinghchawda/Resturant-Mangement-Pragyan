/**
 * Orders, floor and kitchen calls (build plan Sprint 3, §9.8). Types come from the
 * generated OpenAPI schema.
 *
 * Actions that change what the kitchen sees (place, send KOT, cancel, void, cancel an
 * item, add items to a placed order) carry an Idempotency-Key. The caller makes the key
 * when the person STARTS the action and passes the same one to every retry
 * (lib/idempotency.ts), so a retry on bad Wi-Fi never sends a second KOT.
 */
import { apiFetch } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type Order = S["Order"];
export type OrderSummary = S["OrderSummary"];
export type OrderLine = S["OrderItem"];
export type OrderStatus = Order["status"];
export type OrderType = Order["order_type"];
export type Ticket = S["Ticket"];
export type TicketPrint = S["TicketPrint"];
export type TicketStatus = Ticket["status"];
export type Floor = S["Floor"];
export type FloorTable = S["FloorTable"];
export type PosMenu = S["PosMenu"];
export type PosItem = S["PosItem"];
export type Approver = S["Approver"];
export type Approval = { approver_id: string; pin: string };

export const orderPaths = {
  posMenu: (outlet: string) => `/menu/pos-menu/?outlet=${outlet}`,
  floor: (outlet: string) => `/floor/?outlet=${outlet}`,
  order: (id: string) => `/orders/${id}/`,
  orders: (params: Record<string, string>) =>
    `/orders/?${new URLSearchParams({ page_size: "100", ...params }).toString()}`,
  tickets: (params: Record<string, string>) =>
    `/kitchen/tickets/?${new URLSearchParams({ page_size: "100", ...params }).toString()}`,
  approvers: (permission: string, outlet: string) =>
    `/approvals/approvers?${new URLSearchParams({ permission, outlet }).toString()}`,
};

export type NewOrder = {
  public_id: string;
  outlet: string;
  order_type: OrderType;
  table?: string | null;
  guests?: number | null;
  customer_name?: string;
  customer_phone?: string;
  delivery_address?: string;
  notes?: string;
};

/** The POS makes `public_id`, so a retried create returns the same order (200). */
export const createOrder = (body: NewOrder) =>
  apiFetch<Order>("/orders/", { method: "POST", body, retries: 3 });

export const updateOrder = (id: string, body: Partial<NewOrder> & { version: number }) =>
  apiFetch<Order>(`/orders/${id}/`, { method: "PATCH", body });

export type LineAdd = {
  menu_item: string;
  variant?: string | null;
  modifiers?: string[];
  quantity: string;
  notes?: string;
};

export const editItems = (
  id: string,
  body: { version?: number | null; add?: LineAdd[]; update?: { id: string; quantity?: string; notes?: string }[]; remove?: string[] },
  idempotencyKey?: string,
) => apiFetch<Order>(`/orders/${id}/items/`, { method: "POST", body, idempotencyKey });

/**
 * Send anyway although stock would go below zero (outlet on BLOCK, 409 insufficient_stock):
 * the user holds inventory.adjust.approve, or a manager approves with their PIN.
 */
export type StockOverride = { allow_negative_stock: true; approval?: Approval };

export const placeOrder = (id: string, version: number, idempotencyKey: string, stock?: StockOverride) =>
  apiFetch<Order>(`/orders/${id}/place`, { method: "POST", body: { version, ...stock }, idempotencyKey });

export const sendKot = (id: string, idempotencyKey: string, stock?: StockOverride) =>
  apiFetch<Order>(`/orders/${id}/send-kot`, { method: "POST", body: { ...stock }, idempotencyKey });

export const transitionOrder = (id: string, to: "ACCEPTED" | "PREPARING" | "READY" | "SERVED") =>
  apiFetch<Order>(`/orders/${id}/transition`, { method: "POST", body: { to } });

export const cancelOrder = (id: string, body: { reason: string; approval?: Approval }, idempotencyKey: string) =>
  apiFetch<Order>(`/orders/${id}/cancel`, { method: "POST", body, idempotencyKey });

export const voidOrder = (
  id: string,
  body: { reason: string; food_made: boolean; approval?: Approval },
  idempotencyKey: string,
) => apiFetch<Order>(`/orders/${id}/void`, { method: "POST", body, idempotencyKey });

export const cancelLine = (
  id: string,
  line: string,
  body: { quantity?: string; reason: string; food_made: boolean; approval?: Approval },
  idempotencyKey: string,
) => apiFetch<Order>(`/orders/${id}/items/${line}/cancel`, { method: "POST", body, idempotencyKey });

export const holdOrder = (id: string) => apiFetch<Order>(`/orders/${id}/hold`, { method: "POST" });
export const resumeOrder = (id: string) => apiFetch<Order>(`/orders/${id}/resume`, { method: "POST" });
export const moveTable = (id: string, table: string) =>
  apiFetch<Order>(`/orders/${id}/move-table`, { method: "POST", body: { table } });

export const setTicketStatus = (id: string, status: "PREPARING" | "READY" | "DONE") =>
  apiFetch<Ticket>(`/kitchen/tickets/${id}/status`, { method: "POST", body: { status } });

export const printTicket = (id: string) =>
  apiFetch<TicketPrint>(`/kitchen/tickets/${id}/print`, { method: "POST" });

export const STATUS_LABELS: Record<OrderStatus, string> = {
  DRAFT: "Draft",
  PLACED: "Placed",
  ACCEPTED: "Accepted",
  PREPARING: "Preparing",
  READY: "Ready",
  SERVED: "Served",
  CLOSED: "Closed",
  CANCELLED: "Cancelled",
  VOIDED: "Voided",
};

export const TYPE_LABELS: Record<OrderType, string> = {
  DINE_IN: "Dine-in",
  TAKEAWAY: "Takeaway",
  DELIVERY: "Delivery",
};

export type Tone = "neutral" | "good" | "warn" | "bad";

export function statusTone(status: OrderStatus): Tone {
  if (status === "READY") return "good";
  if (status === "CANCELLED" || status === "VOIDED") return "bad";
  if (status === "PREPARING" || status === "ACCEPTED" || status === "PLACED") return "warn";
  return "neutral";
}

/** Which way the order can be cancelled from its current status (build plan §9.4). */
export function cancelKind(status: OrderStatus): "cancel" | "void" | null {
  if (status === "DRAFT" || status === "PLACED" || status === "ACCEPTED") return "cancel";
  if (status === "PREPARING" || status === "READY" || status === "SERVED") return "void";
  return null;
}

export const isOpen = (status: OrderStatus) => !["CLOSED", "CANCELLED", "VOIDED"].includes(status);
