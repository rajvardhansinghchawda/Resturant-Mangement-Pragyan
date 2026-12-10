import { describe, expect, it } from "vitest";
import { changeFor, discountBody, formatRate, moneyInput, placeOfSupply, remainingAfter } from "./api";

describe("discountBody", () => {
  it("is null until there is a kind and a positive amount", () => {
    expect(discountBody("", "10", "x")).toBeNull();
    expect(discountBody("PERCENT", "", "x")).toBeNull();
    expect(discountBody("PERCENT", "0", "x")).toBeNull();
    expect(discountBody("PERCENT", "0.00", "x")).toBeNull();
  });

  it("refuses anything but a plain amount with up to 2 decimals", () => {
    expect(discountBody("FLAT", "1e3", "x")).toBeNull();
    expect(discountBody("FLAT", "10.555", "x")).toBeNull();
    expect(discountBody("FLAT", "-5", "x")).toBeNull();
  });

  it("keeps the amount as a string and trims the reason", () => {
    expect(discountBody("FLAT", " 100.50 ", "  Complaint ")).toEqual({ kind: "FLAT", value: "100.50", reason: "Complaint" });
    expect(discountBody("PERCENT", "12.5", "")).toEqual({ kind: "PERCENT", value: "12.5", reason: "" });
  });
});

describe("bill formatting", () => {
  it("prints rates without trailing zeros", () => {
    expect(formatRate("2.5000")).toBe("2.5");
    expect(formatRate("18.0000")).toBe("18");
  });

  it("names the state for the place of supply", () => {
    expect(placeOfSupply("23")).toBe("23-Madhya Pradesh");
    expect(placeOfSupply("99")).toBe("99");
    expect(placeOfSupply("")).toBe("");
  });
});

describe("payment helpers", () => {
  it("accepts only plain rupee amounts", () => {
    expect(moneyInput(" 12 ")).toBe("12");
    expect(moneyInput("12.5")).toBe("12.5");
    expect(moneyInput("12.505")).toBeNull();
    expect(moneyInput("-1")).toBeNull();
    expect(moneyInput("")).toBeNull();
  });

  it("works out what is left after the tenders typed so far, never below zero", () => {
    expect(remainingAfter("356.00", ["200"])).toBe("156.00");
    expect(remainingAfter("356.00", ["200", "", "x"])).toBe("156.00");
    expect(remainingAfter("356.00", ["300", "100"])).toBe("0.00");
  });

  it("gives change only when more cash was handed over", () => {
    expect(changeFor("356", "500")).toBe("144.00");
    expect(changeFor("356", "300")).toBe("0.00");
    expect(changeFor("356", "")).toBe("0.00");
  });
});
