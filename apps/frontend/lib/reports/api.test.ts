import { describe, expect, it } from "vitest";
import { addDays, businessToday, formatCell, reportQuery } from "./api";

describe("report helpers", () => {
  it("treats the small hours as the day before (4 a.m. cut-off)", () => {
    expect(businessToday(new Date("2026-12-09T22:29:00Z"))).toBe("2026-12-09"); // 03:59 IST on the 10th
    expect(businessToday(new Date("2026-12-09T22:30:00Z"))).toBe("2026-12-10"); // 04:00 IST
  });

  it("steps across months", () => {
    expect(addDays("2026-12-01", -1)).toBe("2026-11-30");
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
  });

  it("formats cells by kind", () => {
    expect(formatCell("123456.00", "money")).toBe("₹1,23,456.00");
    expect(formatCell("2.000", "qty")).toBe("2");
    expect(formatCell("1.500", "qty")).toBe("1.5");
    expect(formatCell("100", "qty")).toBe("100");
    expect(formatCell("2026-12-08", "date")).toBe("08 Dec 2026");
    expect(formatCell("", "money")).toBe("");
    expect(formatCell(3, "int")).toBe("3");
  });

  it("only sends the page after the first", () => {
    expect(reportQuery("o1", "2026-12-01", "2026-12-02")).toBe("outlet=o1&from=2026-12-01&to=2026-12-02");
    expect(reportQuery("o1", "2026-12-01", "2026-12-02", 3)).toContain("page=3");
  });
});
