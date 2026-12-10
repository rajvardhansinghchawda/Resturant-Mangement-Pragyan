import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { GoLiveView } from "./GoLiveChecklist";

const check = (code: string, ok: boolean, required = true) => ({ code, label: `Check ${code}`, ok, required, detail: "" });

describe("GoLiveView", () => {
  it("counts the required items still to do and links each to its fix", () => {
    render(
      <GoLiveView
        data={{ ready: false, checks: [check("gstin", false), check("tax_verified", false), check("tables", false, false), check("menu", true)] }}
      />,
    );
    expect(screen.getByText(/2 required items still to do/)).toBeInTheDocument();
    expect(screen.getAllByText("Required")).toHaveLength(2);
    expect(screen.getByText("Recommended")).toBeInTheDocument();
    expect(screen.getByText("Done")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Fix" }).length).toBeGreaterThanOrEqual(2);
  });

  it("says so when everything required is done", () => {
    render(<GoLiveView data={{ ready: true, checks: [check("menu", true), check("tables", false, false)] }} />);
    expect(screen.getByText(/Ready to go live/)).toBeInTheDocument();
  });
});
