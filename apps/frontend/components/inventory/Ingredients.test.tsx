import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { configureApiClient } from "@/lib/api/client";
import type { Ingredient } from "@/lib/inventory/api";
import { IngredientForm } from "./Ingredients";

vi.mock("@/components/session/SessionProvider", () => ({ useCan: () => true }));
vi.mock("@/components/orders/useOutletChoice", () => ({
  useOutletChoice: () => ({ list: [], outlet: undefined, choose: () => {} }),
  OutletPicker: () => null,
}));

const fetchMock = vi.fn();
const PANEER: Ingredient = {
  public_id: "i1",
  name: "Paneer",
  category: "Dairy",
  base_uom: "g",
  purchase_uom: null,
  is_active: true,
  version: 1,
  conversions: [],
  levels: [],
};

beforeEach(() => {
  fetchMock.mockReset();
  document.cookie = "csrftoken=abc";
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch, onUnauthorized: null });
});

it("names the recipes that stop an ingredient being archived (I7)", async () => {
  fetchMock.mockResolvedValue(
    new Response(
      JSON.stringify({
        error: {
          code: "validation_error",
          message: "Remove this ingredient from its recipes before archiving it.",
          details: { field_errors: { is_active: ["Paneer Tikka, Paneer Butter Masala"] } },
        },
      }),
      { status: 400, headers: { "Content-Type": "application/json" } },
    ),
  );
  render(<IngredientForm ingredient={PANEER} units={[]} onSaved={() => {}} />);
  fireEvent.click(screen.getByRole("button", { name: "Archive" }));
  await waitFor(() => expect(screen.getByText("Used in: Paneer Tikka, Paneer Butter Masala")).toBeInTheDocument());
});
