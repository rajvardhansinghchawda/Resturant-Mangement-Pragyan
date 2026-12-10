import { describe, expect, it } from "vitest";
import { loginHref, safeNext } from "./redirect";

describe("safeNext", () => {
  it.each([
    ["/orders?tab=open", "/orders?tab=open"],
    ["/", "/"],
    [null, "/"],
    ["", "/"],
    ["orders", "/"],
    ["//evil.test/x", "/"],
    ["/\\evil.test", "/"],
    ["https://evil.test", "/"],
    ["javascript:alert(1)", "/"],
    ["/login?next=/x", "/"],
  ])("%s -> %s", (raw, expected) => {
    expect(safeNext(raw)).toBe(expected);
  });
});

describe("loginHref", () => {
  it("brings the user back to where they were", () => {
    expect(loginHref("/reports?day=2026-12-08")).toBe("/login?next=%2Freports%3Fday%3D2026-12-08");
    expect(loginHref("/")).toBe("/login");
  });
});
