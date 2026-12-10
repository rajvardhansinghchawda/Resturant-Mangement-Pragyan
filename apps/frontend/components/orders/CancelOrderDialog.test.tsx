import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { configureApiClient } from "@/lib/api/client";
import type { Order } from "@/lib/orders/api";
import { CancelOrderDialog } from "./CancelOrderDialog";

let holdsApproval = false;
vi.mock("@/components/session/SessionProvider", () => ({ useCan: () => holdsApproval }));

const fetchMock = vi.fn();
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const OUTLET = "11111111-1111-1111-1111-111111111111";
const MANAGER = "22222222-2222-2222-2222-222222222222";

const order = (status: string) =>
  ({ public_id: "o1", outlet: OUTLET, order_no: 7, status, items: [], tickets: [] }) as unknown as Order;

const posts = () =>
  fetchMock.mock.calls.filter(([, init]) => (init as RequestInit | undefined)?.method === "POST") as [string, RequestInit][];

beforeEach(() => {
  holdsApproval = false;
  fetchMock.mockReset();
  document.cookie = "csrftoken=abc";
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch, onUnauthorized: null });
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.setAttribute("open", "");
  };
});

describe("CancelOrderDialog", () => {
  it("asks a cashier for a manager's PIN to void, and retries with the same key", async () => {
    let attempt = 0;
    fetchMock.mockImplementation((url: string) => {
      if (url.startsWith("/api/v1/approvals/approvers")) {
        return Promise.resolve(json(200, { count: 1, next: null, previous: null, results: [{ public_id: MANAGER, full_name: "Meera", role: "MANAGER" }] }));
      }
      attempt += 1;
      if (attempt === 1) return Promise.resolve(json(403, { error: { code: "invalid_pin", message: "That PIN is not right.", details: {} } }));
      return Promise.resolve(json(200, { ...order("VOIDED"), status: "VOIDED" }));
    });
    const onDone = vi.fn();
    render(<CancelOrderDialog order={order("PREPARING")} open onClose={() => {}} onDone={onDone} />);
    expect(screen.getByText(/voided rather than cancelled/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "Walk-out" } });
    fireEvent.click(screen.getByLabelText(/food was already made/));
    fireEvent.change(await screen.findByLabelText("Their PIN"), { target: { value: "0000" } });
    fireEvent.click(screen.getByRole("button", { name: "Void order" }));
    expect(await screen.findByText("That PIN is not right.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Their PIN"), { target: { value: "1357" } });
    fireEvent.click(screen.getByRole("button", { name: "Void order" }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    const [first, second] = posts();
    expect(first![0]).toBe("/api/v1/orders/o1/void");
    expect(JSON.parse(second![1].body as string)).toEqual({
      reason: "Walk-out",
      food_made: true,
      approval: { approver_id: MANAGER, pin: "1357" },
    });
    const key = (call: [string, RequestInit]) => (call[1].headers as Record<string, string>)["Idempotency-Key"];
    expect(key(first!)).toBeTruthy();
    expect(key(second!)).toBe(key(first!));
  });

  it("cancels a placed order outright when allowed, and shows the PIN step if the server asks", async () => {
    fetchMock.mockImplementation((url: string) => {
      if (url.startsWith("/api/v1/approvals/approvers")) return Promise.resolve(json(200, { count: 0, next: null, previous: null, results: [] }));
      return Promise.resolve(
        json(403, { error: { code: "approval_required", message: "A manager must approve this with their PIN.", details: { permission: "orders.cancel_after_kot" } } }),
      );
    });
    render(<CancelOrderDialog order={order("PLACED")} open onClose={() => {}} onDone={() => {}} />);
    expect(screen.queryByText("Manager approval")).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "Wrong table" } });
    fireEvent.click(screen.getByRole("button", { name: "Cancel order" }));
    expect(await screen.findByText("A manager must approve this with their PIN.")).toBeInTheDocument();
    expect(await screen.findByText(/Nobody who can approve this has set an approval PIN/)).toBeInTheDocument();
    expect(posts()[0]![0]).toBe("/api/v1/orders/o1/cancel");
  });
});
