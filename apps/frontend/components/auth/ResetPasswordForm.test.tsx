import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { configureApiClient } from "@/lib/api/client";
import { ResetPasswordForm } from "./ResetPasswordForm";

let search = new URLSearchParams();
vi.mock("next/navigation", () => ({ useSearchParams: () => search }));

const fetchMock = vi.fn();
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

beforeEach(() => {
  fetchMock.mockReset();
  search = new URLSearchParams("uid=u-1&token=t-1");
  document.cookie = "csrftoken=abc";
  configureApiClient({ fetch: fetchMock as unknown as typeof fetch });
});

function fill(password: string, again = password) {
  fireEvent.change(screen.getByLabelText("New password"), { target: { value: password } });
  fireEvent.change(screen.getByLabelText("Type it again"), { target: { value: again } });
  fireEvent.click(screen.getByRole("button", { name: "Set password" }));
}

describe("ResetPasswordForm", () => {
  it("sets the password from the emailed link", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
    render(<ResetPasswordForm />);
    fill("brand-new-password-42");
    expect(await screen.findByText(/Your password is set/)).toBeInTheDocument();
    expect(JSON.parse(fetchMock.mock.calls[0]![1].body)).toEqual({
      uid: "u-1",
      token: "t-1",
      new_password: "brand-new-password-42",
    });
  });

  it("catches a typo before calling the API", () => {
    render(<ResetPasswordForm />);
    fill("brand-new-password-42", "brand-new-password-43");
    expect(screen.getByText("The two passwords are different.")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shows password rules from the API next to the field", async () => {
    fetchMock.mockResolvedValue(
      json(400, {
        error: {
          code: "validation_error",
          message: "Some fields are invalid.",
          details: { field_errors: { new_password: ["This password is too common."] } },
        },
      }),
    );
    render(<ResetPasswordForm />);
    fill("password123");
    expect(await screen.findByText("This password is too common.")).toBeInTheDocument();
  });

  it("explains an expired or used link (T10)", async () => {
    fetchMock.mockResolvedValue(
      json(400, {
        error: {
          code: "validation_error",
          message: "Some fields are invalid.",
          details: { field_errors: { token: ["This link has expired or was already used."] } },
        },
      }),
    );
    render(<ResetPasswordForm />);
    fill("brand-new-password-42");
    expect(await screen.findByRole("link", { name: "Get a new link" })).toBeInTheDocument();
  });

  it("refuses a link without uid or token", () => {
    search = new URLSearchParams();
    render(<ResetPasswordForm />);
    expect(screen.getByRole("alert")).toHaveTextContent(/expired or was already used/);
  });
});
