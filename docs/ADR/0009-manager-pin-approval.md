# ADR 0009: Manager PIN approval is one step, checked inside the action's own request

- Status: Accepted (implemented in Sprint 1, task 1.5; first used by voids and refunds in Sprints 3–5)
- Date: 2026-12-08
- Build plan: §3 "Approval flow", "Manager PIN rules", edge case T11 · PRD §8.4

## Context

Some actions (void a bill, cancel after the KOT, complimentary, discount above the limit) need a manager. At a busy counter the manager walks over and types a PIN on the cashier's device. The plan requires: requester and approver both recorded, PIN stored hashed, 4–6 digits, locked for 15 minutes after 5 wrong tries in 10 minutes, and the lock audited.

## Decision

**Permissions say who may ask and who may approve.** For each approvable code there is a request code: `billing.void` (may do it) and `billing.void.request` (may ask for it). A Cashier holds `billing.void.request`; a Manager holds `billing.void`; a Kitchen user holds neither.

**One helper, called by the action's own service**: [`authorize(request, code, outlet_id=..., approval=...)`](../../apps/backend/apps/tenant/access/approvals.py):

1. The user must work at that outlet, or `403 outlet_forbidden`.
2. Holds `code` → allowed; no approver.
3. Holds neither `code` nor `code.request` → `403 permission_denied`.
4. Holds only the request code and sent no `approval` → `403 approval_required` (the UI then shows the PIN dialog).
5. `approval = {"approver_id": <user public_id>, "pin": "1234"}` → the approver must be an active member who holds `code` **for that outlet** and has a PIN; the PIN is checked. Returns `Approval(actor_user_id, approver_user_id)` for the action to store and audit.

The approval travels **inside the request that does the action** (for example `POST /invoices/{id}/void` with an `approval` object). There is no separate "approval token" endpoint.

**PIN storage and lockout:** `access.ManagerPin(user_id, pin_hash, failed_count, window_started_at, locked_until)`, one row per user per tenant, hashed with Django's password hasher (Argon2). A person sets their own PIN with `PUT /api/v1/auth/pin` and must re-enter their password. Wrong PINs count inside a 10-minute window; the 5th locks the PIN for 15 minutes (`429 throttled` with `Retry-After`) and writes a `pin.locked` audit event. The counter update is committed even though the request then fails.

**Choosing an approver:** `GET /api/v1/approvals/approvers?permission=billing.void&outlet=<id>` lists active members who hold the code at that outlet and have a PIN set, so the dialog only offers people who can actually approve.

## Options considered

| Option | Why not |
| --- | --- |
| Two-step: `POST /approvals` returns a short-lived token, then the action sends the token | Two round trips on flaky Wi-Fi; a token that leaks can be replayed for another order until it expires |
| PIN alone, no approver chosen | Two managers could share a PIN with no way to tell who approved; PINs of different people could collide |
| PIN lockout in Redis | Redis is disposable (PRD §6); a restart would reset the brute-force counter |

## Consequences

- Every approvable action in later sprints calls `authorize()` first and stores both user IDs on its record and in its audit event.
- The PIN is a second factor on someone else's device, not a log-in: it never creates a session for the approver.
- A tenant's PIN rows live in its own schema, so a person's PIN differs per restaurant.
