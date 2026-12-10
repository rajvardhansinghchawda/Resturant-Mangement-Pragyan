/**
 * Inventory (build plan Sprint 5, §12). Quantities travel as strings in an ingredient's
 * base unit (g, ml or pc) unless a `uom` says otherwise; costs are rupees per base unit.
 *
 * - Stock-changing calls (opening stock, receipts, wastage, adjustments, posting a count)
 *   carry an Idempotency-Key made when the form opens, so a double tap posts once.
 * - Wastage and adjustments above the outlet's limit need `inventory.*.approve` or that
 *   person's PIN (`approval`); `preview` says beforehand whether it will (edge case I17).
 * - A sale that would take stock below zero at an outlet on BLOCK is refused with
 *   409 `insufficient_stock`; `shortagesOf` reads the list for the POS.
 */
import { apiFetch } from "@/lib/api/client";
import { addMoney, parseMoney, toMoneyString } from "@/lib/money";
import type { ApiError } from "@/lib/api/errors";
import type { components } from "@/lib/api/schema";
import type { Approval } from "@/lib/orders/api";

type S = components["schemas"];
export type Unit = S["Unit"];
export type Ingredient = S["Ingredient"];
export type StockRow = S["StockRow"];
export type StockSummary = S["StockSummary"];
export type StockStatus = StockRow["stock_status"];
export type Movement = S["Movement"];
export type MovementType = Movement["movement_type"];
export type Recipe = S["Recipe"];
export type RecipeLine = S["RecipeLine"];
export type ModifierRecipe = S["ModifierRecipe"];
export type Coverage = S["Coverage"];
export type Preview = S["Preview"];
export type Receipt = S["Receipt"];
export type OpeningResult = S["OpeningResult"];
export type Wastage = S["Wastage"];
export type WastageReason = Wastage["reason"];
export type Adjustment = S["Adjustment"];
export type Direction = Adjustment["direction"];
export type CountSummary = S["CountSummary"];
export type Count = S["Count"];
export type CountLine = S["CountLine"];

export const INVENTORY = {
  view: "inventory.view",
  manage: "inventory.manage",
  receive: "inventory.receive",
  wastage: "inventory.wastage.record",
  wastageApprove: "inventory.wastage.approve",
  adjust: "inventory.adjust",
  adjustApprove: "inventory.adjust.approve",
} as const;

/** Who may send a sale on although stock would go negative (build plan §12.7). */
export const NEGATIVE_STOCK_OVERRIDE = INVENTORY.adjustApprove;

/** Cursor page (the ledger). */
export type CursorPage<T> = { next: string | null; previous: string | null; results: T[] };

function qs(params: Record<string, string | undefined>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) q.set(k, v);
  return q.toString();
}

export const inventoryPaths = {
  units: "/inventory/units/?page_size=100",
  ingredients: (params: { search?: string; active?: string } = {}) =>
    `/inventory/ingredients/?${qs({ page_size: "100", ...params })}`,
  ingredient: (id: string) => `/inventory/ingredients/${id}/`,
  stock: (outlet: string, params: { status?: string; search?: string } = {}) =>
    `/inventory/stock/?${qs({ outlet, page_size: "100", ...params })}`,
  summary: (outlet: string) => `/inventory/stock/summary?outlet=${outlet}`,
  movements: (outlet: string, params: { ingredient?: string; type?: string; business_date?: string; reference?: string } = {}) =>
    `/inventory/movements/?${qs({ outlet, ...params })}`,
  recipes: (params: { search?: string; menu_item?: string; active?: string } = {}) =>
    `/inventory/recipes/?${qs({ page_size: "100", ...params })}`,
  modifierRecipes: "/inventory/modifier-recipes/?page_size=100",
  coverage: (outlet: string, from?: string, to?: string) => `/inventory/recipe-coverage?${qs({ outlet, from, to })}`,
  receipts: (outlet: string) => `/inventory/receipts/?${qs({ outlet, page_size: "25" })}`,
  receipt: (id: string) => `/inventory/receipts/${id}/`,
  wastage: (outlet: string) => `/inventory/wastage/?${qs({ outlet, page_size: "25" })}`,
  adjustments: (outlet: string) => `/inventory/adjustments/?${qs({ outlet, page_size: "25" })}`,
  counts: (outlet: string) => `/inventory/counts/?${qs({ outlet, page_size: "25" })}`,
  count: (id: string) => `/inventory/counts/${id}/`,
};

/** The ledger's `next` link as a path for apiFetch (it is a full URL). */
export function cursorPath(next: string): string {
  const at = next.indexOf("/api/v1");
  return at >= 0 ? next.slice(at + "/api/v1".length) : next;
}

// --- Writes ---------------------------------------------------------------------------------

export type ConversionInput = { uom: string; factor: string };
export type IngredientInput = {
  name: string;
  category: string;
  base_uom: string;
  purchase_uom: string | null;
  conversions: ConversionInput[];
  is_active?: boolean;
};

export const createIngredient = (body: IngredientInput) =>
  apiFetch<Ingredient>("/inventory/ingredients/", { method: "POST", body });

export const updateIngredient = (id: string, body: Partial<IngredientInput> & { version: number }) =>
  apiFetch<Ingredient>(`/inventory/ingredients/${id}/`, { method: "PATCH", body });

export const setLevels = (id: string, body: { outlet: string; reorder_level: string; critical_level: string }) =>
  apiFetch<Ingredient>(`/inventory/ingredients/${id}/levels`, { method: "PUT", body });

export const createUnit = (body: { code: string; name: string; dimension: Unit["dimension"]; factor: string | null }) =>
  apiFetch<Unit>("/inventory/units/", { method: "POST", body });

export type RecipeLineInput = { ingredient: string; quantity: string; uom: string; wastage_pct: string };
export type RecipeInput = { menu_item: string; variant?: string | null; yield_qty: string; notes: string; lines: RecipeLineInput[] };

export const createRecipe = (body: RecipeInput) => apiFetch<Recipe>("/inventory/recipes/", { method: "POST", body });

export const updateRecipe = (
  id: string,
  body: { version: number; yield_qty?: string; notes?: string; is_active?: boolean; lines?: RecipeLineInput[] },
) => apiFetch<Recipe>(`/inventory/recipes/${id}/`, { method: "PATCH", body });

export const setModifierRecipe = (option: string, lines: { ingredient: string; quantity: string; uom: string }[]) =>
  apiFetch<ModifierRecipe>(`/inventory/modifier-recipes/${option}/`, { method: "PUT", body: { lines } });

export type StockLineInput = { ingredient: string; quantity: string; uom: string; rate: string; gst_pct: string };

export const postOpeningStock = (body: { outlet: string; lines: StockLineInput[]; note: string }, idempotencyKey: string) =>
  apiFetch<OpeningResult>("/inventory/opening-stock", { method: "POST", body, idempotencyKey, retries: 3 });

export type ReceiptInput = {
  outlet: string;
  supplier_name: string;
  supplier_invoice_no: string;
  invoice_date: string | null;
  notes: string;
  lines: StockLineInput[];
};

export const createReceipt = (body: ReceiptInput, idempotencyKey: string) =>
  apiFetch<Receipt>("/inventory/receipts/", { method: "POST", body, idempotencyKey, retries: 3 });

export type PreviewKind = "WASTAGE" | "ADJUSTMENT";

export const previewStock = (body: { outlet: string; ingredient: string; quantity: string; uom: string; kind: PreviewKind }) =>
  apiFetch<Preview>("/inventory/preview", { method: "POST", body });

export const recordWastage = (
  body: { outlet: string; ingredient: string; quantity: string; uom: string; reason: WastageReason; note: string; approval?: Approval },
  idempotencyKey: string,
) => apiFetch<Wastage>("/inventory/wastage/", { method: "POST", body, idempotencyKey, retries: 3 });

export const adjustStock = (
  body: {
    outlet: string;
    ingredient: string;
    direction: Direction;
    quantity: string;
    uom: string;
    reason: string;
    note: string;
    approval?: Approval;
  },
  idempotencyKey: string,
) => apiFetch<Adjustment>("/inventory/adjustments/", { method: "POST", body, idempotencyKey, retries: 3 });

export const startCount = (body: { outlet: string; ingredients?: string[]; note: string }) =>
  apiFetch<Count>("/inventory/counts/", { method: "POST", body });

export const enterCounts = (id: string, entries: { ingredient: string; quantity: string | null; uom?: string }[]) =>
  apiFetch<Count>(`/inventory/counts/${id}/entries`, { method: "POST", body: { entries } });

export const postCount = (id: string, body: { approval?: Approval }, idempotencyKey: string) =>
  apiFetch<Count>(`/inventory/counts/${id}/post`, { method: "POST", body, idempotencyKey, retries: 3 });

export const cancelCount = (id: string) => apiFetch<Count>(`/inventory/counts/${id}/cancel`, { method: "POST" });

// --- Labels -----------------------------------------------------------------------------------

export const STATUS_LABELS: Record<StockStatus, string> = {
  NEGATIVE: "Negative",
  CRITICAL: "Critical",
  LOW: "Low",
  OK: "OK",
};

export function statusTone(status: StockStatus): "good" | "warn" | "bad" | "neutral" {
  if (status === "OK") return "good";
  if (status === "LOW") return "warn";
  return "bad";
}

export const MOVEMENT_LABELS: Record<MovementType, string> = {
  OPENING: "Opening stock",
  PURCHASE_RECEIPT: "Goods received",
  SALE_CONSUMPTION: "Used in sales",
  CONSUMPTION_REVERSAL: "Returned from cancelled sale",
  WASTAGE: "Wastage",
  ADJUSTMENT_IN: "Adjustment in",
  ADJUSTMENT_OUT: "Adjustment out",
};

export const WASTAGE_REASONS: { value: WastageReason; label: string }[] = [
  { value: "SPOILED", label: "Spoiled" },
  { value: "EXPIRED", label: "Expired" },
  { value: "PREP_ERROR", label: "Preparation error" },
  { value: "RETURNED", label: "Returned by guest" },
  { value: "OTHER", label: "Other" },
];

// --- Quantities ---------------------------------------------------------------------------------

const GROUPED = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 3 });

/** "1310.000", "g" -> "1,310 g"; "-0.500", "pc" -> "-0.5 pc". */
export function formatQty(quantity: string, uom: string): string {
  const n = Number(quantity);
  if (!Number.isFinite(n)) return `${quantity} ${uom}`;
  return `${GROUPED.format(n)} ${uom}`;
}

const BIGGER: Record<string, string> = { g: "kg", ml: "l" };

/** Large gram and millilitre amounts read better in kg and l: "12500.000 g" -> "12.5 kg". */
export function friendlyQty(quantity: string, uom: string): string {
  const n = Number(quantity);
  const bigger = BIGGER[uom];
  if (bigger && Number.isFinite(n) && Math.abs(n) >= 1000) return formatQty(String(n / 1000), bigger);
  return formatQty(quantity, uom);
}

/** The units a quantity of this ingredient can be typed in: its base unit, the standard
 *  units of the same kind (kg for g), and its own pack sizes (a box of 40). */
export function unitChoices(ingredient: Pick<Ingredient, "base_uom" | "conversions">, units: Unit[]): string[] {
  const base = units.find((u) => u.code === ingredient.base_uom);
  const same = base ? units.filter((u) => u.dimension === base.dimension && u.factor).map((u) => u.code) : [];
  const own = ingredient.conversions.map((c) => c.uom);
  return [...new Set([ingredient.base_uom, ...same, ...own])];
}

/** Base units an ingredient can be stored in. */
export const BASE_UNITS = ["g", "ml", "pc"] as const;

// --- Receipts ---------------------------------------------------------------------------------------

/** "12.5" with 3 places -> 12500n (the string is already checked to be a plain decimal). */
function scaled(value: string, places: number): bigint {
  const [whole = "0", fraction = ""] = value.trim().split(".");
  return BigInt(whole) * 10n ** BigInt(places) + BigInt(fraction.padEnd(places, "0") || "0");
}

/** A receipt line's figures for the form, as the server will store them: rate x quantity
 *  rounded to the paisa, then GST on that rounded to the paisa. Null until the line is valid. */
export function lineTotals(quantity: string, rate: string, gstPct: string): { taxable: string; tax: string; total: string } | null {
  const valid = (s: string, places: number) => new RegExp(`^\\d+(\\.\\d{1,${places}})?$`).test(s.trim());
  const r = rate.trim() || "0";
  const g = gstPct.trim() || "0";
  if (!valid(quantity, 3) || Number(quantity) <= 0 || !valid(r, 6) || !valid(g, 4) || Number(g) > 100) return null;
  // quantity (3 places) x rate (6 places) = 9 places; to paise (2) is / 10^7, half up.
  const taxable = toMoneyString((scaled(quantity, 3) * scaled(r, 6) + 5_000_000n) / 10_000_000n);
  const tax = toMoneyString((parseMoney(taxable) * scaled(g, 4) + 500_000n) / 1_000_000n);
  return { taxable, tax, total: addMoney(taxable, tax) };
}

// --- Errors ---------------------------------------------------------------------------------------

export type Shortage = { ingredient: string; name: string; available: string; needed: string; unit: string };

/** The short ingredients of a 409 insufficient_stock, or [] for any other error. */
export function shortagesOf(error: ApiError | null | undefined): Shortage[] {
  if (!error || error.code !== "insufficient_stock") return [];
  const list = error.details["shortages"];
  return Array.isArray(list) ? (list as Shortage[]) : [];
}

const RUPEES = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** Cost per base unit, shown per kg or l for grams and millilitres: "0.380000", "g" -> "₹380.00 / kg". */
export function formatCost(perBase: string, uom: string): string {
  const n = Number(perBase);
  if (!Number.isFinite(n)) return "";
  const bigger = BIGGER[uom];
  return bigger ? `${RUPEES.format(n * 1000)} / ${bigger}` : `${RUPEES.format(n)} / ${uom}`;
}
