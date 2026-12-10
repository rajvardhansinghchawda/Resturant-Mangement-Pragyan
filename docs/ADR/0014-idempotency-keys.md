# ADR 0014: Idempotency keys: what is stored, for whom, and for how long

- Status: Accepted
- Date: 2026-12-10
- Build plan: §6.2 (idempotency), §6.8 (flaky network), §4 Sprint 3 task 3.3
- Code: `apps/tenant/idempotency/` (`models.py`, `decorators.py`, `tasks.py`), `config/celery.py` (beat entry), `apps/frontend/lib/api/client.ts`, `apps/frontend/components/pos/PosScreen.tsx`

## Context

A POS on restaurant Wi-Fi loses answers. The waiter taps "Send to kitchen", the request reaches the server and the KOT is created, but the answer never arrives. The browser (or the waiter) tries again. Without protection that second request:
- sends a second KOT;
- uses a second order number;
- for a payment (Sprint 4), takes the money twice.

The build plan (§6.2) asks for an `Idempotency-Key` header on every action that changes money or what the kitchen sees. The same key with the same body returns the first answer; the same key with a different body is refused.

Some details aren't fixed by the plan:
- Should failures be stored and replayed?
- What is the scope of a key?
- What happens while the first request is still running?
- How long are keys kept?

## Decision

**A decorator, not middleware.** `@idempotent()` wraps the view methods that need it. It is used on: place, send KOT, cancel, void, cancel an item, and add items to an order that has been placed. Middleware would have to guess which endpoints need keys and parse bodies twice. The decorator sits on the views the role matrix already lists, and its test sends the header exactly where it is required.

**Scope: key + user + endpoint.** The record's unique constraint is `(key, user_id, endpoint)`, where endpoint is `"<METHOD> <path>"`.
- The same key from another cashier is a different request.
- The same key on another order's `place` is a different request.
- A client that reuses one key per screen, by mistake, can't replay the wrong order's answer.

**Only 2xx answers are stored.**
- A failed action stores nothing. Examples: an unavailable item (409), a wrong manager PIN (403), an empty order (400).
- The claim is released, so the person fixes the problem and taps again with the **same** key, which keeps the client simple.
- Storing errors would force a new key after every correction. A client that got that wrong would replay an old error forever.

**Claim first, in its own transaction.** Before the action runs, the decorator inserts an `IN_PROGRESS` row and commits it.
- A second request with the same key and body, arriving while the first is still running, gets `409 concurrent_update` ("still being processed") at once. It does not wait on a lock or run the action a second time.
- When the action succeeds, the row becomes `DONE`, holding the status code and the JSON body.
- On an exception or a non-2xx answer, the row is deleted.

**Body check.** The request body is hashed: sha256 of the JSON with sorted keys. The same key with a different hash returns `422 idempotency_key_reused`.

**Replays are marked.** A replayed answer carries `Idempotent-Replayed: true`, with the original status code and body.

**24 hours.**
- A record older than 24 h is treated as absent: it is deleted and the key is claimed again.
- Celery beat runs `idempotency.purge_expired` every night at 22:15 UTC, which is 03:45 IST, before the business-day cutoff. It deletes expired rows in every active tenant.

**Keys are made by the client when the person starts the action.**
- The POS keeps them in the saved cart (`Draft.pending`), so they survive a reload.
- It drops them only when the send succeeds.
- `apiFetch` retries network failures and 502/503/504 up to three times, but only for requests that carry a key.

**Creating an order uses a client id instead of a key.** The POS makes the order's `public_id`. Sending the same create again returns the existing order (200 instead of 201). That is simpler than a key for an endpoint whose result is "this order exists".

## Consequences

- Tables: one per tenant schema (`idempotency_idempotencyrecord`), small, because rows are deleted after a day.
- Every idempotent view is in the role matrix's `IDEMPOTENT` set; the matrix sends a key for them. A missing key is `400 idempotency_key_required`, which the matrix would report as a failure for allowed roles.
- An action that took longer than 24 h to retry runs again. That is acceptable: nothing in the POS retries that late.
- Adding items to a **draft** doesn't require a key (drafts are version-checked instead). The POS still sends one, so a lost answer can't add the cart twice.
- Tests: `tests/test_idempotency.py` (replay, missing or bad key, different body, failure not stored, per-user and per-endpoint scope, in-progress 409, expiry and purge). `tools/concurrency_check.py` runs real parallel requests: five places with the same key give one order number and one KOT.
