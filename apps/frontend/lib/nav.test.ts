import { describe, expect, it } from "vitest";
import { permissionSet } from "@/lib/auth/permissions";
import { NAV_GROUPS, visibleNav } from "./nav";

const labels = (codes: string[]) =>
  visibleNav(permissionSet(codes)).flatMap((g) => g.items.map((i) => i.label));

describe("visibleNav", () => {
  it("shows a kitchen user only Overview, Kitchen, Inventory and Menu", () => {
    // Kitchen role, build plan §3: kitchen.view, menu.availability, inventory.view ...
    expect(labels(["kitchen.view", "kitchen.update_status", "menu.availability", "inventory.view"])).toEqual([
      "Overview",
      "Kitchen",
      "Inventory",
      "Menu",
    ]);
  });


  it("gives a waiter Orders, POS and Kitchen but not Settings", () => {
    expect(labels(["orders.view", "orders.create", "orders.send_kot", "kitchen.view", "menu.view"])).toEqual([
      "Overview",
      "Orders",
      "POS",
      "Kitchen",
    ]);
  });
  it("gives a cashier Bills and their cash drawer", () => {
    expect(labels(["orders.view", "orders.create", "billing.settle", "cash_session.own"])).toEqual([
      "Overview",
      "Orders",
      "POS",
      "Bills",
      "Cash drawer",
    ]);
  });

  it("drops a group that would be empty", () => {
    expect(visibleNav(permissionSet([])).map((g) => g.label)).toEqual(["Workspace"]);
  });

  it("gives every item except Overview a permission", () => {
    const items = NAV_GROUPS.flatMap((g) => g.items);
    expect(items.filter((i) => !i.anyOf?.length).map((i) => i.label)).toEqual(["Overview"]);
  });
});
