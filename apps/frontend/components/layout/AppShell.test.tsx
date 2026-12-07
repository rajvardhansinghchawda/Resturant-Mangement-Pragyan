import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DEFAULT_BRANDING } from "@/lib/branding";
import { AppShell } from "./AppShell";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));

describe("AppShell", () => {
  it("shows tenant branding, not hard-coded demo data", () => {
    render(
      <AppShell branding={{ ...DEFAULT_BRANDING, name: "Test Cafe", initial: "T", subtitle: "Indore" }}>
        <p>content</p>
      </AppShell>,
    );
    expect(screen.getByText("Test Cafe")).toBeInTheDocument();
    expect(screen.getByText("Indore")).toBeInTheDocument();
    expect(screen.queryByText(/Desi Rasoi/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Interactive demo/i)).not.toBeInTheDocument();
  });

  it("marks the current page and leaves unbuilt modules unlinked", () => {
    render(<AppShell branding={DEFAULT_BRANDING}>x</AppShell>);
    expect(screen.getByRole("link", { name: "Overview" })).toHaveAttribute("aria-current", "page");
    expect(screen.queryByRole("link", { name: /Orders/ })).not.toBeInTheDocument();
    expect(screen.getByText("Orders").closest("[aria-disabled]")).toHaveAttribute("aria-disabled", "true");
  });

  it("opens and closes the mobile drawer", () => {
    render(<AppShell branding={DEFAULT_BRANDING}>x</AppShell>);
    const sidebar = screen.getByRole("complementary", { name: "Main navigation" });
    expect(sidebar.className).toContain("-translate-x-full");
    fireEvent.click(screen.getByRole("button", { name: "Open menu" }));
    expect(sidebar.className).not.toContain("-translate-x-full");
    fireEvent.click(screen.getByRole("button", { name: "Close menu" }));
    expect(sidebar.className).toContain("-translate-x-full");
  });
});
