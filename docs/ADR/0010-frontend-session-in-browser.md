# ADR 0010: The web app reads the session in the browser, not in Next.js server code

- Status: Accepted (implemented in Sprint 1, task 1.8)
- Date: 2026-12-08
- Build plan: Sprint 1.8 · PRD §17.2

## Context

The web app needs to know who is signed in, their role and permission codes, their outlets, and the restaurant's branding before it can draw the sidebar. Next.js 16 can read cookies in Server Components (with `use cache: private` and Suspense under Cache Components), or the browser can call the API itself.

Facts that matter here:

- Django owns the session. The cookie is HttpOnly, host-only and bound to a tenant (ADR 0003).
- The tenant is chosen by the `Host` header. A Next.js server call to Django would have to forward both the cookie and the original host, and keep doing it correctly for every request.
- Every other API call already goes from the browser to `/api/v1/*` on the same origin through `lib/api/client.ts`.
- Hiding a menu item is cosmetic. The API checks every permission on every request.

## Decision

- A client component, [`SessionProvider`](../../apps/frontend/components/session/SessionProvider.tsx), wraps the `(tenant)` route group. After the static shell loads it calls `GET /tenant/context` and `GET /auth/me`, then renders the app. `useSession()` and `useCan(...codes)` give components the user and their permissions.
- It handles the failure states in one place:
  - 401 → `/login?next=<page>`;
  - 423 → "account suspended" screen;
  - 404 → "no restaurant at this address";
  - anything else → an error screen with "Try again".
- It also registers itself as the API client's 401 handler, so a session that ends mid-shift (role change, deactivation, password reset elsewhere) sends the user to the login page on their next call.
- The sign-in pages (`/login`, `/forgot-password`, `/reset-password`) are a separate `(auth)` route group with no session.
- `?next=` is accepted only as a same-site path (`safeNext`), never another origin or a `javascript:` URL.

## Options considered

| Option | Why not |
| --- | --- |
| Read the session in Server Components and forward cookie + Host to Django | Extra moving parts and a second place where the tenant is derived; no security gain because the API decides anyway |
| Next.js middleware/proxy that checks the cookie before rendering | Can't validate a Django session without calling Django; would still need the browser-side 401 handling |

## Consequences

- Pages are prerendered as static shells. The first paint is a short "Loading…" screen, followed by the app.
- No user data is ever in server-rendered HTML or in Next's server cache.
- Pages inside `(tenant)` can rely on `useSession()` always being present. Data views still show their own 403 state (`ApiErrorState`, `RequirePermission`), because a permission can change while the page is open.
