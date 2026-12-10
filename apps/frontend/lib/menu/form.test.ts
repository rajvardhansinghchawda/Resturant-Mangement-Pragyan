import { describe, expect, it } from "vitest";
import { changedItemFields, checkItemInput, emptyItemInput } from "./form";

describe("checkItemInput", () => {
  it("accepts a complete item, including a zero price (M6)", () => {
    const input = { ...emptyItemInput("cat", "tax"), name: "Water", short_code: "WTR", base_price: "0" };
    expect(checkItemInput(input)).toEqual({});
  });

  it("names every problem", () => {
    const errors = checkItemInput({ ...emptyItemInput(), short_code: "-x", base_price: "-1" });
    expect(Object.keys(errors).sort()).toEqual(["base_price", "category", "name", "short_code", "tax_category"]);
  });

  it("refuses duplicate or unnamed variants", () => {
    const base = { ...emptyItemInput("c", "t"), name: "Biryani", short_code: "VB", base_price: "220" };
    const dup = [
      { name: "Half", price: "150", is_default: true },
      { name: "half", price: "160", is_default: false },
    ];
    expect(checkItemInput({ ...base, variants: dup }).variants).toEqual(["Two variants have the same name."]);
    expect(checkItemInput({ ...base, variants: [{ name: "", price: "1", is_default: true }] }).variants).toBeDefined();
  });
});

describe("changedItemFields", () => {
  it("sends only what changed", () => {
    const before = { ...emptyItemInput("c", "t"), name: "Naan", short_code: "BN", base_price: "45.00" };
    const after = { ...before, base_price: "50.00", modifier_group_ids: ["g1"] };
    expect(changedItemFields(before, after)).toEqual({ base_price: "50.00", modifier_group_ids: ["g1"] });
    expect(changedItemFields(before, before)).toEqual({});
  });
});
