import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { configureApiClient } from "@/lib/api/client";
import { permissionSet } from "@/lib/auth/permissions";
import { ReportsScreen } from "./ReportsScreen";

let codes: string[] = [];
vi.mock("@/components/session/SessionProvider", () => ({
  useSession: () => ({ permissions: permissionSet(codes) }),
}));

const fetchMock = vi.fn();
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
const OUTLET = "11111111-1111-1111-1111-111111111111";

const report = (slug: string, rows: Record<string, unknown>[]) => ({
  report: slug,
  code: "R2",
  title: "Daily sales",
  outlet_name: "Main",
  date_from: "2026-12-10",
  date_to: "2026-12-10",
  columns: [
    { key: "date", label: "Business date", kind: "date", basis: "ACTUAL" },
    { key: "total_billed", label: "Total billed", kind: "money", basis: "ACTUAL" },
  ],
  rows,
  totals: rows.length ? { total_billed: "1294.00" } : null,
  summary: [],
  notes: ["Voided bills are left out."],
  row_count: rows.length,
  page: 1,
  page_size: 100,
});

beforeEach(() => {
  codes = ["reports.view", "reports.inventory"];
  window.localStorage.clear();
  fetchMock.mockReset();
  fetchMock.mockImplementation(async (url: string) => {
    if (url.startsWith("/api/v1/outlets/")) {
      return json({ count: 1, next: null, previous: null, results: [{ public_id: OUTLET, name: "Main" }] });
    }
    const slug = url.split("/reports/")[1]!.split("?")[0]!;
    return json(report(slug, slug === "daily-sales" ? [{ date: "2026-12-10", total_billed: "1294.00" }] : []));
  });
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch, onUnauthorized: null });
});

describe("ReportsScreen", () => {
  it("shows the report with its total and a CSV link for the same dates", async () => {
    render(<ReportsScreen />);
    await waitFor(() => expect(screen.getByRole("table")).toBeInTheDocument());
    expect(screen.getAllByText("₹1,294.00")).toHaveLength(2); // the row and the total
    expect(screen.getByText("Voided bills are left out.")).toBeInTheDocument();
    const href = screen.getByRole("link", { name: "Download CSV" }).getAttribute("href")!;
    expect(href).toMatch(/^\/api\/v1\/reports\/daily-sales\?outlet=.*&export=csv$/);
  });

  it("says so when there is no data", async () => {
    render(<ReportsScreen />);
    await waitFor(() => screen.getByLabelText("Report"));
    fireEvent.change(screen.getByLabelText("Report"), { target: { value: "items" } });
    await waitFor(() => expect(screen.getByText("Nothing to show")).toBeInTheDocument());
  });

  it("offers a cashier only their cash drawers", async () => {
    codes = ["reports.own_session"];
    render(<ReportsScreen />);
    await waitFor(() => screen.getByLabelText("Report"));
    const options = [...(screen.getByLabelText("Report") as HTMLSelectElement).options].map((o) => o.text);
    expect(options).toEqual(["Cash drawers"]);
  });
});
