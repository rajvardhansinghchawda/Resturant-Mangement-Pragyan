import { Activity } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiFetch, configureApiClient } from "@/lib/api/client";
import { SessionProvider, useCan, useSession } from "./SessionProvider";

const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }), usePathname: () => "/" }));

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const envelope = (code: string, message: string) => ({
  error: { code, message, details: {}, request_id: "req-1" },
});

const ME = {
  user: { public_id: "u-1", email: "kitchen@desirasoi.test", full_name: "Kitchen Person" },
  role: "KITCHEN",
  role_name: "Kitchen",
  permissions: ["kitchen.view", "kitchen.update_status"],
  all_outlets: false,
  outlets: [{ public_id: "o-1", code: "MAIN", name: "Main outlet" }],
  has_pin: false,
};
const CONTEXT = {
  tenant: { name: "Desi Rasoi", slug: "desirasoi" },
  branding: { name: "Desi Rasoi", initial: "D", subtitle: "", accent_color: null, time_zone: "Asia/Kolkata" },
};

let routes: Record<string, () => Response>;
const fetchMock = vi.fn(async (url: string) => {
  const route = routes[url];
  if (!route) throw new Error(`unexpected ${url}`);
  return route();
});

beforeEach(() => {
  replace.mockClear();
  fetchMock.mockClear();
  routes = {
    "/api/v1/tenant/context": () => json(200, CONTEXT),
    "/api/v1/auth/me": () => json(200, ME),
    "/api/v1/auth/logout": () => new Response(null, { status: 204 }),
  };
  configureApiClient({
    fetch: fetchMock as unknown as typeof fetch,
    sleep: () => Promise.resolve(),
    onUnauthorized: null,
  });
});

function Probe() {
  const { me, branding, logout } = useSession();
  const canCook = useCan("kitchen.update_status");
  const canVoid = useCan("billing.void");
  return (
    <div>
      <p>
        {me.user.full_name} at {branding.name}
      </p>
      <p>cook:{String(canCook)} void:{String(canVoid)}</p>
      <button type="button" onClick={() => void logout()}>
        out
      </button>
    </div>
  );
}

const mount = () =>
  render(
    <SessionProvider>
      <Probe />
    </SessionProvider>,
  );

describe("SessionProvider", () => {
  it("loads the user and tenant, then exposes permissions", async () => {
    mount();
    expect(screen.getByRole("status")).toHaveTextContent(/Opening/);
    expect(await screen.findByText("Kitchen Person at Desi Rasoi")).toBeInTheDocument();
    expect(screen.getByText("cook:true void:false")).toBeInTheDocument();
  });

  it("sends a signed-out visitor to /login", async () => {
    routes["/api/v1/auth/me"] = () => json(401, envelope("not_authenticated", "Please log in."));
    mount();
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/login"));
  });

  it("sends the user to /login when a later call gets 401 (session ended elsewhere)", async () => {
    mount();
    await screen.findByText("Kitchen Person at Desi Rasoi");
    routes["/api/v1/outlets/"] = () => json(401, envelope("not_authenticated", "Please log in."));
    await expect(apiFetch("/outlets/")).rejects.toMatchObject({ status: 401 });
    expect(replace).toHaveBeenCalledWith("/login");
  });

  it("shows the suspended notice for 423", async () => {
    const message = "This restaurant's account is suspended. Please contact support.";
    routes["/api/v1/tenant/context"] = () => json(423, envelope("tenant_suspended", message));
    mount();
    expect(await screen.findByRole("alert")).toHaveTextContent(message);
    expect(replace).not.toHaveBeenCalled();
  });

  it("says so when no restaurant lives at this address", async () => {
    routes["/api/v1/tenant/context"] = () => json(404, envelope("not_found", "Not found."));
    mount();
    expect(await screen.findByText("No restaurant at this address")).toBeInTheDocument();
  });

  it("offers a retry when the server can't be reached", async () => {
    routes["/api/v1/auth/me"] = () => json(500, envelope("server_error", "Something broke on our side."));
    mount();
    expect(await screen.findByRole("alert")).toHaveTextContent("Something broke on our side.");
    routes["/api/v1/auth/me"] = () => json(200, ME);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Kitchen Person at Desi Rasoi")).toBeInTheDocument();
  });

  it("logs out and goes to /login", async () => {
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "out" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/login"));
    expect(fetchMock.mock.calls.map((c) => c[0])).toContain("/api/v1/auth/logout");
  });

  it("reloads session cleanly when re-shown via Activity after logout", async () => {
    const { rerender } = render(
      <Activity mode="visible">
        <SessionProvider>
          <Probe />
        </SessionProvider>
      </Activity>,
    );
    expect(await screen.findByText("Kitchen Person at Desi Rasoi")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "out" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/login"));

    rerender(
      <Activity mode="hidden">
        <SessionProvider>
          <Probe />
        </SessionProvider>
      </Activity>,
    );

    routes["/api/v1/auth/me"] = () =>
      json(200, { ...ME, user: { ...ME.user, full_name: "Owner Person" } });
    rerender(
      <Activity mode="visible">
        <SessionProvider>
          <Probe />
        </SessionProvider>
      </Activity>,
    );
    expect(await screen.findByText("Owner Person at Desi Rasoi")).toBeInTheDocument();
  });
});
