import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { configureApiClient } from "@/lib/api/client";
import { MenuImport } from "./MenuImport";

const fetchMock = vi.fn();
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

beforeEach(() => {
  fetchMock.mockReset();
  document.cookie = "csrftoken=abc";
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch, onUnauthorized: null });
});

function choose(content = "category,name\n") {
  const file = new File([content], "menu.csv", { type: "text/csv" });
  fireEvent.change(screen.getByLabelText("CSV file"), { target: { files: [file] } });
}

describe("MenuImport", () => {
  it("offers a template and starts in check-only mode", () => {
    render(<MenuImport />);
    const link = screen.getByRole("link", { name: "Download the template" });
    expect(link.getAttribute("href")).toMatch(/^data:text\/csv;charset=utf-8,/);
    expect(decodeURIComponent(link.getAttribute("href") ?? "")).toContain("short_code");
    expect(screen.getByRole("button", { name: "Check file" })).toBeDisabled();
  });

  it("sends a dry run first and reports what would change", async () => {
    fetchMock.mockResolvedValue(
      json(200, { dry_run: true, rows: 3, created: 2, updated: 1, unchanged: 0, categories_created: ["Starters"], warnings: [] }),
    );
    render(<MenuImport />);
    choose();
    fireEvent.click(screen.getByRole("button", { name: "Check file" }));
    expect(await screen.findByText(/The file is fine/)).toHaveTextContent("2 new, 1 updated, 0 unchanged");
    const body = fetchMock.mock.calls[0]![1].body as FormData;
    expect(body.get("dry_run")).toBe("true");
    expect(body.get("file")).toBeInstanceOf(File);
  });

  it("lists every problem by line when the file is rejected", async () => {
    fetchMock.mockResolvedValue(
      json(400, {
        error: {
          code: "validation_failed",
          message: "2 rows have problems. Nothing was imported.",
          request_id: "r",
          details: {
            error_count: 2,
            rows: [
              { line: 3, column: "base_price", message: "Enter a price like 120 or 120.50." },
              { line: 5, column: "tax_category", message: "No active tax category called “GST 12”." },
            ],
          },
        },
      }),
    );
    render(<MenuImport />);
    choose();
    fireEvent.click(screen.getByRole("switch", { name: /Check only/ }));
    fireEvent.click(screen.getByRole("button", { name: "Import" }));
    await screen.findByText("Nothing was imported");
    expect(screen.getByText("2 rows have problems. Nothing was imported.")).toBeInTheDocument();
    const rows = screen.getAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(rows[1]).toHaveTextContent("3base_priceEnter a price like 120 or 120.50.");
    expect((fetchMock.mock.calls[0]![1].body as FormData).get("dry_run")).toBe("false");
  });

  it("clears the last result when another file is chosen", async () => {
    fetchMock.mockResolvedValue(
      json(200, { dry_run: true, rows: 1, created: 1, updated: 0, unchanged: 0, categories_created: [], warnings: ["Heads up"] }),
    );
    render(<MenuImport />);
    choose();
    fireEvent.click(screen.getByRole("button", { name: "Check file" }));
    await screen.findByText("Heads up");
    choose("other");
    await waitFor(() => expect(screen.queryByText("Heads up")).not.toBeInTheDocument());
  });
});
