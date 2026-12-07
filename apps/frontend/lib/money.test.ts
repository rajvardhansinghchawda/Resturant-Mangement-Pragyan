import { describe, expect, it } from "vitest";
import { addMoney, formatINR, lineAmount, parseMoney, toMoneyString } from "./money";

describe("parseMoney", () => {
  it("parses API strings into paise", () => {
    expect(parseMoney("280.00")).toBe(28000n);
    expect(parseMoney("0.5")).toBe(50n);
    expect(parseMoney("12")).toBe(1200n);
    expect(parseMoney("-40.25")).toBe(-4025n);
  });

  it("rounds extra decimals half-up, away from zero (like Python ROUND_HALF_UP)", () => {
    expect(parseMoney("2.345")).toBe(235n);
    expect(parseMoney("2.344")).toBe(234n);
    expect(parseMoney("-2.345")).toBe(-235n);
    expect(parseMoney("2.3571428")).toBe(236n); // tax vector V3 component
  });

  it("rejects anything that is not a decimal string", () => {
    for (const bad of ["", "abc", "1e3", "1,000.00", "₹10", "NaN"]) {
      expect(() => parseMoney(bad)).toThrow(TypeError);
    }
  });
});

describe("arithmetic stays exact", () => {
  it("adds without float error", () => {
    expect(addMoney("0.10", "0.20")).toBe("0.30");
    expect(addMoney("560.00", "160.00", "-72.00")).toBe("648.00");
  });

  it("computes line amounts with fractional quantities", () => {
    expect(lineAmount("280.00", "2")).toBe("560.00");
    expect(lineAmount("360.00", "0.500")).toBe("180.00"); // vector V9
    expect(lineAmount("99.99", "0.333")).toBe("33.30"); // 33.29667 -> 33.30
  });

  it("formats paise back to API strings", () => {
    expect(toMoneyString(184050n)).toBe("1840.50");
    expect(toMoneyString(5n)).toBe("0.05");
    expect(toMoneyString(-5n)).toBe("-0.05");
  });
});

describe("formatINR", () => {
  it.each([
    ["0", "₹0.00"],
    ["999", "₹999.00"],
    ["1000", "₹1,000.00"],
    ["123456", "₹1,23,456.00"],
    ["1234567.5", "₹12,34,567.50"],
    ["9999999999.99", "₹9,99,99,99,999.99"],
    ["-1234.5", "-₹1,234.50"],
  ])("%s -> %s", (input, expected) => {
    expect(formatINR(input)).toBe(expected);
  });

  it("can omit the symbol", () => {
    expect(formatINR("123456", { symbol: false })).toBe("1,23,456.00");
  });
});
