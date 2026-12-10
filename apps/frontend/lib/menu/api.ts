/**
 * Menu calls (build plan Sprint 2, tasks 2.5-2.6). Variants travel with their item and
 * options with their group: the list you send is the full set.
 */
import { apiFetch } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type Category = S["Category"];
export type Item = S["Item"];
export type Variant = S["Variant"];
export type OutletItem = S["OutletItem"];
export type ModifierGroup = S["ModifierGroup"];
export type ImportResult = S["ImportResult"];
export type FoodType = Item["food_type"];

export type ItemInput = {
  category: string;
  name: string;
  short_code: string;
  description: string;
  food_type: FoodType;
  base_price: string;
  tax_category: string;
  hsn_sac: string;
  is_active: boolean;
  allow_fractional_qty: boolean;
  variants: { public_id?: string | null; name: string; price: string; is_default: boolean }[];
  modifier_group_ids: string[];
};

export type ItemFilters = { search: string; category: string; status: "active" | "inactive" | "all"; page: number };

export function itemsPath({ search, category, status, page }: ItemFilters): string {
  const q = new URLSearchParams({ status, page: String(page), page_size: "50" });
  if (search.trim()) q.set("search", search.trim());
  if (category) q.set("category", category);
  return `/menu/items/?${q.toString()}`;
}

export const menuPaths = {
  categories: "/menu/categories/?include_inactive=true&page_size=100",
  activeCategories: "/menu/categories/?page_size=100",
  groups: "/menu/modifier-groups/?include_inactive=true&page_size=100",
  activeGroups: "/menu/modifier-groups/?page_size=100",
};

export const createItem = (body: ItemInput) => apiFetch<Item>("/menu/items/", { method: "POST", body });

export const updateItem = (id: string, body: Partial<ItemInput> & { version: number }) =>
  apiFetch<Item>(`/menu/items/${id}/`, { method: "PATCH", body });

export const setAvailability = (item: string, outlet: string, isAvailable: boolean) =>
  apiFetch<Item>(`/menu/items/${item}/availability`, {
    method: "PATCH",
    body: { outlet, is_available: isAvailable },
  });

export const updateOutletItem = (
  item: string,
  outlet: string,
  body: { price_override?: string | null; station?: string | null },
) => apiFetch<Item>(`/menu/items/${item}/outlets/${outlet}/`, { method: "PATCH", body });

export const createCategory = (name: string, sortOrder: number) =>
  apiFetch<Category>("/menu/categories/", { method: "POST", body: { name, sort_order: sortOrder } });

export const updateCategory = (id: string, body: { name?: string; sort_order?: number; is_active?: boolean; version: number }) =>
  apiFetch<Category & { warnings: string[] }>(`/menu/categories/${id}/`, { method: "PATCH", body });

export type GroupInput = {
  name: string;
  min_select: number;
  max_select: number;
  options: { public_id?: string | null; name: string; price_delta: string }[];
};

export const createGroup = (body: GroupInput) =>
  apiFetch<ModifierGroup>("/menu/modifier-groups/", { method: "POST", body });

export const updateGroup = (id: string, body: Partial<GroupInput> & { is_active?: boolean; version: number }) =>
  apiFetch<ModifierGroup>(`/menu/modifier-groups/${id}/`, { method: "PATCH", body });

export function importMenu(file: File, dryRun: boolean): Promise<ImportResult> {
  const form = new FormData();
  form.append("file", file);
  form.append("dry_run", dryRun ? "true" : "false");
  return apiFetch<ImportResult>("/menu/import", { method: "POST", body: form });
}

export const FOOD_TYPE_LABELS: Record<FoodType, string> = { VEG: "Veg", NON_VEG: "Non-veg", EGG: "Egg" };

/** The first line of an import file, and two example rows, for the "Download template" link. */
export const IMPORT_TEMPLATE = [
  "category,name,short_code,base_price,tax_category,food_type,hsn_sac,description,is_active,allow_fractional_qty,sort_order,variants",
  "Main Course,Paneer Butter Masala,PBM,280,Restaurant service 5%,veg,,,yes,no,1,",
  "Main Course,Veg Biryani,VB,220,Restaurant service 5%,veg,,,yes,no,2,Half:150; Full:220",
].join("\n");

/** One row of the import error report: the API's error.details.rows. */
export type ImportProblem = { line: number; column: string; message: string };

export function importProblems(details: Record<string, unknown>): ImportProblem[] {
  const rows = details["rows"];
  return Array.isArray(rows) ? (rows as ImportProblem[]) : [];
}
