import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { configureApiClient } from "@/lib/api/client";
import type { Ingredient, Unit } from "@/lib/inventory/api";
import { StockOutForm } from "./StockOut";

let canApprove = false;
vi.mock("@/components/session/SessionProvider", () => ({ useCan: () => canApprove }));

const fetchMock = vi.fn();
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const OUTLET = "11111111-1111-1111-1111-111111111111";
const MANAGER = "22222222-2222-2222-2222-222222222222";
const PANEER = "33333333-3333-3333-3333-333333333333";

const UNITS: Unit[] = [
  { public_id: "u1", code: "g", name: "gram", dimension: "MASS", factor: "1", is_system: true },
  { public_id: "u2", code: "kg", name: "kilogram", dimension: "MASS", factor: "1000", is_system: true },
];
const INGREDIENTS: Ingredient[] = [
  { public_id: PANEER, name: "Paneer", category: "Dairy", base_uom: "g", purchase_uom: "kg", is_active: true, version: 1, conversions: [], levels: [] },
];

type Route = (url: string, init: RequestInit | undefined) => Response | undefined;
function serve(route: Route) {
  fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
    const hit = route(url, init);
    if (hit) return hit;
    if (url.includes("/approvals/approvers")) {
      return json(200, { count: 1, next: null, previous: null, results: [{ public_id: MANAGER, full_name: "Meera Manager", role: "MANAGER" }] });
    }
    throw new Error(`unexpected ${init?.method ?? "GET"} ${url}`);
  });
}
const posts = (path: string) =>
  fetchMock.mock.calls.filter(([url, init]) => url === path && (init as RequestInit | undefined)?.method === "POST") as [string, RequestInit][];

beforeEach(() => {
  canApprove = false;
  fetchMock.mockReset();
  document.cookie = "csrftoken=abc";
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch, onUnauthorized: null });
});

function fill(quantity: string, uom: string) {
  fireEvent.change(screen.getByLabelText("Ingredient"), { target: { value: PANEER } });
  fireEvent.change(screen.getByLabelText("Quantity"), { target: { value: quantity } });
  fireEvent.change(screen.getByLabelText("Unit"), { target: { value: uom } });
}

describe("StockOutForm", () => {
  it("says what 2 kg means before saving (I17) and asks for a PIN above the limit", async () => {
    serve((url) =>
      url.endsWith("/inventory/preview")
        ? json(200, { base_quantity: "2000.000", base_uom: "g", on_hand: "5000.000", avg_cost: "0.380000", value: "760.00", limit: "500.00", needs_approval: true })
        : url.endsWith("/inventory/wastage/")
          ? json(201, { public_id: "w1", ingredient_name: "Paneer", base_quantity: "2000.000", base_uom: "g" })
          : undefined,
    );
    const onSaved = vi.fn();
    render(<StockOutForm kind="WASTAGE" outlet={OUTLET} ingredients={INGREDIENTS} units={UNITS} onSaved={onSaved} />);
    fill("2", "kg");
    await waitFor(() => expect(screen.getByTestId("preview")).toHaveTextContent("That is 2,000 g, worth ₹760.00. On hand: 5,000 g."));
    expect(screen.getByTestId("preview")).toHaveTextContent("Above the ₹500.00 limit: a manager must approve.");
    const preview = JSON.parse(posts("/api/v1/inventory/preview").at(-1)![1].body as string);
    expect(preview).toEqual({ outlet: OUTLET, ingredient: PANEER, quantity: "2", uom: "kg", kind: "WASTAGE" });

    await waitFor(() => expect(screen.getByLabelText("Approved by")).toHaveDisplayValue("Meera Manager (manager)"));
    fireEvent.change(screen.getByLabelText("Their PIN"), { target: { value: "4321" } });
    fireEvent.click(screen.getByRole("button", { name: "Record wastage" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    const [call] = posts("/api/v1/inventory/wastage/");
    expect(JSON.parse(call![1].body as string)).toEqual({
      outlet: OUTLET,
      ingredient: PANEER,
      quantity: "2",
      uom: "kg",
      note: "",
      reason: "SPOILED",
      approval: { approver_id: MANAGER, pin: "4321" },
    });
    expect((call![1].headers as Record<string, string>)["Idempotency-Key"]).toBeTruthy();
    expect(screen.getByText("Wastage saved: Paneer 2,000 g.")).toBeInTheDocument();
  });

  it("won't take out more than there is", async () => {
    serve((url) =>
      url.endsWith("/inventory/preview")
        ? json(200, { base_quantity: "800.000", base_uom: "g", on_hand: "500.000", avg_cost: "0.380000", value: "304.00", limit: "500.00", needs_approval: false })
        : undefined,
    );
    render(<StockOutForm kind="ADJUSTMENT" outlet={OUTLET} ingredients={INGREDIENTS} units={UNITS} onSaved={() => {}} />);
    fill("800", "g");
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "Spilt" } });
    await waitFor(() => expect(screen.getByTestId("preview")).toHaveTextContent("That is more than there is."));
    expect(screen.getByRole("button", { name: "Save adjustment" })).toBeDisabled();
    expect(screen.queryByLabelText("Their PIN")).toBeNull();
  });

  it("shows the PIN fields when the server asks for approval after all", async () => {
    serve((url) =>
      url.endsWith("/inventory/preview")
        ? json(200, { base_quantity: "100.000", base_uom: "g", on_hand: "500.000", avg_cost: "0.380000", value: "38.00", limit: "500.00", needs_approval: false })
        : url.endsWith("/inventory/adjustments/")
          ? json(403, { error: { code: "approval_required", message: "A manager must approve this with their PIN.", details: {} } })
          : undefined,
    );
    render(<StockOutForm kind="ADJUSTMENT" outlet={OUTLET} ingredients={INGREDIENTS} units={UNITS} onSaved={() => {}} />);
    fill("100", "g");
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "Recount" } });
    await waitFor(() => expect(screen.getByTestId("preview")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "Save adjustment" }));
    await waitFor(() => expect(screen.getByLabelText("Their PIN")).toBeInTheDocument());
    expect(screen.getByText("A manager must approve this with their PIN.")).toBeInTheDocument();
  });
});
