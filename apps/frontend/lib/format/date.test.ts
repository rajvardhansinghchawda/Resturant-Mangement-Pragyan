import { describe, expect, it } from "vitest";
import { formatDate, formatTime } from "./date";

describe("date formatting in the outlet time zone", () => {
  // 19:10 UTC on 7 Dec = 00:40 IST on 8 Dec (the "past midnight" case, build plan §6.4).
  const lateNight = "2026-12-07T19:10:00Z";

  it("shows the local (IST) calendar date, not the UTC one", () => {
    expect(formatDate(lateNight)).toBe("08 Dec 2026");
    expect(formatDate(lateNight, "UTC")).toBe("07 Dec 2026");
  });

  it("formats time as hh:mm a", () => {
    expect(formatTime(lateNight)).toBe("12:40 am");
    expect(formatTime("2026-12-08T13:35:00Z")).toBe("07:05 pm");
  });
});
