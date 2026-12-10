import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { configureApiClient } from "@/lib/api/client";
import { AvailabilityGrid } from "./AvailabilityGrid";

const fetchMock = vi.fn();
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const page = (results: unknown[]) => ({ count: results.length, next: null, previous: null, results });
const OUTLET = "11111111-1111-1111-1111-111111111111";
const item = (id: string, name: string, available: boolean) => ({
  public_id: id,
  name,
  short_code: name.slice(0, 3).toUpperCase(),
  food_type: "VEG",
  outlets: [{ outlet: OUTLET, is_available: available }],
});
let soldOut = false;

beforeEach(() => {
  soldOut = false;
  fetchMock.mockReset();
  fetchMock.mockImplementation((url: string, init?: RequestInit) => {
    if (url.startsWith("/api/v1/outlets/")) return Promise.resolve(json(200, page([{ public_id: OUTLET, name: "Vijaynagar" }])));
    if (init?.method === "PATCH") {
      soldOut = !soldOut;
      return Promise.resolve(json(200, {}));
    }
    return Promise.resolve(json(200, page([item("a", "Paneer Tikka", !soldOut), item("b", "Masala Dosa", true)])));
  });
  document.cookie = "csrftoken=abc";
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch, onUnauthorized: null });
});

describe("AvailabilityGrid", () => {
  it("marks an item sold out at the outlet and shows the count", async () => {
    render(<AvailabilityGrid />);
    const toggle = await screen.findByRole("switch", { name: "Paneer Tikka available at Vijaynagar" });
    expect(screen.getByText("Everything is on at Vijaynagar.")).toBeInTheDocument();
    fireEvent.click(toggle);
    await waitFor(() => expect(screen.getByText("1 item sold out at Vijaynagar.")).toBeInTheDocument());
    const patch = fetchMock.mock.calls.find(([, init]) => (init as RequestInit | undefined)?.method === "PATCH")!;
    expect(patch[0]).toBe("/api/v1/menu/items/a/availability");
    expect(JSON.parse(patch[1].body as string)).toEqual({ outlet: OUTLET, is_available: false });
    expect(screen.getByRole("switch", { name: "Paneer Tikka available at Vijaynagar" })).toHaveAttribute("aria-checked", "false");
  });
});
