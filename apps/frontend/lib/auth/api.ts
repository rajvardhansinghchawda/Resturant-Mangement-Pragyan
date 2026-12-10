/**
 * Sign-in calls (build plan Sprint 1.3, PRD AUTH-01...10). Thin wrappers over `apiFetch`
 * so pages never build URLs or bodies by hand.
 *
 * Django sets and reads the session cookie (HttpOnly); this code never sees it.
 * Login and password reset are CSRF-checked even though the caller is anonymous, so
 * each of them first makes sure the `csrftoken` cookie exists.
 */

import { apiFetch, readCookie } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

export type Me = components["schemas"]["Me"];
export type TenantContext = components["schemas"]["TenantContext"];

/** GET /auth/csrf sets the `csrftoken` cookie that `apiFetch` copies into X-CSRFToken. */
export async function ensureCsrfCookie(): Promise<void> {
  if (!readCookie("csrftoken")) await apiFetch("/auth/csrf");
}

export function fetchMe(): Promise<Me> {
  return apiFetch<Me>("/auth/me");
}

/** Restaurant name and branding for this hostname. Open to anyone (the login page uses it). */
export function fetchTenantContext(): Promise<TenantContext> {
  return apiFetch<TenantContext>("/tenant/context");
}

export async function login(email: string, password: string): Promise<Me> {
  await ensureCsrfCookie();
  return apiFetch<Me>("/auth/login", { method: "POST", body: { email, password } });
}

export function logout(): Promise<void> {
  return apiFetch<void>("/auth/logout", { method: "POST" });
}

/** Always "accepted", whether or not the email belongs to someone (no account probing). */
export async function requestPasswordReset(email: string): Promise<void> {
  await ensureCsrfCookie();
  await apiFetch<void>("/auth/password/reset", { method: "POST", body: { email } });
}

export async function confirmPasswordReset(uid: string, token: string, newPassword: string): Promise<void> {
  await ensureCsrfCookie();
  await apiFetch<void>("/auth/password/reset/confirm", {
    method: "POST",
    body: { uid, token, new_password: newPassword },
  });
}
