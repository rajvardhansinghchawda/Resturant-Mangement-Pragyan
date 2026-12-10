# API contract

Rules every endpoint follows, for backend developers writing endpoints and frontend developers calling them. Source: PRD §15 and build plan §6. The generated, endpoint-by-endpoint reference is `apps/backend/openapi.yaml`, browsable at http://localhost/api/v1/docs/ in development.

> **Status (Sprint 4.2):** the conventions below are implemented and tested. Sprint 1 added sign-in, staff, outlets, approvals and the audit log; Sprint 2 added restaurant set-up (profile, outlets, floor, kitchen stations, tax, invoice numbering, outlet settings, go-live) and the menu; Sprint 3 added orders and the kitchen; Sprint 4.2 added bills ([endpoint list](#endpoints-so-far)). Items marked *planned* describe behaviour fixed in the plan but not yet built.

## Base

- All endpoints are under `/api/v1/` on the tenant's own host, e.g. `http://desirasoi.localhost/api/v1/orders/`. The host decides the tenant; there is no tenant parameter.
- JSON in and out (`Content-Type: application/json`), field names in `snake_case`.
- Objects are identified by UUID `public_id`s. Database integer IDs are never exposed.
- State changes use action endpoints (`POST /orders/{id}/place`, `/void`, …), never a `PATCH` of a `status` field.
- **Path style:** collections and objects end with `/` (`/members/`, `/members/{id}/`); actions and auth endpoints don't (`/members/{id}/deactivate`, `/auth/login`).
- **Authentication:** an HttpOnly session cookie, set by `POST /auth/login`, valid only on the host (tenant) where it was made. Every write needs the `X-CSRFToken` header, copied from the `csrftoken` cookie (`GET /auth/csrf` sets it; the frontend client does all this automatically). Details: [AUTH_AND_PERMISSIONS.md](AUTH_AND_PERMISSIONS.md).
- **Hosts:** staff use their restaurant's host (`<slug>.localhost`); the platform superadmin API is on `admin.localhost` only and answers 404 anywhere else.

## Numbers, money and time

| Kind | On the wire | Example | Server type |
| --- | --- | --- | --- |
| Money | String, 2 decimals | `"280.00"` | `Decimal`, `numeric(12,2)` |
| Quantity | String, up to 3 decimals | `"0.500"` | `Decimal`, `numeric(14,3)` |
| Rate (tax %) | String, up to 4 decimals | `"0.0250"` | `Decimal`, `numeric(7,4)` |
| Timestamp | ISO 8601, always UTC (`Z`), whatever the server's local time zone (`common/timezone.py`) | `"2026-12-08T13:35:00Z"` | `timestamptz` |
| Business date | ISO date | `"2026-12-07"` | `date` (ADR 0004) |

- Money is **never** a JSON number. The server rejects floats in its own maths (`common/money.py`); the client parses money strings to paise `BigInt` (`lib/money.ts`).
- Rounding is half-up everywhere: `2.345 → 2.35`.
- Totals shown to users come from the server. The client may show a live preview, but the server's number is final.
- Display formats (client side): money `₹1,23,456.00`; date `08 Dec 2026`; time `07:05 pm`, in the outlet's time zone (default Asia/Kolkata).

## Errors

Every error response, from any endpoint and for any cause, has this shape:

```json
{
  "error": {
    "code": "invalid_transition",
    "message": "Order cannot move from CLOSED to PREPARING.",
    "details": {},
    "request_id": "4e7e0a3b59464810a538e225fc18d4c4"
  }
}
```

- `code` is stable and meant for programs; `message` is for people and may change.
- Validation errors put field messages in `details.field_errors`: `{"price": ["A valid number is required."]}`. Errors not tied to a field go under `non_field_errors`.
- `request_id` matches the `X-Request-ID` response header and the server logs.
- Server crashes return `500 server_error` with a generic message. Internal details are logged, never sent.

Backend code raises `ApiError(ErrorCode.X, "message", details={...})` from `common/errors.py`; the status comes from the table below.

| HTTP | Codes |
| --- | --- |
| 400 | `validation_error`, `idempotency_key_required`, `invalid_credentials` (login: the same answer for every kind of failure) |
| 401 | `not_authenticated` (also: session expired or ended), `session_tenant_mismatch` (a session from another tenant's host) |
| 403 | `permission_denied` (`details.permission` = the missing code; `details.reason = "csrf"` for a failed CSRF check), `outlet_forbidden`, `approval_required` (`details.permission`, and `reason`/`attempts_left` after a bad PIN) |
| 404 | `not_found` (also for other tenants' objects and unknown tenant hosts) |
| 405 | `method_not_allowed` |
| 409 | `invalid_transition`, `concurrent_update`, `item_unavailable`, `price_changed`, `insufficient_stock`, `invoice_already_issued`, `payment_exceeds_due`, `session_not_open` |
| 415 | `unsupported_media_type` |
| 422 | `idempotency_key_reused` |
| 423 | `tenant_suspended`, `maintenance_mode` |
| 429 | `throttled` (with a `Retry-After` header and `details.retry_after_seconds`) |
| 500 | `server_error` |

The frontend client also produces three codes for failures that never reached the server: `network_error`, `timeout` (both `status: 0`) and `bad_response` (the server answered with something that isn't the envelope).

## Pagination

Every list endpoint is paginated; none returns an unbounded list. A test (`tests/test_pagination.py`) walks every route and fails if a list view has no paginator.

**Page-number lists** (orders, invoices, menu items, ingredients, …): default 25, maximum 100.

```
GET /api/v1/orders/?page=2&page_size=50
{ "count": 132, "next": "…?page=3&page_size=50", "previous": "…?page=1&page_size=50", "results": [ … ] }
```

**Cursor lists** (stock movements, audit events, kitchen history), newest first by `(created_at, id)`: default 50, maximum 200.

```
GET /api/v1/stock-movements/?page_size=100
{ "next": "…?cursor=cD0yMDI2…", "previous": null, "results": [ … ] }
```

A `page_size` above the maximum is silently reduced to the maximum, not an error.

## Editing: versions, warnings and effective dates (Sprint 2)

**Versions (optimistic locking).** Every editable set-up and menu object has an integer `version`, starting at 1.
- A `PATCH` must send the `version` it was based on. If it's missing, the answer is `400 validation_error` on `version`.
- If someone else saved first, the answer is `409 concurrent_update` with `details.current_version`. Nothing is saved. Reload, re-apply the change, save again (the web app's `useSave` does the reload).
- A successful save returns the object with `version + 1`.

```
PATCH /api/v1/menu/items/{id}/   {"version": 3, "base_price": "260.00"}
→ 200 {..., "version": 4}           or   409 {"error": {"code": "concurrent_update", "details": {"current_version": 4}, …}}
```

**Warnings.** Some saves succeed but have a consequence the person should know about. Then the response is the saved object plus `warnings: ["…"]`, never an error:
- `PATCH outlets/{id}/` when the business-day cutoff changes: it applies to new orders only (S10);
- `PATCH menu/categories/{id}/` when a category with active items is deactivated: it names the items hidden from the POS (M10).

**Effective dates.** Tax configurations and tax rates have `effective_from` (inclusive) and `effective_to` (inclusive, `null` = open-ended). Two periods for the same thing may not overlap; the error names the period in force. Past bills always keep the rate they were issued with.

**Archive, don't delete.** Set-up and menu objects have no `DELETE`. Send `is_active: false`. The objects stay readable (`?include_inactive=true` or `?status=all`), so old orders and bills keep pointing at them.

**File upload.** `POST menu/import` is `multipart/form-data` (`file`, `dry_run`), the only non-JSON request. A rejected file answers `400 validation_error` with `details.rows: [{line, column, message}]` (at most 200) and `details.error_count`. Nothing is saved unless every row is valid.

**Conditional GET.** `GET menu/pos-menu/?outlet=` returns an `ETag`. Send it back as `If-None-Match` to get `304 Not Modified` while the menu is unchanged.

## Request IDs

- Send `X-Request-ID` (8–64 characters of `A–Z a–z 0–9 . _ -`) to set your own ID; otherwise the server makes one. An invalid value is replaced.
- Every response carries `X-Request-ID`. Quote it when reporting a problem.

## Idempotency (Sprint 3, [ADR 0014](ADR/0014-idempotency-keys.md))

Required now on:
- `POST orders/{id}/place`;
- `POST orders/{id}/send-kot`;
- `POST orders/{id}/cancel`;
- `POST orders/{id}/void`;
- `POST orders/{id}/items/{item_id}/cancel`;
- `POST orders/{id}/items/` once the order has been placed. It is accepted, but not required, on a draft;
- `POST orders/{id}/invoice` (Sprint 4.2).

Later sprints add payment record, credit note, goods receipt post, wastage, adjustment and stock count post.

- Header `Idempotency-Key`: 8–64 characters of `A–Z a–z 0–9 _ -`, a UUID in practice. Missing → `400 idempotency_key_required`; malformed → `400 validation_error`.
- Same key and same body within 24 h → the stored response, with the same status code and the header `Idempotent-Replayed: true`. Nothing happens twice.
- Same key, different body → `422 idempotency_key_reused`.
- Same key while the first request is still running → `409 concurrent_update`.
- Keys belong to one user and one endpoint (method + path). Only successful (2xx) answers are stored. After a failure (a wrong PIN, an unavailable item), fix the problem and retry with the same key.
- Clients create the key **when the user starts the action** (taps "Send to kitchen", opens the void dialog) and reuse it for every retry. `lib/api/client.ts` only retries writes that carry a key.
- `POST orders/` is made safe differently: the client sends the order's `public_id`, and a repeat returns the existing order (`200` instead of `201`).

## Orders (Sprint 3, [ADR 0015](ADR/0015-orders-and-kot.md))

- **States:** `DRAFT → PLACED → (ACCEPTED) → PREPARING → READY → SERVED → CLOSED` (closed once the bill is paid: dine-in when served, takeaway and delivery when ready or served), plus `CANCELLED` (before cooking) and `VOIDED` (after). A move that isn't allowed is `409 invalid_transition` with `details.current_status`.
- **READY is not set by hand.** It follows the kitchen tickets: an order is ready when every ticket still holding active lines is READY or DONE. Outlets with `kitchen_display_enabled: false` may set it with `transition`.
- **Versions:** editing a draft (`items/`, `place`) needs the `version` you loaded; `PATCH` always does. For placed orders `version` is optional.
- **Lines** carry snapshots (name, variant, modifiers, unit price, tax category, HSN/SAC, station). Later menu changes never alter them. `amount` = `unit_price × quantity`; `subtotal` is before tax and discounts (the bill is Sprint 4).
- **Unavailable items** (sold out, inactive) → `409 item_unavailable` with `details.items: [{id, name}]`, both when adding and when sending (O5).
- **Tables:** one open order per table. Opening a table that is taken → `409 invalid_transition` with `details.existing_order` and `details.order_no`.
- **Approvals:** cancel (outside the window), void and cancelling a sent line take `approval: {approver_id, pin}` like every PIN action. Without it, a role holding only `orders.cancel_after_kot.request` gets `403 approval_required`.
- **Kitchen tickets:** `kind` is `NEW` or `CANCEL`; `status` is `NEW → PREPARING → READY → DONE` (CANCEL slips: `NEW → DONE`). A second identical tap → `409 invalid_transition` with `details.current_status`.

## Bills (Sprint 4.2, [ADR 0016](ADR/0016-billing-issue.md))

- **Preview, then issue.** `POST orders/{id}/bill-preview` returns the bill exactly as `POST orders/{id}/invoice` would issue it, with the same body: `discount` (`{kind: PERCENT|FLAT, value, reason}`) and `remove_service_charge`. The preview changes nothing; the client shows its totals and never works tax out itself.
- **Numbers** look like `DRV/2627/00123` (at most 16 characters, GST Rule 46; [ADR 0012](ADR/0012-invoice-numbering.md)). A number is given only at issue.
- **One live bill per order.** A second issue → `409 invoice_already_issued` with `details.invoice` and `details.invoice_no`. Drafts, finished orders and orders with unsent lines → `409 invalid_transition` (unsent: `details.items`).
- **After billing the order is frozen** (O11): item edits, send KOT, cancel and void → `409 invoice_already_issued` until the bill is voided. `GET orders/` and `GET orders/{id}/` carry `invoice` (`{public_id, invoice_no, status, grand_total, amount_due}` or null). The floor shows `BILL_PRINTED` while it is unpaid.
- **Discounts above your limit:** the preview says `needs_approval: true` and gives `discount_limit_pct`. Issue then needs `approval: {approver_id, pin}` from someone holding `billing.discount.above_limit` whose own limit covers it; without it → `403 approval_required` with `details.permission`, `discount_pct`, `limit_pct` (`details.reason: "approver_limit"` when the approver's limit is too low). Every discount needs a `reason`.
- **Invoice status:** `ISSUED` (unpaid), `PARTIALLY_PAID`, `PAID`, `VOIDED`. A bill of ₹0.00 is `PAID` at issue.
- **Printing:** `POST invoices/{id}/print` returns the invoice plus `duplicate` (true from the second print, which is audited).
- **Complimentary** (Sprint 4.4): send `complimentary_reason` instead of a discount. The bill is ₹0.00, `is_complimentary: true`, PAID at once. It needs `billing.complimentary`, or `approval` from a holder of it (`403 approval_required` otherwise).
- **Money fields** on every invoice: `amount_paid`, `amount_credited`, `amount_refunded`, `amount_due`, where `amount_due = grand_total − amount_paid − amount_credited + amount_refunded` (a database constraint). `GET invoices/{id}/` also lists `payments` and `credit_notes`.

## Payments, voids, credit notes and cash drawers (Sprint 4.3-4.5, [ADR 0017](ADR/0017-payments-corrections-cash-drawer.md))

- **Take payment:** `POST invoices/{id}/payments` (idempotent) with `{"payments": [{"method": "CASH"|"UPI"|"CARD"|"OTHER", "amount", "tendered"?, "reference"?, "note"?}]}`. Several tenders split the bill. The answer (201) is `{invoice, payments, change}`.
- **Refusals:**
  - no open drawer for you at the bill's outlet → `409 session_not_open` (open one with `POST cash-sessions/` and retry with the same key);
  - more than is due on a non-cash tender, or a bill already paid → `409 payment_exceeds_due` with `details.amount_due` and `details.index`. Cash above the due is capped at the due, and `change` says what to give back;
  - a method switched off in the outlet's settings → `400 validation_error` on `payments[i].method`;
  - a voided bill → `409 invalid_transition`.
- **Reverse a payment:** `POST payments/{id}/reverse` (idempotent) with a `reason`. Only for payments taken on today's business date, into a drawer that is still open; otherwise `409 invalid_transition` (use a credit note). A closed order reopens.
- **Void a bill:** `POST invoices/{id}/void` (idempotent) with `{reason, then: "REBILL"|"END", food_made?}`.
  - `REBILL` leaves the order open for a new bill.
  - `END` also cancels the order, or voids it when the food was made.
  - Refused (`409 invalid_transition`) once a completed payment or a credit note exists.
- **Credit notes:**
  - `POST invoices/{id}/credit-note-preview` and `POST invoices/{id}/credit-notes` (idempotent) take `{mode: "FULL"|"LINES"|"AMOUNT", lines?: [{line_no, quantity}], amount?, refund_method: "CASH"|"UPI"|"CARD"|"OTHER"|"", refund_reference?, reason}`.
  - The preview returns the parts (lines, service charge, round-off) with the tax reversed per component, the total, and what is still `refundable`.
  - A quantity above what is left → `409 validation_error` with `details.refundable_quantity`. An unpaid bill → `409 invalid_transition` (void it instead).
  - `refund_method: ""` pays no money back and lowers what is owed. A payout needs your open drawer.
  - Numbers look like `DRVC/2627/00007`, from the current financial year. `POST credit-notes/{id}/print` says DUPLICATE from the second print.
- **Cash drawers:**
  - `POST cash-sessions/` (idempotent) `{outlet, opening_cash}` opens yours. A second open drawer at the same outlet → `409 invalid_transition` with `details.session`.
  - `GET cash-sessions/current?outlet=` returns `{"session": … | null}`.
  - `POST cash-sessions/{id}/movements` `{kind: PAY_IN|PAY_OUT, amount, reason}` records petty cash.
  - `POST cash-sessions/{id}/close` `{counted_cash, notes, approval?}` closes the drawer and returns `expected_cash`, `variance` and `totals` (per method).
  - A variance above `variance_limit` either way needs `notes` (else `400` on `notes`) and `cash_session.manage` or a manager's PIN (else `403 approval_required`).

## Inventory (Sprint 5, [ADR 0018](ADR/0018-inventory-ledger-and-consumption.md))

All under `inventory/`. Quantities are strings with 3 decimals in the ingredient's base unit (`g`, `ml` or `pc`) unless a `uom` is given; costs are rupees per base unit with 6 decimals.

- **Stock changes are movements.** `GET inventory/movements/` is the ledger (cursor-paginated; `?outlet=&ingredient=&type=<list>&business_date=&reference=<document id>`). Nothing edits or deletes a movement.
- **Writes that move stock are idempotent:** `POST inventory/opening-stock`, `receipts/`, `wastage/`, `adjustments/`, `counts/{id}/post`.
- **Opening stock** is once per ingredient and outlet (`400` after that). The answer lists `warnings` when the ingredient has already moved.
- **Receipts:** `rate` is per unit typed, before GST. GST is stored per line; stock is valued at the rate.
- **Approval:** wastage, adjustments and counts above the outlet's limit need `inventory.wastage.approve` / `inventory.adjust.approve`, or `approval: {approver_id, pin}` (`403 approval_required`). `POST inventory/preview` says beforehand whether it will.
- **Not enough stock:** wastage and adjustments out never go below zero: `409 insufficient_stock` with `details.shortages[]` (`ingredient`, `name`, `available`, `needed`, `unit`).
- **Selling at a BLOCK outlet:** `orders/{id}/place` and `send-kot` answer the same `409 insufficient_stock`. Retry with `allow_negative_stock: true` (holder of `inventory.adjust.approve`, or with `approval`). The same Idempotency-Key may be reused: a refused request releases it.
- **Stock list:** `GET inventory/stock/?outlet=&status=all|low|critical|negative|ok&search=`; `GET inventory/stock/summary?outlet=` adds counts, stock value and the `alerts`.
- **Counts:** `POST inventory/counts/` starts one (one open per outlet), `…/entries` saves counted quantities (`null` clears), `…/post` books the differences, `…/cancel` drops it.

## Health endpoints

Answered on any host, before tenant lookup, with no log-in. They report only up or down.

| Endpoint | Meaning | Response |
| --- | --- | --- |
| `GET /api/v1/health/live` | The backend process is running | `200 {"status": "ok"}` |
| `GET /api/v1/health/ready` | PostgreSQL and Redis both answer | `200 {"status": "ok", "checks": {"database": "ok", "redis": "ok"}}`, or `503` with `"fail"` for the broken check |

## OpenAPI and generated types

- `apps/backend/openapi.yaml` is generated by drf-spectacular from the code. Never edit it by hand.
- `apps/frontend/lib/api/schema.d.ts` is generated from it by openapi-typescript. Never edit it by hand.
- After any API change, regenerate both (commands in [DEVELOPMENT.md](DEVELOPMENT.md#api-schema-and-frontend-types)) and commit them with the change. CI fails if they are stale.
- The interactive docs (`/api/v1/docs/`) and the raw schema (`/api/v1/schema/`) are open in development and limited to platform staff elsewhere.

## Endpoints so far

All under `/api/v1/`. Exact request and response shapes are in `openapi.yaml` and the `/api/v1/docs/` page. Permissions are the codes from the build plan §3 (`apps/tenant/access/catalog.py`).

| Endpoint | Permission | Sprint |
| --- | --- | --- |
| `GET auth/csrf` · `POST auth/login` · `POST auth/password/reset` · `POST auth/password/reset/confirm` · `GET tenant/context` | none (anonymous) | 1 |
| `POST auth/logout` · `GET auth/me` · `POST auth/password/change` | signed in | 1 |
| `PUT auth/pin` | active member | 1 |
| `GET outlets/` · `GET outlets/{id}/` | active member; only their outlets | 1 |
| `GET approvals/approvers?permission=&outlet=` | active member | 1 |
| `GET/POST members/` · `GET/PATCH members/{id}/` · `POST members/{id}/deactivate` · `POST members/{id}/reactivate` | `users.manage` | 1 |
| `GET audit/events/` (cursor-paginated; `?action=&target_type=&target_id=`) | `audit.view`; managers see their outlets only | 1 |
| `GET/POST superadmin/tenants/` · `GET superadmin/tenants/{slug}/` · `POST …/retry` · `POST …/suspend` · `POST …/activate` | platform superadmin, `admin.localhost` only | 1 |
| `POST outlets/` · `PATCH outlets/{id}/` · `GET outlets/?include_inactive=true` | `settings.manage` | 2 |
| `GET outlets/{id}/settings/` · `PATCH` the same | read: member of that outlet · write: `settings.manage` | 2 |
| `GET areas/?outlet=` · `tables/?outlet=` · `stations/?outlet=` (and `GET …/{id}/`) | member; only their outlets | 2 |
| `POST areas/` · `tables/` · `stations/` · `PATCH …/{id}/` | `settings.manage` | 2 |
| `GET settings/profile/` · `GET settings/tax-configurations/` · `GET settings/tax-categories/` (+ `{id}/`) | active member | 2 |
| `PATCH settings/profile/` · `POST settings/tax-verification` · `POST/PATCH settings/tax-configurations/` (+ `{id}/`) · `POST/PATCH settings/tax-categories/` (+ `{id}/`) · `POST settings/tax-categories/{id}/rates/` · `PATCH settings/tax-rates/{id}/` | `settings.manage` | 2 |
| `GET settings/invoice-series/` (`?outlet=`) · `PATCH settings/invoice-series/{id}/` (prefix) · `GET settings/go-live/` | `settings.manage` | 2 |
| `GET menu/categories/` · `items/` (`?search=&category=&status=active\|inactive\|all`) · `modifier-groups/` (and `{id}/`) · `GET menu/pos-menu/?outlet=` | `menu.view` (POS menu: an outlet you work at) | 2 |
| `POST/PATCH menu/categories/` · `items/` · `modifier-groups/` (and `{id}/`) · `PATCH menu/items/{id}/outlets/{outlet_id}/` (price override, station) · `POST menu/import` | `menu.edit` | 2 |
| `PATCH menu/items/{id}/availability` (`{outlet, is_available}`, the 86 switch) | `menu.availability`, at an outlet you work at | 2 |
| `GET orders/` (`?outlet=&status=open\|all\|<list>&type=&table=&business_date=&on_hold=&search=<order no>`) · `GET orders/{id}/` · `GET floor/?outlet=` | `orders.view`; only their outlets | 3 |
| `POST orders/` · `PATCH orders/{id}/` · `POST orders/{id}/items/` · `POST orders/{id}/hold` · `/resume` · `/move-table` | `orders.create` | 3 |
| `POST orders/{id}/place` · `POST orders/{id}/send-kot` | `orders.send_kot` | 3 |
| `POST orders/{id}/transition` (`{"to": "ACCEPTED"\|"PREPARING"\|"SERVED"\|"READY"}`) | accept/start: `kitchen.update_status`; serve/ready: `orders.mark_served` | 3 |
| `POST orders/{id}/cancel` · `POST orders/{id}/items/{item_id}/cancel` | `orders.cancel_before_kot` or `orders.cancel_after_kot`; the rules of ADR 0015 §6 decide when a PIN is needed | 3 |
| `POST orders/{id}/void` | `orders.cancel_after_kot`, or `orders.cancel_after_kot.request` + a manager's PIN | 3 |
| `GET kitchen/tickets/` (`?outlet=&station=&order=&status=active\|all\|<list>`, oldest first) | `kitchen.view` | 3 |
| `POST kitchen/tickets/{id}/status` (`{"status": "PREPARING"\|"READY"\|"DONE"}`) | `kitchen.update_status` | 3 |
| `POST kitchen/tickets/{id}/print` (counts the print; later prints say REPRINT and are audited) | `orders.send_kot` or `kitchen.view` | 3 |
| `POST orders/{id}/bill-preview` · `POST orders/{id}/invoice` (idempotent) | `billing.settle`; a discount above the limit also needs a PIN from a holder of `billing.discount.above_limit` | 4 |
| `GET invoices/` (`?outlet=&business_date=&status=&order=&search=<part of the number>`) · `GET invoices/{id}/` · `POST invoices/{id}/print` | `billing.settle`; only their outlets | 4 |
| `POST invoices/{id}/payments` (idempotent) | `billing.settle` and your open drawer at the outlet | 4 |
| `POST payments/{id}/reverse` · `POST invoices/{id}/void` · `POST invoices/{id}/credit-notes` (all idempotent) | `billing.void`, or `billing.void.request` + a manager's PIN | 4 |
| `POST invoices/{id}/credit-note-preview` · `GET credit-notes/` (`?outlet=&business_date=&invoice=&search=`) · `GET credit-notes/{id}/` · `POST credit-notes/{id}/print` | `billing.settle` | 4 |
| `GET cash-sessions/` (`?outlet=&status=&business_date=`) · `GET cash-sessions/{id}/` · `POST cash-sessions/{id}/movements` · `POST cash-sessions/{id}/close` (both idempotent) | `cash_session.own` (your own drawer) or `cash_session.manage` (every drawer at your outlets) | 4 |
| `GET cash-sessions/current?outlet=` · `POST cash-sessions/` (idempotent, opens yours) | `cash_session.own` | 4 |
| `GET inventory/units/` · `ingredients/` · `recipes/` · `modifier-recipes/` (and `{id}/`) · `recipe-coverage` · `stock/` · `stock/summary` · `movements/` · `receipts/` · `wastage/` · `adjustments/` · `counts/` · `POST inventory/preview` | `inventory.view`; only their outlets | 5 |
| `POST inventory/units/` · `POST/PATCH inventory/ingredients/` · `PUT ingredients/{id}/levels` · `POST/PATCH inventory/recipes/` · `PUT modifier-recipes/{option_id}/` | `inventory.manage` | 5 |
| `POST inventory/opening-stock` · `POST inventory/receipts/` (both idempotent) | `inventory.receive` | 5 |
| `POST inventory/wastage/` (idempotent) | `inventory.wastage.record` or `.approve`; above the limit a PIN | 5 |
| `POST inventory/adjustments/` · `counts/` · `counts/{id}/entries` · `/post` · `/cancel` | `inventory.adjust` or `.approve`; above the limit a PIN | 5 |
| `GET health/live` · `GET health/ready` | none, any host | 0 |

The superadmin endpoints are routed only on the public hosts, so they aren't in `openapi.yaml`, which is generated from the tenant routes.

## Versioning

The version is in the path (`/api/v1/`). Fields may be **added** within v1. Removing or renaming a field, or changing its meaning, needs a new version or a migration plan agreed with the frontend.
