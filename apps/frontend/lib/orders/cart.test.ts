import { describe, expect, it } from "vitest";
import type { PosItem, PosMenu } from "./api";
import { addToCart, cartCount, cartTotal, changeQuantity, checkChoice, emptyDraft, loadDraft, saveDraft, toLineAdds, unitPrice } from "./cart";

const item = (over: Partial<PosItem> = {}): PosItem => ({
  id: "paneer",
  name: "Paneer Tikka",
  short_code: "PT",
  food_type: "VEG",
  price: "250.00",
  is_available: true,
  station: null,
  tax_category: "t",
  hsn_sac: "996331",
  allow_fractional_qty: false,
  variants: [],
  modifier_groups: [],
  ...over,
});

const menu = {
  outlet: "o",
  revision: 1,
  business_date: "2026-12-09",
  generated_at: "2026-12-09T10:00:00Z",
  registration_type: "REGULAR",
  prices_include_tax: false,
  stations: [],
  tax_categories: [],
  categories: [],
  modifier_groups: [
    {
      id: "spice",
      name: "Spice",
      min_select: 1,
      max_select: 1,
      options: [
        { id: "mild", name: "Mild", price_delta: "0.00" },
        { id: "hot", name: "Extra hot", price_delta: "10.00" },
      ],
    },
    { id: "less", name: "Remove", min_select: 0, max_select: 2, options: [{ id: "nocheese", name: "No cheese", price_delta: "-300.00" }] },
  ],
} as PosMenu;

let n = 0;
const key = () => `k${++n}`;

describe("unitPrice", () => {
  it("adds modifier deltas to the base or variant price and never goes below zero", () => {
    expect(unitPrice(menu, item(), { variant: null, modifiers: ["hot"] })).toBe("260.00");
    const lassi = item({ variants: [{ id: "l", name: "Large", price: "90.00", is_default: false }] });
    expect(unitPrice(menu, lassi, { variant: "l", modifiers: [] })).toBe("90.00");
    expect(unitPrice(menu, item(), { variant: null, modifiers: ["nocheese"] })).toBe("0.00");
  });
});

describe("checkChoice", () => {
  it("asks for a size and enforces each group's min and max", () => {
    const sized = item({ variants: [{ id: "s", name: "Small", price: "60.00", is_default: true }] });
    expect(checkChoice(menu, sized, { variant: null, modifiers: [] })).toMatch(/Choose a size/);
    const spicy = item({ modifier_groups: ["spice"] });
    expect(checkChoice(menu, spicy, { variant: null, modifiers: [] })).toBe("Spice: choose at least 1.");
    expect(checkChoice(menu, spicy, { variant: null, modifiers: ["mild", "hot"] })).toBe("Spice: choose at most 1.");
    expect(checkChoice(menu, spicy, { variant: null, modifiers: ["hot"] })).toBeNull();
  });
});

describe("cart lines", () => {
  it("adds to the same line for the same choices and a new line otherwise", () => {
    let lines = addToCart([], menu, item(), undefined, "", key);
    lines = addToCart(lines, menu, item(), undefined, "", key);
    expect(lines).toHaveLength(1);
    expect(lines[0]!.quantity).toBe("2");
    lines = addToCart(lines, menu, item(), { variant: null, modifiers: ["hot"] }, "", key);
    lines = addToCart(lines, menu, item(), undefined, "less oil", key);
    expect(lines).toHaveLength(3);
    expect(lines[1]!.modifier_names).toEqual(["Extra hot"]);
    expect(cartCount(lines)).toBe(4);
    expect(cartTotal(lines)).toBe("1010.00"); // 2 x 250 + 260 + 250
  });

  it("drops a line at zero and caps at 999", () => {
    const lines = addToCart([], menu, item(), undefined, "", () => "a");
    expect(changeQuantity(lines, "a", -1)).toEqual([]);
    expect(changeQuantity(lines, "a", 5000)[0]!.quantity).toBe("999");
  });

  it("sends only what the API needs", () => {
    const lines = addToCart([], menu, item(), { variant: null, modifiers: ["hot"] }, "no onion", () => "a");
    expect(toLineAdds(lines)).toEqual([{ menu_item: "paneer", variant: null, modifiers: ["hot"], quantity: "1", notes: "no onion" }]);
  });
});

describe("draft storage", () => {
  it("round-trips a draft per outlet and forgets an empty one", () => {
    const store = new Map<string, string>();
    const storage = {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => void store.set(k, v),
      removeItem: (k: string) => void store.delete(k),
    };
    const draft = { ...emptyDraft("TAKEAWAY"), order_id: "o1", lines: addToCart([], menu, item(), undefined, "", () => "a") };
    saveDraft("outlet-1", draft, storage);
    expect(loadDraft("outlet-1", storage)).toEqual(draft);
    expect(loadDraft("outlet-2", storage)).toEqual(emptyDraft());
    saveDraft("outlet-1", emptyDraft(), storage);
    expect(store.size).toBe(0);
    store.set("pos.draft.bad", "{not json");
    expect(loadDraft("bad", storage)).toEqual(emptyDraft());
  });
});
