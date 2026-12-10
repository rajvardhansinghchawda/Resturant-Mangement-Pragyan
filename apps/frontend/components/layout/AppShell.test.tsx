import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { permissionSet } from "@/lib/auth/permissions";
import { DEFAULT_BRANDING } from "@/lib/branding";
import { AppShell } from "./AppShell";
import type { ShellUser } from "./UserMenu";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));

const USER: ShellUser = {
  fullName: "Asha Verma",
  email: "asha@desirasoi.test",
  roleName: "Cashier",
  outlets: "Main outlet",
};
// What GET /auth/me gives a cashier (build plan §3), trimmed to the codes the nav uses.
const CASHIER = permissionSet(["orders.view", "orders.create", "billing.settle", "menu.view", "reports.own_session"]);
const OWNER = permissionSet([
  "orders.view",
  "billing.settle",
  "kitchen.view",
  "inventory.view",
  "menu.edit",
  "reports.view",
  "settings.manage",
  "users.manage",
  "dashboard.view",
]);

function shell(props: Partial<Parameters<typeof AppShell>[0]> = {}) {
  return render(
    <AppShell branding={DEFAULT_BRANDING} permissions={OWNER} user={USER} onLogout={() => {}} {...props}>
      <p>content</p>
    </AppShell>,
  );
}

describe("AppShell", () => {
  it("shows tenant branding, not hard-coded demo data", () => {
    shell({ branding: { ...DEFAULT_BRANDING, name: "Test Cafe", initial: "T", subtitle: "Indore" } });
    expect(screen.getByText("Test Cafe")).toBeInTheDocument();
    expect(screen.getByText("Indore")).toBeInTheDocument();
    expect(screen.queryByText(/Desi Rasoi/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Interactive demo/i)).not.toBeInTheDocument();
  });

  it("marks the current page and links every module", () => {
    shell();
    expect(screen.getByRole("link", { name: "Overview" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Orders" })).toHaveAttribute("href", "/orders");
    expect(screen.getByRole("link", { name: "Inventory" })).toHaveAttribute("href", "/inventory");
    expect(screen.getByRole("link", { name: "Reports" })).toHaveAttribute("href", "/reports");
  });

  it("hides modules the role has no permission for", () => {
    shell({ permissions: CASHIER });
    const nav = screen.getByRole("navigation");
    for (const visible of ["Overview", "Orders", "POS", "Reports"]) {
      expect(nav).toHaveTextContent(visible);
    }
    for (const hidden of ["Kitchen", "Inventory", "Menu", "Settings"]) {
      expect(nav).not.toHaveTextContent(hidden);
    }
  });

  it("shows who is signed in and logs out from the user menu", () => {
    const onLogout = vi.fn();
    shell({ onLogout });
    fireEvent.click(screen.getByRole("button", { name: /Asha Verma/ }));
    expect(screen.getByText("asha@desirasoi.test")).toBeInTheDocument();
    expect(screen.getByText("Main outlet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Log out" }));
    expect(onLogout).toHaveBeenCalledOnce();
  });

  it("opens and closes the mobile drawer", () => {
    shell();
    const sidebar = screen.getByRole("complementary", { name: "Main navigation" });
    expect(sidebar.className).toContain("-translate-x-full");
    fireEvent.click(screen.getByRole("button", { name: "Open menu" }));
    expect(sidebar.className).not.toContain("-translate-x-full");
    fireEvent.click(screen.getByRole("button", { name: "Close menu" }));
    expect(sidebar.className).toContain("-translate-x-full");

    // Re-open and dismiss with Escape, restoring focus to the menu trigger.
    const openButton = screen.getByRole("button", { name: "Open menu" });
    fireEvent.click(openButton);
    expect(openButton).toHaveAttribute("aria-expanded", "true");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(sidebar.className).toContain("-translate-x-full");
    expect(openButton).toHaveAttribute("aria-expanded", "false");
    expect(document.activeElement).toBe(openButton);
  });
});
