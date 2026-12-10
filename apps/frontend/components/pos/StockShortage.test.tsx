import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { configureApiClient } from "@/lib/api/client";
import { StockShortage } from "./StockShortage";

let canOverride = false;
vi.mock("@/components/session/SessionProvider", () => ({ useCan: () => canOverride }));

const fetchMock = vi.fn();
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const MANAGER = "22222222-2222-2222-2222-222222222222";
const SHORT = [{ ingredient: "i1", name: "Paneer", available: "50.000", needed: "189.000", unit: "g" }];

beforeEach(() => {
  canOverride = false;
  fetchMock.mockReset();
  fetchMock.mockResolvedValue(
    json(200, { count: 1, next: null, previous: null, results: [{ public_id: MANAGER, full_name: "Meera Manager", role: "MANAGER" }] }),
  );
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch, onUnauthorized: null });
});

describe("StockShortage", () => {
  it("says what is short and lets an approver send anyway", () => {
    canOverride = true;
    const onSend = vi.fn();
    render(<StockShortage shortages={SHORT} outlet="o1" busy={false} onSend={onSend} />);
    expect(screen.getByTestId("stock-shortage")).toHaveTextContent("Paneer: needs 189 g, 50 g recorded");
    expect(screen.queryByLabelText("Their PIN")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Send anyway" }));
    expect(onSend).toHaveBeenCalledWith({ allow_negative_stock: true });
  });

  it("asks anyone else for a manager's PIN first", async () => {
    const onSend = vi.fn();
    render(<StockShortage shortages={SHORT} outlet="o1" busy={false} onSend={onSend} />);
    const send = screen.getByRole("button", { name: "Send anyway" });
    expect(send).toBeDisabled();
    expect(fetchMock.mock.calls[0]![0]).toContain("permission=inventory.adjust.approve");
    await waitFor(() => expect(screen.getByLabelText("Approved by")).toHaveDisplayValue("Meera Manager (manager)"));
    fireEvent.change(screen.getByLabelText("Their PIN"), { target: { value: "4321" } });
    fireEvent.click(send);
    expect(onSend).toHaveBeenCalledWith({ allow_negative_stock: true, approval: { approver_id: MANAGER, pin: "4321" } });
  });
});
