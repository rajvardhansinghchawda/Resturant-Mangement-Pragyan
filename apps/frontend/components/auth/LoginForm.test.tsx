import { Activity } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { configureApiClient } from "@/lib/api/client";
import { LoginForm } from "./LoginForm";

const replace = vi.fn();
let search = new URLSearchParams();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
  useSearchParams: () => search,
}));

const fetchMock = vi.fn();
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

beforeEach(() => {
  replace.mockClear();
  fetchMock.mockReset();
  search = new URLSearchParams();
  document.cookie = "csrftoken=abc";
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch, onUnauthorized: null });
});

function submit(email: string, password: string) {
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: email } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: password } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("LoginForm", () => {
  it("signs in and returns to ?next=", async () => {
    search = new URLSearchParams("next=/reports");
    fetchMock.mockResolvedValue(json(200, { user: {}, permissions: [] }));
    render(<LoginForm />);
    submit("cashier@desirasoi.test", "secret-password");
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/reports"));
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe("/api/v1/auth/login");
    expect(JSON.parse(init.body)).toEqual({ email: "cashier@desirasoi.test", password: "secret-password" });
    expect(init.headers["X-CSRFToken"]).toBe("abc");
  });

  it("ignores a ?next= that points to another site", async () => {
    search = new URLSearchParams("next=//evil.test");
    fetchMock.mockResolvedValue(json(200, {}));
    render(<LoginForm />);
    submit("a@b.test", "x");
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/"));
  });

  it("shows the API's message and clears the password on failure", async () => {
    fetchMock.mockResolvedValue(
      json(400, { error: { code: "invalid_credentials", message: "Email or password is wrong.", details: {} } }),
    );
    render(<LoginForm />);
    submit("a@b.test", "wrong");
    expect(await screen.findByRole("alert")).toHaveTextContent("Email or password is wrong.");
    expect(screen.getByLabelText("Password")).toHaveValue("");
    expect(replace).not.toHaveBeenCalled();
  });

  it("fetches the CSRF cookie first when it is missing", async () => {
    document.cookie = "csrftoken=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
    fetchMock.mockImplementation(async (url: string) => {
      if (url === "/api/v1/auth/csrf") {
        document.cookie = "csrftoken=fresh";
        return json(200, { csrf_token: "fresh" });
      }
      return json(200, {});
    });
    render(<LoginForm />);
    submit("a@b.test", "x");
    await waitFor(() => expect(replace).toHaveBeenCalled());
    expect(fetchMock.mock.calls.map((c) => c[0])).toEqual(["/api/v1/auth/csrf", "/api/v1/auth/login"]);
    expect(fetchMock.mock.calls[1]![1].headers["X-CSRFToken"]).toBe("fresh");
  });

  it("re-enables Sign in and clears the password when returning via Activity after logout", async () => {
    fetchMock.mockResolvedValue(json(200, { user: {}, permissions: [] }));
    const { rerender } = render(
      <Activity mode="visible">
        <LoginForm />
      </Activity>,
    );
    submit("owner@desirasoi.test", "dev-owner-pass-123");
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/"));

    rerender(
      <Activity mode="hidden">
        <LoginForm />
      </Activity>,
    );
    rerender(
      <Activity mode="visible">
        <LoginForm />
      </Activity>,
    );

    const btn = screen.getByRole("button", { name: "Sign in" });
    expect(btn).toBeEnabled();
    expect(screen.getByLabelText("Password")).toHaveValue("");
  });
});
