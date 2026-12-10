import { describe, expect, it } from "vitest";
import { cancelKind, isOpen } from "./api";
import { ageLabel, ageMinutes, ageTone, nextStep } from "./kitchen";

describe("nextStep", () => {
  it("moves a KOT one step per tap and a cancel slip straight to done", () => {
    expect(nextStep({ kind: "NEW", status: "NEW" })).toEqual({ to: "PREPARING", label: "Start" });
    expect(nextStep({ kind: "NEW", status: "PREPARING" })).toEqual({ to: "READY", label: "Ready" });
    expect(nextStep({ kind: "NEW", status: "READY" })).toEqual({ to: "DONE", label: "Bump" });
    expect(nextStep({ kind: "NEW", status: "DONE" })).toBeNull();
    expect(nextStep({ kind: "CANCEL", status: "NEW" })).toEqual({ to: "DONE", label: "Seen" });
  });
});

describe("ticket age", () => {
  it("turns amber and red at the outlet's limits", () => {
    const now = Date.parse("2026-12-09T12:30:00Z");
    expect(ageMinutes("2026-12-09T12:20:30Z", now)).toBe(9);
    expect(ageMinutes("2026-12-09T12:40:00Z", now)).toBe(0); // clock skew never goes negative
    expect(ageTone(9)).toBe("fresh");
    expect(ageTone(10)).toBe("amber");
    expect(ageTone(20)).toBe("red");
    expect(ageTone(6, 5, 8)).toBe("amber");
    expect(ageLabel(7)).toBe("7 min");
    expect(ageLabel(65)).toBe("1 h 05 min");
  });
});

describe("order helpers", () => {
  it("cancels before cooking, voids after, and nothing once finished", () => {
    expect(cancelKind("PLACED")).toBe("cancel");
    expect(cancelKind("PREPARING")).toBe("void");
    expect(cancelKind("CLOSED")).toBeNull();
    expect(isOpen("SERVED")).toBe(true);
    expect(isOpen("VOIDED")).toBe(false);
  });
});
