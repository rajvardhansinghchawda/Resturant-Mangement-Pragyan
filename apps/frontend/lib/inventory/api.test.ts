import { describe, expect, it } from "vitest";
import { ApiError } from "@/lib/api/errors";
import { cursorPath, formatCost, formatQty, friendlyQty, lineTotals, shortagesOf, unitChoices, type Unit } from "./api";

const unit = (code: string, dimension: Unit["dimension"], factor: string | null): Unit => ({
  public_id: code,
  code,
  name: code,
  dimension,
  factor,
  is_system: true,
});
const UNITS = [
  unit("g", "MASS", "1"),
  unit("kg", "MASS", "1000"),
  unit("ml", "VOLUME", "1"),
  unit("l", "VOLUME", "1000"),
  unit("pc", "COUNT", "1"),
  unit("dozen", "COUNT", "12"),
  unit("box", "PACK", null),
  unit("crate", "PACK", null),
];

describe("quantities", () => {
  it("groups the Indian way and drops trailing zeros", () => {
    expect(formatQty("1310.000", "g")).toBe("1,310 g");
    expect(formatQty("-0.500", "pc")).toBe("-0.5 pc");
    expect(formatQty("123456.789", "ml")).toBe("1,23,456.789 ml");
  });

  it("shows big grams and millilitres in kg and l, never pieces", () => {
    expect(friendlyQty("12500.000", "g")).toBe("12.5 kg");
    expect(friendlyQty("-2000.000", "ml")).toBe("-2 l");
    expect(friendlyQty("999.000", "g")).toBe("999 g");
    expect(friendlyQty("2400.000", "pc")).toBe("2,400 pc");
  });

  it("prices per kg or l when stock is counted in g or ml", () => {
    expect(formatCost("0.380000", "g")).toBe("₹380.00 / kg");
    expect(formatCost("0.060000", "ml")).toBe("₹60.00 / l");
    expect(formatCost("10.000000", "pc")).toBe("₹10.00 / pc");
  });
});

describe("unitChoices", () => {
  it("offers the base unit, its kind, and the ingredient's own packs", () => {
    expect(unitChoices({ base_uom: "g", conversions: [] }, UNITS)).toEqual(["g", "kg"]);
    expect(unitChoices({ base_uom: "pc", conversions: [{ uom: "box", factor: "40.0000" }] }, UNITS)).toEqual(["pc", "dozen", "box"]);
    // A pack unit the ingredient has no size for is not offered (I9: it can't be converted).
    expect(unitChoices({ base_uom: "ml", conversions: [] }, UNITS)).not.toContain("crate");
  });
});

describe("lineTotals", () => {
  it("rounds like the server: rate x quantity to the paisa, then GST on that", () => {
    expect(lineTotals("1", "90", "5")).toEqual({ taxable: "90.00", tax: "4.50", total: "94.50" });
    // 0.333 x 33.333333 = 11.099999889 -> 11.10; 18% of 11.10 = 1.998 -> 2.00
    expect(lineTotals("0.333", "33.333333", "18")).toEqual({ taxable: "11.10", tax: "2.00", total: "13.10" });
    // 2.5% of 15.10 = 0.3775 -> 0.38 (half up)
    expect(lineTotals("1", "15.10", "2.5")).toEqual({ taxable: "15.10", tax: "0.38", total: "15.48" });
    expect(lineTotals("2", "", "")).toEqual({ taxable: "0.00", tax: "0.00", total: "0.00" });
  });

  it("is null until the line makes sense", () => {
    expect(lineTotals("", "90", "5")).toBeNull();
    expect(lineTotals("0", "90", "5")).toBeNull();
    expect(lineTotals("1.2345", "90", "5")).toBeNull();
    expect(lineTotals("1", "-5", "5")).toBeNull();
    expect(lineTotals("1", "90", "101")).toBeNull();
  });
});

describe("shortagesOf", () => {
  it("reads the short ingredients of insufficient_stock only", () => {
    const shortages = [{ ingredient: "i1", name: "Paneer", available: "50.000", needed: "189.000", unit: "g" }];
    expect(shortagesOf(new ApiError({ status: 409, code: "insufficient_stock", message: "Not enough", details: { shortages } }))).toEqual(shortages);
    expect(shortagesOf(new ApiError({ status: 409, code: "concurrent_update", message: "x" }))).toEqual([]);
    expect(shortagesOf(null)).toEqual([]);
  });
});

it("turns the ledger's next link into an API path", () => {
  expect(cursorPath("http://desirasoi.localhost/api/v1/inventory/movements/?cursor=abc&outlet=o1")).toBe("/inventory/movements/?cursor=abc&outlet=o1");
});
