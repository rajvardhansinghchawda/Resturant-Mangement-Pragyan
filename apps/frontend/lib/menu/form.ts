/**
 * Item editor helpers: turn an API item into form values, check the form before sending,
 * and send only what changed (so the audit log shows real changes, not every field).
 */
import type { Item, ItemInput } from "./api";

export function emptyItemInput(category = "", taxCategory = ""): ItemInput {
  return {
    category,
    name: "",
    short_code: "",
    description: "",
    food_type: "VEG",
    base_price: "",
    tax_category: taxCategory,
    hsn_sac: "",
    is_active: true,
    allow_fractional_qty: false,
    variants: [],
    modifier_group_ids: [],
  };
}

export function itemToInput(item: Item): ItemInput {
  return {
    category: item.category,
    name: item.name,
    short_code: item.short_code,
    description: item.description ?? "",
    food_type: item.food_type,
    base_price: item.base_price,
    tax_category: item.tax_category,
    hsn_sac: item.hsn_sac ?? "",
    is_active: item.is_active,
    allow_fractional_qty: item.allow_fractional_qty,
    variants: item.variants.map((v) => ({ public_id: v.public_id, name: v.name, price: v.price, is_default: v.is_default })),
    modifier_group_ids: [...item.modifier_group_ids],
  };
}

const MONEY = /^\d+(\.\d{1,2})?$/;

/** Problems the server would also report, caught before sending (it still checks). */
export function checkItemInput(input: ItemInput): Record<string, string[]> {
  const errors: Record<string, string[]> = {};
  if (!input.name.trim()) errors.name = ["Give the item a name."];
  if (!/^[A-Za-z0-9][A-Za-z0-9-]{0,11}$/.test(input.short_code.trim()))
    errors.short_code = ["Use 1-12 letters, digits or hyphens, e.g. PBM."];
  if (!MONEY.test(input.base_price.trim())) errors.base_price = ["Enter a price like 280 or 280.50 (0 is allowed)."];
  if (!input.category) errors.category = ["Choose a category."];
  if (!input.tax_category) errors.tax_category = ["Choose a tax category."];
  const names = input.variants.map((v) => v.name.trim().toLowerCase());
  if (names.some((n) => !n)) errors.variants = ["Every variant needs a name."];
  else if (new Set(names).size !== names.length) errors.variants = ["Two variants have the same name."];
  else if (input.variants.some((v) => !MONEY.test(v.price.trim()))) errors.variants = ["Every variant needs a price."];
  return errors;
}

/** Only the fields that differ from `before` (variants and groups compared as a whole). */
export function changedItemFields(before: ItemInput, after: ItemInput): Partial<ItemInput> {
  const changed: Partial<ItemInput> = {};
  for (const key of Object.keys(after) as (keyof ItemInput)[]) {
    if (JSON.stringify(before[key]) !== JSON.stringify(after[key])) {
      (changed as Record<string, unknown>)[key] = after[key];
    }
  }
  return changed;
}
