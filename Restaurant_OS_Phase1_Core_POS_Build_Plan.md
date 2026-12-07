# Restaurant OS — Phase 1 Build Plan: Core POS

**Billing · KOT · Inventory · Reports**

| Field | Value |
| --- | --- |
| Product | Restaurant OS (multi-tenant restaurant management SaaS) |
| This document | Build plan for Phase 1, the core POS |
| Based on | PRD v1.0 (`PRD — Multi-Tenant Restaurant Management SaaS`) and the competitor analysis |
| Pilot tenant | Desi Rasoi, Vijaynagar, Jabalpur |
| Defaults | INR (₹), Asia/Kolkata, money `Decimal(12,2)`, quantity `Decimal(14,3)` |
| Status | Draft, ready to start building |

---

## 0. How to use this document

- This plan says **what to build first, in what order, and how each piece must behave**, including edge cases.
- The PRD remains the full product spec. Where this plan says "see PRD §x", the PRD has the longer version. Where this plan **differs** from the PRD, it says so in a "⚠ Change from PRD" note. Each change should become an ADR in `docs/ADR/`.
- Requirement IDs from the PRD (POS-07, INV-13, etc.) are reused so tickets, tests and commits can point to them.
- Every module section has the same parts: **Goal → Data → Rules → API → Screens → Edge cases → Tests → Done when**.
- A developer should be able to pick any task in §4 (sprint plan), read its module section, and start.

**Words used in this document**

| Word | Meaning |
| --- | --- |
| MUST | Required. Phase 1 can't ship without it. |
| SHOULD | Expected. Skipping it needs a written reason. |
| LATER | Not in Phase 1. The design must not block it. |
| Tenant | One restaurant business (own PostgreSQL schema). |
| Outlet | One physical branch inside a tenant. |
| Business date | The trading day an order belongs to (see §6.4). It isn't always the calendar date. |
| KOT | Kitchen Order Ticket. |
| 86 / unavailable | An item that has run out for now. |

---

## 1. Goal and scope

### 1.1 Goal

A small restaurant can run a full day of service on Restaurant OS:

> open the day → take orders (dine-in / takeaway / delivery) → KOT goes to kitchen → kitchen marks ready → bill with correct GST → take cash/UPI/card (split allowed) → stock goes down through recipes → close the cash drawer → owner sees day-end sales, item sales, tax and payment reports.

It must be **fast at peak hours**, **correct with money and tax**, **safe when the network is flaky**, and **isolated between tenants**.

### 1.2 In scope for Phase 1

| Area | Included |
| --- | --- |
| Platform | Docker Compose stack, django-tenants, subdomain per tenant, tenant provisioning by command + minimal API, health checks, CI |
| Identity | Login/logout/password reset, global user + tenant membership, 7 tenant roles, outlet access, manager PIN approval, audit log |
| Setup | Restaurant profile, outlets, tables/areas, kitchen stations, tax configuration, invoice series, business-day cutoff, discount limits |
| Menu | Categories, items, variants, modifier groups, outlet availability + price override, 86 toggle, CSV import |
| Orders and KOT | Cart, dine-in / takeaway / delivery (manual), table status, hold/park, send to kitchen, KOT per station, add-on KOTs, cancel KOTs, kitchen display with polling |
| Billing | Tax engine, invoice issue, gap-free numbering, split payments, cash change, voids, full and partial refunds (credit notes), complimentary bills, browser print (58 mm / 80 mm / A4) |
| Inventory | Units and conversions, ingredients, opening stock, recipes (item / variant / modifier), automatic consumption and reversal, wastage, manual adjustment, direct goods receipt (no PO), stock count, low-stock alerts, weighted average cost |
| Day operations | Cashier session (open cash → close with counted cash and variance), day-end summary |
| Reports | Dashboard (today), daily sales, item-wise, category-wise, order type, discounts/voids/refunds, tax summary, payment summary, stock on hand, stock movements, wastage. CSV export. |

### 1.3 Pulled forward or designed in now (from competitor analysis)

These aren't all built in Phase 1, but the **data model and APIs must support them from day one**, because adding them later is expensive.

| Item | Phase 1 action | Why |
| --- | --- | --- |
| Recipe-based inventory | **Build** (PRD had it in Milestone 5) | Petpooja's biggest weakness, and our main selling point |
| Thermal printer formats | **Build** browser print CSS for 58 mm and 80 mm bills and KOTs | Owners already have thermal printers |
| Offline billing | **Design only**: client-generated order IDs, idempotency on every write, `device_id` on orders and payments | Needed before launch; retrofitting IDs is painful |
| Zomato / Swiggy | **Design only**: `order_source` and `source_ref` fields on Order | Will plug in through UrbanPiper or similar later |
| WhatsApp bill / khata (credit) | **LATER**, but invoices support `PARTIALLY_PAID` + outstanding from day one | Common asks from Indian owners |

### 1.4 Not in Phase 1

PO approval flow, vendor invoices and supplier payments, stock transfers between outlets, lots and expiry (FEFO), full CRM (segments, consent, feedback), staff shifts and roster, expenses module, QR digital menu, Superadmin web UI, async XLSX/PDF exports, AI features, WhatsApp, payment gateway, hardware SDKs, offline mode, aggregator integration.

> ⚠ Change from PRD: the PRD puts lots/expiry, POs, transfers and CRM in the MVP. This plan moves them to Phase 2 so the core can reach a real restaurant sooner. Tables that Phase 1 code depends on (e.g. `StockMovement.lot_id`) still exist, as nullable.

---

## 2. Architecture summary

Full detail is in PRD §6–§7. The short version:

```
Browser (Next.js, <slug>.domain.com)
   │  same-origin /api/* calls, HttpOnly session cookie
   ▼
Reverse proxy (Caddy/Nginx, wildcard TLS)
   ├── /api/*  → Django + DRF (django-tenants resolves schema from Host)
   └── /*      → Next.js
Django → PostgreSQL (public schema + one schema per tenant)
       → Redis (cache, throttling, Celery broker, short locks)
       → Celery workers + Beat (alerts, digests, heavy reports)
       → MinIO / S3 (images, exports)
```

**Backend layering rule** (PRD §6.3): views stay thin. All multi-step business logic lives in `services.py` inside `transaction.atomic()`. Reads go in `selectors.py`. Business rules never go in views or serializers.

### 2.1 Repository layout (Phase 1 apps only)

```
restaurant-saas/
  apps/backend/
    config/                  settings/{base,dev,test,prod}.py, urls_public.py, urls_tenant.py, celery.py
    apps/shared/
      tenancy/               Client, Domain, ProvisioningEvent
      identity/              User, TenantMembership, auth views
      platform_audit/        SaaSAuditEvent
    apps/tenant/
      restaurant/            RestaurantProfile, TaxConfiguration/Category/Rate, InvoiceSeries, settings
      outlets/               Outlet, Area, RestaurantTable, KitchenStation
      menu/                  categories, items, variants, modifiers, outlet availability
      orders/                Order, OrderItem, OrderStatusEvent, order number sequence
      kitchen/               KitchenTicket, KitchenTicketLine
      billing/               Invoice, InvoiceLine, Payment, PaymentAllocation, CreditNote, CashierSession
      inventory/             UoM, Ingredient, StockBalance, StockMovement, Recipe, Wastage, GoodsReceipt (direct), StockCount
      reports/               selectors + CSV export
      audit/                 TenantAuditEvent
    common/                  money.py, tax_engine.py, idempotency.py, errors.py, pagination.py,
                             permissions.py, business_date.py, numbering.py, logging.py
    tests/                   isolation/, api/, services/, concurrency/, tax_vectors/
  apps/frontend/
    app/  components/  features/{pos,kitchen,orders,billing,menu,inventory,reports,settings}/
    lib/api/ (generated types + client)  lib/money.ts  lib/idempotency.ts  styles/print.css
  infra/  docs/  scripts/  docker-compose.yml  .env.example
```

Create apps only when a sprint needs them. Don't add empty placeholder apps.

---

## 3. Roles and permissions for Phase 1

Phase 1 uses the PRD roles. Permissions are **stored as data** (codes like `orders.void`) and checked on the backend on every request. Hiding a button isn't security.

| Capability | Owner | Admin | Manager | Cashier | Kitchen | Waiter | Inventory |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Create order, add items | ✔ | ✔ | ✔ | ✔ | — | ✔ | — |
| Send to kitchen | ✔ | ✔ | ✔ | ✔ | — | ✔ | — |
| Change KOT status | ✔ | ✔ | ✔ | — | ✔ | view | — |
| Mark served | ✔ | ✔ | ✔ | ✔ | — | ✔ | — |
| Discount up to own limit | ✔ | ✔ | ✔ | ✔ (≤ cashier limit) | — | — | — |
| Discount above limit | ✔ | ✔ | approve | — | — | — | — |
| Issue bill, take payment | ✔ | ✔ | ✔ | ✔ | — | — | — |
| Cancel item **before** KOT | ✔ | ✔ | ✔ | ✔ | — | ✔ | — |
| Cancel item / void **after** KOT | ✔ | ✔ | approve | request | — | request | — |
| Void invoice, refund | ✔ | ✔ | approve | request | — | — | — |
| Complimentary (₹0) bill | ✔ | ✔ | approve | request | — | — | — |
| 86 an item | ✔ | ✔ | ✔ | — | ✔ | — | — |
| Edit menu and prices | ✔ | ✔ | view | view | view | view | view |
| Ingredients, recipes | ✔ | ✔ | view | — | view | — | ✔ |
| Goods receipt, opening stock | ✔ | ✔ | ✔ | — | — | — | ✔ |
| Wastage | ✔ | ✔ | approve > threshold | — | ✔ | — | ✔ |
| Stock adjustment / count | ✔ | ✔ | approve > threshold | — | — | — | ✔ |
| Open/close cashier session | ✔ | ✔ | ✔ | ✔ (own) | — | — | — |
| Reports | ✔ all | ✔ all | own outlets | own session | — | — | inventory only |
| Settings (tax, series, outlets, users) | ✔ | ✔ (not Owner) | — | — | — | — | — |

**Approval flow** (PRD §8.4): an action that needs approval is done either by a user who has the permission, or by the requester with a **manager PIN** typed on the same device. Both the requester and the approver are saved and audited.

**Manager PIN rules**

- 4–6 digits, stored hashed (like a password), set per user per tenant.
- 5 wrong PINs in 10 minutes locks PIN approval for that approver for 15 minutes and writes an audit event.
- The PIN approves only the single action it was entered for. It doesn't log the manager in.
- The approver must have the permission **for that outlet**.

---

## 4. Sprint plan

Sprints run in order. Each one ends with a **gate**: tests run for real, with results written in `docs/BUILD_STATUS.md`. Sizes are relative (S ≈ 1–2 dev-days, M ≈ 3–5, L ≈ 6–10).

### Sprint 0 — Foundation (PRD Milestones 0–1)

| # | Task | Size |
| --- | --- | --- |
| 0.1 | Monorepo skeleton, `.env.example`, README with commands | S |
| 0.2 | Docker Compose: proxy, backend, frontend, db, redis, worker, beat, minio, mailpit; health checks | M |
| 0.3 | Django + DRF + django-tenants settings (PRD §7.1), `create_public_tenant` command | M |
| 0.4 | Next.js (App Router, strict TS, Tailwind), design tokens from the Desi Rasoi demo, app shell | M |
| 0.5 | `common/`: money helpers, error format (PRD §15.5), pagination, request ID logging | M |
| 0.6 | drf-spectacular + openapi-typescript generation in CI | S |
| 0.7 | CI: lint → type check → tests (Postgres + Redis services) | S |
| 0.8 | ADRs: stack versions, identity model, session store, business date, tax inclusive rounding (§10.3) | S |

**Gate:** `docker compose up` from a clean checkout passes every health check; lint, typecheck and test commands run in CI.

### Sprint 1 — Tenancy, auth, roles (PRD Milestone 2)

| # | Task | Size |
| --- | --- | --- |
| 1.1 | Client, Domain, provisioning service + `provision_tenant` command + Celery task | M |
| 1.2 | Global User, TenantMembership, outlet access, permission codes as data, role seeding | M |
| 1.3 | Login, logout, me, CSRF, password reset (Mailpit), session tenant binding (AUTH-01…10) | M |
| 1.4 | DRF permission classes: `IsTenantMember`, `HasPermission`, outlet filter, object check | M |
| 1.5 | Manager PIN set/verify + approval helper | S |
| 1.6 | TenantAuditEvent + audit helper | S |
| 1.7 | Tests ISO-1, ISO-5, ISO-6 + role matrix tests | M |
| 1.8 | Frontend: login, tenant context, permission-aware nav, 401/403 handling | M |

**Gate:** two tenants (`desirasoi`, `testcafe`) run side by side; the isolation tests pass.

### Sprint 2 — Restaurant setup and menu (PRD Milestone 3, partial)

| # | Task | Size |
| --- | --- | --- |
| 2.1 | RestaurantProfile, Outlet, Area, Table, KitchenStation | M |
| 2.2 | Tax configuration, categories, rates (effective-dated) + "verify with accountant" templates | M |
| 2.3 | InvoiceSeries + numbering service (§10.2) | S |
| 2.4 | Outlet settings: business-day cutoff, discount limits, approval thresholds, rounding, service charge | S |
| 2.5 | Menu categories, items, variants, modifier groups, outlet availability/price override, 86 toggle | L |
| 2.6 | Menu CSV import with a validation report | M |
| 2.7 | `seed_desi_rasoi` command | S |
| 2.8 | Frontend: Settings screens, Menu screens | L |

**Gate:** Desi Rasoi is fully set up from the seed; menu edits are audited; permission tests pass.

### Sprint 3 — Orders and KOT (PRD Milestone 4, part 1)

| # | Task | Size |
| --- | --- | --- |
| 3.1 | Order, OrderItem, OrderStatusEvent, order-number sequence per outlet per business date | M |
| 3.2 | Order service: create draft, add/update/remove items, place, cancel, hold/resume, transitions (§9.4) | L |
| 3.3 | Idempotency middleware/decorator (§6.2) | M |
| 3.4 | KitchenTicket per station, add-on KOTs, cancel KOTs, derived order status | M |
| 3.5 | Table status service (free / occupied / bill printed) | S |
| 3.6 | Frontend: POS screen (menu grid, cart, modifiers, table picker), Orders queue, Kitchen display (polling) | L |
| 3.7 | KOT print view (58/80 mm) | S |
| 3.8 | Tests: transitions, concurrency (two "Ready" clicks), idempotent place | M |

**Gate:** order → KOT → preparing → ready → served works end to end on two devices at once.

### Sprint 4 — Billing and payments (PRD Milestone 4, part 2)

| # | Task | Size |
| --- | --- | --- |
| 4.1 | Tax engine (`common/tax_engine.py`) + the full test-vector suite (§10.4) | L |
| 4.2 | Invoice issue (snapshot), numbering under lock, bill print view (58/80 mm/A4) | M |
| 4.3 | Payments: split, cash change, references, partial, allocation | M |
| 4.4 | Complimentary bill, void invoice, credit notes (full/partial) with approval | M |
| 4.5 | CashierSession open/close, expected vs counted | M |
| 4.6 | Frontend: bill screen, payment modal, invoice history, reprint (DUPLICATE), void/refund flows, cash close | L |
| 4.7 | Tests: 50 parallel issues → 50 sequential numbers; double settle → one payment set; tax vectors | M |

**Gate:** e2e test (Playwright) of order → KOT → bill → split pay → print passes; numbering, idempotency and tax tests pass.

### Sprint 5 — Inventory core (PRD Milestone 5, partial)

| # | Task | Size |
| --- | --- | --- |
| 5.1 | UoM + ingredient conversions, Ingredient, OutletIngredientSetting | M |
| 5.2 | StockBalance + StockMovement ledger + posting service with locks (§12.4) | L |
| 5.3 | Opening stock, direct goods receipt (no PO), weighted average cost | M |
| 5.4 | Recipes (item / variant / modifier), recipe coverage % | M |
| 5.5 | Auto consumption on place (or ready), reversal on cancel, void "food made / not made" | M |
| 5.6 | Wastage, manual adjustment, stock count with variance | M |
| 5.7 | Low-stock and negative-stock alerts (dashboard + daily email digest via Celery Beat) | S |
| 5.8 | Frontend: Ingredients, Recipes, Stock, Receive goods, Wastage, Stock count | L |
| 5.9 | Tests: 100 parallel consumptions → exact balance; ledger reconciles; ISO-3, ISO-8 | M |

**Gate:** selling an item reduces stock correctly; cancel/void restore it correctly; the balance always equals the sum of movements.

### Sprint 6 — Reports, dashboard, pilot hardening (PRD Milestone 6, partial)

| # | Task | Size |
| --- | --- | --- |
| 6.1 | Dashboard (today): gross, net, orders, AOV, payments by method, top items, low stock | M |
| 6.2 | Reports listed in §13 + CSV export (sync up to 5,000 rows / 31 days) | L |
| 6.3 | Day-end summary screen + printable Z-report | M |
| 6.4 | Performance pass: query counts, indexes, POS p95 targets (§14) | M |
| 6.5 | Pilot checklist (§15), onboarding of Desi Rasoi, backup + restore drill | M |

**Gate:** report totals equal the sum of the underlying invoices in tests; Desi Rasoi runs one real service day in parallel with its current system.

---

## 5. Module: Tenancy, identity and audit

### Goal
Many restaurants on one platform, with zero data leaks and clear user rights.

### Data
As in PRD §14.2: `Client`, `Domain`, `User`, `TenantMembership(user, tenant, role, status, outlets)`, `ProvisioningEvent`, `SaaSAuditEvent`. Tenant schema adds `TenantAuditEvent` and `ManagerPin(user_id, pin_hash, failed_count, locked_until)`.

### Rules
- Tenant comes **only** from the hostname. A tenant ID sent by the frontend is never trusted.
- The session stores the tenant schema at login. If the request tenant ≠ the session tenant → `401 session_tenant_mismatch`.
- Other tenants' IDs return `404`, never `403`, so their existence isn't revealed.
- Slugs: lowercase `a-z0-9-`, 3–30 chars, not reserved (`admin, www, api, app, static, mail, menu, help, status`).
- Provisioning is idempotent: re-running a failed provision continues from the last good step.
- Audit is append-only. There is no API to edit or delete audit events.

### Edge cases

| # | Case | Expected behaviour |
| --- | --- | --- |
| T1 | User is a member of two tenants | Logs in separately on each subdomain; cookies are host-only, so sessions never cross |
| T2 | Membership deactivated while the user is logged in | Their sessions for that tenant are deleted; the next request gets 401 |
| T3 | Role changed mid-shift | Sessions are deleted; the user logs in again with new rights. An open draft order is kept |
| T4 | Tenant suspended mid-service | API returns `423 tenant_suspended`; the frontend shows a clear notice. In-flight requests that already committed stay committed |
| T5 | Provisioning fails after the schema is created | ProvisioningEvent records the step; retry skips finished steps; tenant stays `PROVISIONING`, not `ACTIVE` |
| T6 | Two provisions with the same slug at once | Unique constraint; the second fails with a clean validation error |
| T7 | Unknown host / IP address host | 404; never falls back to a default tenant |
| T8 | User removed from an outlet while holding its open orders | Orders stay; the user loses access; a manager can reassign |
| T9 | Owner tries to remove the last Owner | Blocked: a tenant must always have at least one active Owner |
| T10 | Password reset link used twice or after 30 min | Rejected; the reset kills all of the user's sessions |
| T11 | Manager PIN brute force | Locked after 5 failures / 10 min, for 15 min, audited |
| T12 | Uppercase / extra spaces in the login email | Lowercased and trimmed; uniqueness on `lower(email)` |

### Tests
ISO-1, ISO-5, ISO-6; a table-driven role-matrix test that calls every protected endpoint for every role and expects 2xx or 403; session tenant mismatch; revocation; PIN lockout.

### Done when
Two seeded tenants run in parallel, every ISO test in this sprint passes, and each must-audit action (login, role change, price change, discount, void, refund, stock adjustment, settings change) writes an audit event.

---

## 6. Cross-cutting rules (apply to every module)

### 6.1 Money and numbers
- Python `Decimal` only, with `ROUND_HALF_UP`. Never `float`, anywhere: backend, serializers or frontend maths.
- DB: money `numeric(12,2)`, quantity `numeric(14,3)`, rates `numeric(7,4)`.
- API: money is sent as **strings** (`"280.00"`). The frontend shows totals that come from the server. It may show a live cart preview, but the server's number is final.
- Display: Indian grouping `₹1,23,456.00`.

### 6.2 Idempotency (PRD §12.7, §15.4)
- **Required** `Idempotency-Key: <uuid>` on: order place, item add after placement, invoice issue, payment record, void, cancel, credit note, goods receipt post, wastage, adjustment, stock count post. A missing key → `400 idempotency_key_required`.
- Stored as `(key, user_id, endpoint)` → request hash + response, kept for 24 h.
- Same key and same body → return the stored response (same status code).
- Same key and a different body → `422 idempotency_key_reused`.
- Same key while the first request is still running → `409 concurrent_update` (use a short Redis lock or a DB row with status `IN_PROGRESS`).
- Frontend: generate the key **when the user starts the action** (e.g. opens the payment modal), not per HTTP attempt. Retries reuse the same key.

### 6.3 Concurrency
- Every state change locks the main row with `select_for_update()` and checks the expected current state.
- Lock order for stock: ingredient id ascending (avoids deadlocks).
- Master data edits (menu item, price) carry a `version` field. A stale version → `409 concurrent_update`.

### 6.4 Business date (⚠ new, not in PRD)
Restaurants often trade past midnight. An order placed at 00:40 on Sunday belongs to **Saturday's** business.

- Outlet setting `business_day_cutoff`, default `04:00` local time.
- `business_date = (local_time − cutoff).date()`.
- Saved on Order, Invoice, Payment, CreditNote, CashierSession and StockMovement **at creation** and never recalculated.
- Order numbers reset per outlet per business date. All "daily" reports group by business date, not calendar date.
- Changing the cutoff affects only new records. The settings screen warns about this.

### 6.5 Time
Store UTC (`timestamptz`). Display in the outlet timezone (default Asia/Kolkata). Date format `DD MMM YYYY`, time `hh:mm a`.

### 6.6 Errors
One error shape (PRD §15.5). Main codes in Phase 1: `validation_error`, `idempotency_key_required`, `not_authenticated`, `session_tenant_mismatch`, `permission_denied`, `outlet_forbidden`, `approval_required`, `not_found`, `invalid_transition`, `concurrent_update`, `item_unavailable`, `price_changed`, `insufficient_stock`, `invoice_already_issued`, `payment_exceeds_due`, `session_not_open`, `idempotency_key_reused`, `tenant_suspended`, `throttled`.

### 6.7 Pagination
Every list is paginated (PRD §15.3). Orders/invoices: page number, 25 default / 100 max. Movements/audit/kitchen history: cursor, 50 / 200. A test walks every list route to prove this.

### 6.8 Flaky network (frontend)
- Every POS write button disables itself while the request is in flight (no double taps).
- Timeouts or network errors → automatic retry ×3 with backoff, **same idempotency key**.
- If it still fails: a red "Not saved, retry" banner on that order. The cart is kept in memory and also in `localStorage` (wrapped in try/catch), keyed by the client order UUID.
- On reload, the POS offers to restore unsent carts.
- A small connection status dot shows in the POS header (green / amber / red).

### 6.9 Offline-ready design (built now, used later)
- `Order.public_id` is a **UUID generated by the client** and sent on create. The server accepts it if it's unique and rejects duplicates with the stored response (via idempotency).
- `device_id` (random UUID stored on the device) is saved on Order, Payment and CashierSession.
- `Order.order_source` (`POS`, `WAITER_APP`, `QR`, `ZOMATO`, `SWIGGY`, `OTHER`) and `source_ref` (aggregator order ID, unique per source when set).
- LATER: offline invoice numbers via a per-device reserved number block. Write an ADR now; don't build it.

### 6.10 Audit
Write a `TenantAuditEvent` for: login events, permission changes, menu price changes, 86 toggles, discounts, item cancel after KOT, voids, refunds, complimentary bills, reprints, cash session open/close, stock adjustments, wastage, stock count post, settings and tax changes, exports.

---

## 7. Module: Restaurant setup

### Goal
Everything the POS needs to bill correctly is configured once, per tenant and per outlet.

### Data

| Entity | Key fields | Notes |
| --- | --- | --- |
| RestaurantProfile (singleton) | legal_name, brand_name, logo, gstin, state_code, address, fssai_no, phone | One row enforced |
| Outlet | code, name, address, state_code, gstin (optional override), phone, timezone, business_day_cutoff, is_active | `code` unique, used in invoice prefix |
| Area | outlet, name, sort_order | e.g. "AC Hall", "Garden" |
| RestaurantTable | outlet, area, code, seats, status, is_active | Unique (outlet, code) |
| KitchenStation | outlet, name, is_default | e.g. Tandoor, Chinese, Beverages. Exactly one default per outlet |
| TaxConfiguration | outlet (nullable = tenant default), registration_type (`REGULAR`, `COMPOSITION`, `UNREGISTERED`), prices_include_tax, effective_from/to | No overlapping ranges |
| TaxCategory | name, hsn_sac default | e.g. "Restaurant service 5%" |
| TaxRate | category, cgst, sgst, igst, cess, effective_from/to | Rates are data, never code |
| InvoiceSeries | outlet, kind (`INVOICE`/`CREDIT_NOTE`), fy, prefix, next_number | Locked when issuing |
| OutletSettings | rounding (`NONE`/`0.50`/`1.00`), service_charge (enabled, %, removable, tax category), cashier_discount_limit_pct, manager_discount_limit_pct, cashier_cancel_window_min, wastage_approval_value, adjustment_approval_value, cash_variance_approval, consumption_trigger (`PLACED`/`READY`), negative_stock_policy, kot_age_amber_min, kot_age_red_min, low_stock_digest_time | All with defaults (§16) |

### Rules
- Tax templates are seeded with the label **"Template — verify with your accountant"**. The go-live checklist (§15) blocks the first real bill until the owner ticks "Tax setup verified".
- GST registration type changes what the bill shows: `COMPOSITION` → title "Bill of Supply", no tax lines, legend text from settings. `UNREGISTERED` → no GSTIN, no tax.
- The outlet GSTIN overrides the tenant GSTIN when set (different state registrations).
- Financial year runs April–March. A new series row is created automatically at first issue in the new FY (numbers restart at 1).

### Edge cases

| # | Case | Expected |
| --- | --- | --- |
| S1 | Tax rate changed mid-day | New rate applies to invoices **issued** after `effective_from`. Already issued invoices never change. Draft orders are priced at issue time |
| S2 | Overlapping tax rate dates | Rejected with a validation error naming the overlapping range |
| S3 | Invoice prefix changed mid-FY | Allowed only before the first invoice of the FY; otherwise rejected (prevents mixed series) |
| S4 | FY rollover at 00:00 on 1 April while an order is open | FY comes from the **issue** time, not order time. An order opened 31 Mar and billed 1 Apr gets a new-FY number |
| S5 | Outlet deactivated with open orders | Blocked until open orders are closed or cancelled |
| S6 | Table deleted while occupied | Soft delete only; blocked while occupied |
| S7 | Station deleted while items route to it | Items fall back to the default station; the default station can't be deleted |
| S8 | GSTIN format wrong | Validated: 15 chars, pattern `\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]`; first 2 digits must match the state code |
| S9 | Composition dealer turns on service charge | Allowed; no tax shown on it |
| S10 | Business-day cutoff changed | Applies to new records only; warning shown |

### Done when
A fresh tenant can be configured from the UI alone and pass the go-live checklist, and Desi Rasoi seeds fully from `seed_desi_rasoi`.

---

## 8. Module: Menu

### Goal
Cashiers find and add any item in two or three taps. Prices and taxes are always right.

### Data
PRD §14.3: `MenuCategory`, `MenuItem` (name, short_code, category, food_type veg/non-veg/egg, base_price, tax_category, hsn_sac, station, image, is_active, sort_order, `allow_fractional_qty`), `MenuItemVariant`, `ModifierGroup(min_select, max_select)`, `ModifierOption(price_delta, is_active)`, `MenuItemModifierGroup`, `OutletMenuItem(is_available, price_override)`.

### Rules
- **Effective price** = outlet price override ?? variant price ?? base price, then + Σ modifier deltas.
- An item with variants **must** have a variant picked (one may be `is_default`).
- Modifier group: `0 ≤ min ≤ max`; `max ≥ 1`. The POS enforces it, and the server validates again on add.
- `short_code` is unique per tenant, case-insensitive (e.g. `PBM` = Paneer Butter Masala) and searchable in the POS.
- 86 toggle (`is_available=false`) is per outlet and takes effect at the next POS poll (≤ 10 s).
- Price changes are audited and never touch issued invoices or items already in an order.
- Items aren't hard deleted, only archived (`is_active=false`). Past orders still show their snapshot names.

### API
`/api/v1/menu/categories/`, `items/`, `items/{id}/variants/`, `modifier-groups/`, `items/{id}/availability` (PATCH), `import` (POST CSV), `pos-menu/?outlet=` (one cached payload for the POS: categories + items + variants + modifiers + availability + effective prices; ETag; cache invalidated on any menu change).

### Screens
Menu list (search, category filter, active/inactive), item form (variants, modifiers, tax, station, recipe link), modifier groups, outlet availability grid, CSV import with a row-by-row error report.

### Edge cases

| # | Case | Expected |
| --- | --- | --- |
| M1 | Item 86'd while it's in someone's cart | On add/place: server returns `409 item_unavailable` with the item list; the POS highlights those lines so the cashier can remove or replace them |
| M2 | Item 86'd after the KOT was sent | No effect on that order; the kitchen can still cancel with a reason |
| M3 | Price changed while an item is in a draft order | Line keeps the price from when it was added (snapshot). POS shows "price changed" info if the menu payload differs; the cashier can re-add to take the new price |
| M4 | Modifier option deactivated while selected in a cart | `409 price_changed`/`validation_error` on place; the line must be edited |
| M5 | Variant deleted that past orders use | Soft delete only; snapshots keep the old name and price |
| M6 | Item with zero price (e.g. "Water") | Allowed; `price ≥ 0`. Negative prices are rejected |
| M7 | Two items with the same name in different categories | Allowed; short codes must differ |
| M8 | CSV has duplicate short codes, a missing tax category or a bad price | Whole import is rejected (all-or-nothing) with a per-row error report; nothing is half-imported |
| M9 | CSV with Hindi names (UTF-8) | Supported; BOM handled |
| M10 | Category deactivated with active items | Its items are hidden from the POS; a warning lists them |
| M11 | Item has no tax category | Can't save; tax category is required (use an "Exempt" category if needed) |
| M12 | Fractional quantity (e.g. 0.5 kg biryani) | Only if `allow_fractional_qty`; otherwise quantity must be a whole number ≥ 1 |
| M13 | Very large menu (500+ items) | POS payload stays under ~300 KB gzipped; images are lazy-loaded thumbnails; search is client-side |

### Done when
Desi Rasoi's full menu is in the system, the POS loads it in under 1.5 s on a mid-range Android tablet over 4G, and every edge case above has a test.

---

## 9. Module: Orders, POS and KOT

### Goal
Take any order quickly, route it to the right kitchen station, and keep the kitchen and the counter in sync.

### 9.1 Data

| Entity | Key fields |
| --- | --- |
| Order | public_id (client UUID), outlet, business_date, order_no, order_type (`DINE_IN`/`TAKEAWAY`/`DELIVERY`), order_source, source_ref, table (nullable), guests, customer_name/phone (optional), status, is_on_hold, waiter_user_id, created_by, device_id, notes, placed_at, accepted_at, preparing_at, ready_at, served_at, closed_at, cancelled_at, voided_at, version |
| OrderItem | order, menu_item, variant, name_snapshot, variant_snapshot, unit_price (base + modifiers), quantity, modifiers_snapshot (JSON: id, name, delta), line_discount, notes, station, status (`ACTIVE`/`CANCELLED`), kot (nullable until sent), cancel_reason, cancelled_by, approved_by |
| OrderStatusEvent | order, from, to, actor, approver, reason, created_at |
| OrderNumberSequence | outlet, business_date, next_number (locked) |
| KitchenTicket | order, outlet, station, kot_no (1, 2, 3… per order), kind (`NEW`/`CANCEL`), status (`NEW`/`PREPARING`/`READY`/`DONE`), created_at, preparing_at, ready_at, printed_count |
| KitchenTicketLine | ticket, order_item, quantity, name/modifiers/notes snapshot |

Constraints: unique (outlet, business_date, order_no); unique (order, kot_no); quantity > 0; at most one **open** dine-in order per table (partial unique index on `table_id WHERE status NOT IN (CLOSED, CANCELLED, VOIDED)`).

### 9.2 Order types
- **Dine-in:** table required. Goes through Served.
- **Takeaway:** no table. Ready → Closed on handover + payment. Optional customer name for calling out.
- **Delivery (manual):** customer name, phone and address required. No aggregator link yet. Ready → Closed.

### 9.3 Flow

```
DRAFT ──place──► PLACED ──accept──► ACCEPTED ──start──► PREPARING ──ready──► READY ──serve──► SERVED ──pay in full──► CLOSED
  │                │  │                                     ▲                 │
  │cancel          │  └─cancel (rules)──► CANCELLED          │add items        └─(takeaway/delivery: pay in full)──► CLOSED
  ▼                │                                         │(new KOT)
CANCELLED          └──── PREPARING/READY/SERVED ──void (approval)──► VOIDED
```

### 9.4 Transition rules (PRD §11.1, with clarifications)

| From | To | Who | Side effects |
| --- | --- | --- | --- |
| DRAFT | PLACED | Cashier, Waiter, Manager | Needs ≥ 1 active item; order_no assigned (locked sequence); KOT per station; stock consumption if trigger = PLACED |
| DRAFT | CANCELLED | Creator, Manager | Nothing else (no KOT, no stock) |
| PLACED / ACCEPTED | CANCELLED | Manager; Cashier within `cashier_cancel_window_min` (default 5) with reason | Cancel KOT for every sent ticket; stock reversal |
| PLACED | ACCEPTED | Kitchen, Manager | Optional step. Kitchen may skip straight to PREPARING (auto-records accepted_at) |
| ACCEPTED / PLACED | PREPARING | Kitchen | preparing_at |
| PREPARING | READY | **System**, when all non-cancelled tickets are READY | ready_at; consumption if trigger = READY; "Ready" badge on POS/waiter |
| READY | SERVED | Waiter, Cashier, Manager | Dine-in only |
| READY / SERVED / PREPARING… | PREPARING | **System** (⚠ clarification) | When new items are added after Ready/Served, a new KOT is made and the order goes back to PREPARING. `served_at` is kept from the first serve |
| SERVED (dine-in) / READY (takeaway, delivery) | CLOSED | System | When the invoice becomes PAID. The table becomes free |
| PREPARING / READY / SERVED | VOIDED | Manager approval | Reason + "food made / not made"; cancel KOT if the kitchen is still working; invoice voided or credit note; stock → wastage or reversal |
| CLOSED / CANCELLED / VOIDED | — | — | Terminal. Corrections only through a credit note |

Any other move → `409 invalid_transition`, nothing changes.

> ⚠ Change from PRD: (1) Order READY is **derived** from tickets, not set by hand. (2) Adding items after READY/SERVED sends the order back to PREPARING. (3) An order can be billed in any status from PLACED onward (customers often ask for the bill before everything is served). It **closes** only when it's fully paid **and** (dine-in) served or (takeaway/delivery) ready.

### 9.5 KOT rules
- "Send to kitchen" takes all **unsent** active items, groups them by station, and makes one ticket per station.
- KOT numbers are per order: 1, 2, 3… The ticket also shows the order no., table, waiter, time and age.
- A sent ticket is **never edited**. Changes create new tickets:
  - extra items → new `NEW` ticket;
  - item cancelled after sending → `CANCEL` ticket (red, "CANCEL" printed in large text) to the same station.
- Quantity reduced after sending (e.g. 3 naan → 2) = cancel 1 qty (a `CANCEL` ticket for qty 1). Don't edit the original line; split it: the original line keeps qty 2 and a new cancelled line holds qty 1.
- Ticket age colour: green < 10 min, amber 10–20, red > 20 (outlet settings).
- Kitchen display polls every 5 s (PRD ORD-08). It shows one station or all, sorted oldest first. Tap to move NEW → PREPARING → READY. Kitchen can "bump" (hide) READY tickets.
- Reprinting a KOT prints "REPRINT" on it and is audited.

### 9.6 Hold / park
- Any open order can be put on hold (e.g. the customer steps away). Held orders show in an "On hold" tab for every cashier at that outlet.
- Holding never cancels anything and never frees the table.

### 9.7 Table operations (Phase 1 subset)
- Table states: `FREE`, `OCCUPIED` (open order), `BILL_PRINTED` (invoice issued, not fully paid). Derived from the order and invoice; never typed in.
- **Move table** (change table on an open order): allowed if the target is free; audited; KOTs reprint the new table only if asked.
- Merge / split tables and split bills: LATER (the data model allows one order per table for now; see edge cases).

### 9.8 API
`POST /orders/` (draft, with client `public_id`), `GET /orders/?outlet&status&type&table&business_date`, `GET/PATCH /orders/{id}` (notes, guests, customer; uses `version`), `POST /orders/{id}/items/` (add/update/remove lines in one call), `POST /orders/{id}/place`, `POST /orders/{id}/send-kot` (send new items on a placed order), `POST /orders/{id}/transition`, `POST /orders/{id}/cancel`, `POST /orders/{id}/void`, `POST /orders/{id}/hold`, `POST /orders/{id}/resume`, `POST /orders/{id}/move-table`, `GET /kitchen/tickets/?outlet&station&status`, `POST /kitchen/tickets/{id}/status`, `GET /kitchen/tickets/{id}/print`.

### 9.9 Screens
- **POS:** left = categories + item grid with search (name / short code); right = cart. Top bar: order type, table, guests, customer, held orders, connection dot. Buttons: Send KOT, Bill, Hold, Cancel. Big tap targets (≥ 44 px). Keyboard shortcuts on desktop (`/` search, `Enter` add, `F8` bill).
- **Table view:** floor map by area with colour by state, a timer since the order was placed, and the order total.
- **Orders queue:** tabs Open / On hold / Ready / Closed today; filters; search by order no.
- **Kitchen display:** ticket cards by station; full screen; works on a wall tablet; optional sound on a new ticket.
- **Waiter view (mobile web):** tables → order → add items → send KOT → mark served.

### 9.10 Edge cases

| # | Case | Expected |
| --- | --- | --- |
| O1 | Two waiters open the same free table at the same moment | The partial unique index allows one open order; the second gets `409` with the existing order's ID, and the UI opens that order instead |
| O2 | Two people edit the same draft order | `version` check; the second save gets `409 concurrent_update`; the UI reloads the order and shows what changed |
| O3 | "Place" tapped twice or the network retries | Idempotency key returns the same response; one order_no, one set of KOTs |
| O4 | Place with an empty cart | `400 validation_error` |
| O5 | Place with an item that just went unavailable | `409 item_unavailable` listing the items; nothing is placed |
| O6 | Two kitchen staff press "Ready" on one ticket at once | Row lock; one succeeds, the other gets 409 and the screen refreshes |
| O7 | Item cancelled before KOT was sent | The line is simply removed (or marked cancelled); no KOT, no approval |
| O8 | Item cancelled after KOT, food not started | Reason required; approval per role; `CANCEL` ticket; stock reversed |
| O9 | Item cancelled after the food was cooked | Reason + approval; stock posted as **wastage** ("food made") instead of reversal |
| O10 | All items of an order cancelled | Order becomes CANCELLED (before preparing) or VOIDED (after), with the same approval rules |
| O11 | Items added after the bill was issued | Not allowed on that invoice: `409 invoice_already_issued`. The cashier must either void and re-issue the invoice (approval if any payment exists) or open a new order for the same table (allowed as an exception; the table then shows 2 orders) |
| O12 | Order open past the business-day cutoff | Keeps its original business_date; it shows in "open from previous day" on the next day's POS and must be closed or voided before day-end close |
| O13 | Table moved to a table that's already occupied | `409`; merge is LATER |
| O14 | Customer leaves without paying (walk-out) | Manager voids with reason `WALK_OUT` ("food made") → stock to wastage; appears in the void report |
| O15 | Order number sequence at midnight vs cutoff | Order numbers follow business_date, so #1 starts after the cutoff, not at midnight |
| O16 | Kitchen display loses connection | Banner "Offline — last updated hh:mm"; polling retries; no actions are queued on the kitchen side |
| O17 | Kitchen display not used at all (paper KOT only) | Supported: KOT auto-prints on send (setting); order goes READY when the cashier marks the tickets ready, or straight from PLACED to SERVED/CLOSED with `kitchen_display_enabled=false` |
| O18 | Quantity changed from 3 to 2 after sending | A cancel KOT for qty 1 (see §9.5); never edit the sent line |
| O19 | Same item added twice with different modifiers | Two separate lines (e.g. one "extra spicy", one normal) |
| O20 | Special note longer than allowed | Max 200 chars per line, 500 per order; trimmed in print with "…" |
| O21 | Delivery order missing a phone or address | `400 validation_error` |
| O22 | Very large order (e.g. 60 lines for a party) | Supported; KOT prints over multiple slips; tested with 100 lines |
| O23 | Waiter tries an action for another outlet | `403 outlet_forbidden` |
| O24 | Held order forgotten | Shown in day-end "open orders"; blocks day close until resolved (see §11) |
| O25 | Duplicate aggregator `source_ref` (later) | Unique per source; a second insert returns the existing order |

### 9.11 Tests
Transition table (every allowed and disallowed pair); concurrency on table open and ticket status; idempotent place; KOT grouping by station; cancel KOT creation; derived READY; re-entry to PREPARING; business_date assignment around the cutoff; order_no uniqueness under 50 parallel places.

### Done when
A Playwright test runs: open table → add 5 items across 2 stations with modifiers → send KOT → add 1 item → cancel 1 item (with PIN) → kitchen marks all ready → serve. The kitchen screen and POS stay in sync within 10 s.

---

## 10. Module: Billing, tax and payments

### 10.1 Data
PRD §14.4: `Invoice`, `InvoiceLine`, `Payment`, `PaymentAllocation`, `CreditNote`, `CreditNoteLine`, `IdempotencyRecord`, plus `CashierSession` (§11).

Invoice adds: `business_date`, `bill_type` (`TAX_INVOICE` / `BILL_OF_SUPPLY`), `is_complimentary`, `comp_reason`, `comp_approved_by`, `printed_count`, `amount_due` (stored, recalculated in the same transaction as each payment/credit note).

### 10.2 Invoice issue
1. Lock the order. It must be PLACED or later, have ≥ 1 active line, and have no existing active invoice (`409 invoice_already_issued`).
2. Run the tax engine on active lines (§10.3) using the tax config **effective now**.
3. Snapshot everything: names, HSN/SAC, prices, discounts, tax components, customer, outlet/GSTIN/address.
4. Lock `InvoiceSeries(outlet, INVOICE, fy)`, take `next_number`, increment it. All in **one** transaction.
5. Status `ISSUED`, `amount_due = total`. Table → `BILL_PRINTED`.

Drafts have no number. Numbers are given only at issue, so cancelled drafts leave no gaps. An issued invoice is never deleted.

### 10.3 Tax engine — calculation order (PRD §12.2 with one change)

For each active line:

1. `line_gross = unit_price × qty` (unit_price already includes variant + modifier deltas).
2. Subtract the line discount. Then share any order-level discount across lines **in proportion to their amount after line discounts**. Round each share to 2 decimals; any leftover paisa goes to the **largest line** (tie → first line).
3. Taxable value and tax:
   - **Prices exclude tax:** `taxable = discounted_amount`; each component `= round(taxable × rate)`.
   - **Prices include tax** (⚠ Change from PRD): each component `= round(discounted_amount × rate / (1 + total_rate))`, then `taxable = discounted_amount − Σ components`. This makes the line total equal exactly what the customer saw on the menu (see vector V3).
4. Service charge (if on): `% × Σ taxable` of lines; taxed with its own tax category.
5. `total_before_round = Σ taxable + Σ tax + service_charge + service_charge_tax`.
6. Round-off per setting (`NONE`, `0.50`, `1.00`) using half-up; `round_off = rounded − total_before_round` (can be negative).

Intra-state (outlet state = place of supply) → CGST + SGST. Inter-state → IGST. Dine-in and takeaway → place of supply is the outlet state. Changing it needs the `billing.place_of_supply.override` permission.

### 10.4 Tax test vectors (MUST pass; add more as bugs appear)

**V1 — exclusive tax, order discount, round-off** (5% GST = 2.5% CGST + 2.5% SGST)

| Line | Qty × Price | Gross | Order disc 10% | Taxable | CGST | SGST |
| --- | --- | --- | --- | --- | --- | --- |
| Paneer Butter Masala | 2 × 280.00 | 560.00 | 56.00 | 504.00 | 12.60 | 12.60 |
| Butter Naan | 4 × 40.00 | 160.00 | 16.00 | 144.00 | 3.60 | 3.60 |
| **Total** | | 720.00 | 72.00 | 648.00 | 16.20 | 16.20 |

Total before round = 648.00 + 32.40 = 680.40 → round to ₹1 → **680.00**, round_off = **−0.40**.

**V2 — inclusive tax, clean number**: 1 × ₹105.00 incl. 5% → CGST = 105 × 0.025 / 1.05 = **2.50**, SGST **2.50**, taxable **100.00**, total **105.00**.

**V3 — inclusive tax, awkward number**: 1 × ₹99.00 incl. 5% → each component = 99 × 0.025 / 1.05 = 2.357… → **2.36**; taxable = 99.00 − 4.72 = **94.28**; total **99.00** ✔. (The PRD method would give 94.29 + 2.36 + 2.36 = 99.01 ✘.)

**V4 — flat order discount with a leftover paisa**: 3 lines × ₹100.00, flat discount ₹50.00 → each share 16.666… → 16.67 × 3 = 50.01 → the extra −0.01 goes to the first (tied largest) line → shares **16.66, 16.67, 16.67**.

**V5 — IGST**: 1 × ₹200.00 excl., 5% IGST, inter-state → IGST **10.00**, total **210.00**.

**V6 — composition dealer**: same as V1 but `registration_type = COMPOSITION` → no tax lines, bill title "Bill of Supply", total 648.00 → **648.00**.

**V7 — service charge**: V1 lines, service charge 5% on taxable (648.00) = 32.40, taxed 5% (CGST 0.81, SGST 0.81) → 648.00 + 32.40 + 32.40 + 1.62 = 714.42 → **714.00**, round_off **−0.42**.

**V8 — 100% discount (complimentary)**: total **0.00**, no round-off, tax 0.00, requires approval.

**V9 — fractional quantity**: 0.500 × ₹360.00 = 180.00 excl. 5% → CGST 4.50, SGST 4.50, total 189.00.

**V10 — discount larger than the line**: rejected (`validation_error`); a discount can't make a line negative.

### 10.5 Discounts
- Line or order level; percent or flat; **reason required** (pick list + free text).
- Limits per role from settings (default cashier 10%, manager 30%, owner/admin unlimited). Over the limit → `403 approval_required` → manager PIN.
- A flat discount is converted to an effective % to check the limit.
- Discount is applied **before** tax (it reduces the taxable value).
- A discount can be changed only before the invoice is issued. After issue → void and re-issue.

### 10.6 Payments
- Methods (configurable, defaults): `CASH`, `UPI`, `CARD`, `OTHER`. Reference fields: UPI txn ID (optional), card last 4 (optional), note.
- **Split payment:** several payments on one invoice, any mix of methods.
- **Cash over-tender:** customer gives ₹2,000 for ₹1,840 → payment amount recorded = 1,840, `tendered = 2,000`, `change = 160`. Only cash may exceed the amount due.
- Non-cash over-payment → `409 payment_exceeds_due`.
- **Partial payment:** invoice `PARTIALLY_PAID`, `amount_due > 0`. Closing the order needs `PAID`, except via the "credit / pay later" permission (LATER: khata). For Phase 1, a manager can mark the rest as **written-off discount** only by voiding and re-issuing.
- `amount_due = total − Σ payment allocations − Σ credit notes + Σ refunds paid out`.
  - A credit note reduces what the customer owes; paying the refund out in cash/UPI/card gives that money back, so the two cancel out on a fully paid invoice. Example: total 1,000, paid 1,000, credit note 100 refunded in cash → 1,000 − 1,000 − 100 + 100 = **0** (still PAID). On a partly paid invoice a credit note with no payout simply lowers the due: total 1,000, paid 500, credit note 100 → **400**.
  - Refunds paid out on an invoice can never exceed its credit notes, and `amount_due` can never go below 0.
- Invoice becomes `PAID` when `amount_due = 0`. Then the order closes (if its kitchen/serve conditions are met) and the table frees.
- Every payment must belong to an **open cashier session** of the person receiving it (§11). No open session → `409 session_not_open`.
- A static UPI QR (tenant UPI ID from settings) can be shown on screen and on the bill. Payment is recorded manually; we don't process it.

### 10.7 Voids and refunds
- **Void invoice:** only if no payments, or all payments are reversed in the same business date. Reason + approval. Number kept, status `VOIDED`. Stock handled per "food made / not made". The order goes back to an open status (to re-bill) or VOIDED (to end it), chosen by the user.
- **Credit note (refund):** for a PAID or PARTIALLY_PAID invoice. Full, or partial by line/quantity or amount. Tax is reversed in the same proportion as the original. Own number series (`<PREFIX>-CN/FY/000001`). Payout method recorded. Approval required. The original invoice is never edited.
- Refund reports count a credit note on **its own** business date (not the original invoice's date).
- Refund can't exceed `paid − already refunded` → `409 validation_error`.

### 10.8 Complimentary bill
- Owner/manager (or cashier with PIN) marks the order complimentary with a reason → invoice is issued with 100% discount, total 0.00, status PAID immediately, no payment rows.
- Stock is still consumed (the food was made). Shown in the discount report as complimentary.

### 10.9 Printing (browser, no drivers)
- Templates: **58 mm**, **80 mm** and **A4**, chosen per outlet/device (saved in localStorage per device, with an outlet default).
- `@media print` CSS: monospace-friendly layout, no colours, `@page { size: 80mm auto; margin: 0 }` (58 mm similar). Test on Chrome for Android and Windows.
- **Bill must show** (verify with an accountant at go-live): legal/brand name, address, GSTIN, FSSAI no. if set, bill title (Tax Invoice / Bill of Supply), invoice no., date and time, place of supply (state), table/order type, cashier, lines (name, qty, rate, amount), HSN/SAC (A4 only; optional on thermal), subtotal, discounts, taxable value, CGST/SGST/IGST per rate, service charge (with "optional" note if removable), round-off, grand total, payment method(s), footer text.
- **Reprint** prints "DUPLICATE" at the top, increments `printed_count`, and is audited.
- **KOT print:** large font, station name, KOT no., order no., table, time, items with modifiers and notes in bold; CANCEL KOTs print "*** CANCEL ***".
- Auto-print setting per device: bill on issue (on/off), KOT on send (on/off).
- Shareable PDF of the bill: LATER (async via Celery). In Phase 1, "Save as PDF" from the browser print dialog works.

### 10.10 Edge cases

| # | Case | Expected |
| --- | --- | --- |
| B1 | "Generate bill" tapped twice | Idempotency → one invoice, one number |
| B2 | 50 cashiers issue at the same moment | 50 unique, consecutive numbers; no gaps or duplicates (locked series row) |
| B3 | Payment recorded twice due to a retry | Same idempotency key → one payment |
| B4 | Two cashiers settle the same invoice at once | Invoice row locked; the second sees the updated `amount_due`; if the second payment would over-pay → `409 payment_exceeds_due` |
| B5 | Tax rate updated between order placed and bill issued | The bill uses the rate effective at **issue** time |
| B6 | Bill issued, then the customer orders more | See O11: void and re-issue, or a second order for the table |
| B7 | Customer wants to remove an item after the bill is printed, nothing paid | Void the invoice (approval), cancel the item, re-issue; a new number is given, and the old number stays VOIDED |
| B8 | Customer paid by UPI, then the payment turns out to have failed | Cashier reverses the payment (manager approval, same business date) → invoice back to ISSUED/PARTIALLY_PAID; audited |
| B9 | Split between 3 people, uneven amounts | Supported: 3 payments; the last payment is pre-filled with the exact remainder |
| B10 | Cash change calculation | `change = tendered − amount`; tendered must be ≥ amount for cash; shown big on screen |
| B11 | Total after round-off becomes ₹0.00 on a non-comp order (e.g. ₹0.40) | Allowed; status PAID with no payment; flagged in the discount report |
| B12 | Rounding setting changed | Applies to new invoices only |
| B13 | FY changes between issue and refund | Credit note uses the **current** FY credit-note series and references the original invoice number |
| B14 | Refund of a line that had an order-level discount | Refund amount = that line's discounted total incl. its own tax, not the menu price |
| B15 | Refund more than once on the same line | Allowed until refunded qty = sold qty; then `409` |
| B16 | Void after a payment from an earlier business date | Not allowed; use a credit note instead |
| B17 | Printer not connected / print cancelled | Nothing breaks; the invoice stays issued; reprint is available |
| B18 | Bill print on a 58 mm printer with a long item name | Wraps to the next line; quantity and amount stay right-aligned |
| B19 | Invoice requested for an order with all items cancelled | `400 validation_error` (nothing to bill) |
| B20 | Inclusive pricing + discount | Discount applies on the tax-inclusive price, then tax is extracted per §10.3 (vector to add) |
| B21 | Payment method disabled in settings while an invoice is open | Existing payments keep the method; new payments can't use it |
| B22 | Very large bill (₹10,00,000+) | `numeric(12,2)` allows up to ₹9,99,99,99,999.99; a warning shows above a configurable amount (e.g. ₹1,00,000) to catch typos |

### 10.11 Tests
All tax vectors; numbering concurrency; double settle; idempotent replay + reuse with a different body; void and credit-note rules; tax reversal on a partial refund; complimentary flow; amount_due invariants (property-based test: for random payment/refund sequences, `amount_due` is never negative and equals the formula).

### Done when
Every tax vector passes, the e2e bill-and-pay test passes, and an accountant has checked a printed 80 mm bill and an A4 bill for Desi Rasoi.

---

## 11. Module: Cashier session and day-end

### Goal
Know exactly how much cash should be in the drawer, and catch differences the same day.

### Data
`CashierSession(outlet, user_id, device_id, business_date, opened_at, opening_cash, closed_at, expected_by_method JSON, counted_cash, variance, notes, closed_by, status OPEN/CLOSED)` and `CashMovement(session, type PAY_IN/PAY_OUT, amount, reason)`. Pay-ins/pay-outs (petty cash) are in Phase 1 because owners pay vendors from the drawer every day.

### Rules
- A cashier must open a session (enter opening cash) before taking payments. **One open session per user per outlet.**
- Expected cash = opening cash + cash payments − cash refunds + pay-ins − pay-outs.
- Close: the cashier counts cash (denomination helper optional) → variance = counted − expected. A variance above `cash_variance_approval` (default ₹100) needs a manager note/approval.
- Non-cash totals (UPI, card) are shown for matching against the UPI app/card machine but aren't "counted".
- **Day-end (Z-report)** per outlet per business date: requires every cashier session **opened on that business date** closed and no open orders (or each one explicitly carried over by a manager with a reason). Shows sales, tax, discounts, voids, refunds, payments by method, cash variance, top items, KOT count, average prep time.
- Day-end can be re-printed; numbers never change after close, except that late credit notes appear on **their** business date.

### Edge cases

| # | Case | Expected |
| --- | --- | --- |
| C1 | Cashier forgets to close the session | The next day's session can't open until the old one is closed (by the cashier or a manager with a note) |
| C2 | Two cashiers share one drawer | Configure one shared "counter" user, or each takes payments in their own session; the report shows both. (A shared-drawer mode is LATER) |
| C3 | Payment taken by a manager without their own session | Blocked; the manager must open a session too (an opening of ₹0 is fine) |
| C4 | Refund in cash larger than the cash in the drawer | Warning only; allowed with approval (it's real life) |
| C5 | Session open across the business-day cutoff | Stays on its opening business_date and blocks **only that date's** day-end. Payments taken after the cutoff carry the new business_date, so they count in the new day's sales/collection reports (its Z-report lists them as "taken in a session opened on <date>"), but they stay in the original session for cash counting and expected cash |
| C6 | Negative variance (shortage) | Recorded, highlighted in red, audited; never auto-adjusted |
| C7 | Device crashes during close | Close is idempotent; reopening the screen shows the session still OPEN or already CLOSED |

### Done when
The cash variance shown at close equals a manual count in a test scenario with cash, UPI, card, a split payment, a refund and a pay-out.

---

## 12. Module: Inventory (core)

### Goal
When food is sold, stock goes down automatically and correctly. The owner can see what's low, what was wasted and what's missing.

### 12.1 Data
PRD §14.5 subset: `UnitOfMeasure`, `Ingredient(name, category, base_uom, purchase_uom, is_active)`, `IngredientUnitConversion`, `OutletIngredientSetting(reorder_level, critical_level)`, `StockBalance(outlet, ingredient, quantity, avg_cost)`, `StockMovement` (append-only; `lot` nullable for later), `Recipe(menu_item, variant nullable, yield_qty)`, `RecipeIngredient(recipe, ingredient, quantity, uom, wastage_pct)`, `ModifierRecipe(modifier_option, ingredient, quantity, uom)`, `WastageRecord`, `GoodsReceipt` + lines (direct, `po` nullable), `StockCount` + lines.

### 12.2 Units
- Each ingredient has a **base unit** (g, ml or piece). Every ledger quantity is in base units.
- Standard conversions: kg↔g (1000), L↔ml (1000).
- Ingredient-specific conversions: "1 crate tomato = 20 kg", "1 tray egg = 30 pcs", "1 packet paneer = 200 g".
- Converting across dimensions (kg → pieces) is rejected unless an ingredient-specific conversion exists.

### 12.3 Movement types (Phase 1)

| Type | Sign | Created by |
| --- | --- | --- |
| OPENING | + | Opening stock entry (once per outlet + ingredient) |
| PURCHASE_RECEIPT | + | Direct goods receipt |
| SALE_CONSUMPTION | − | Order through recipe (automatic) |
| CONSUMPTION_REVERSAL | + | Cancel/void when the food wasn't made |
| WASTAGE | − | Wastage record, or void/cancel with "food made" |
| ADJUSTMENT_IN / ADJUSTMENT_OUT | + / − | Manual adjustment or stock count variance |

Every movement saves: outlet, ingredient, quantity (base unit), unit_cost, value, type, reference (type + id), reason, actor, business_date, created_at. Movements are never edited or deleted; mistakes are fixed with a new opposite movement.

### 12.4 Posting service (the heart of inventory)
```
post_movements(outlet, lines[], type, reference):
  with transaction.atomic():
    for ingredient in sorted(lines by ingredient_id):            # fixed lock order
      balance = StockBalance.select_for_update().get_or_create(outlet, ingredient)
      if type is inbound with cost: update weighted average (12.6)
      new_qty = balance.quantity + signed_qty
      if new_qty < 0: apply negative_stock_policy (12.7)
      insert StockMovement(...)
      balance.quantity = new_qty; save
    enqueue low-stock check on_commit
```
The balance is **never typed in by a user**. It changes only through this service.

### 12.5 Recipes and consumption
- A recipe belongs to a menu item; it can be specific to a variant (Half vs Full). Lookup order: variant recipe → item recipe → none.
- Modifiers can add ingredients (e.g. "Extra cheese" = +30 g cheese).
- Consumed qty per ingredient = `recipe qty × (1 + wastage_pct) × order qty ÷ yield_qty`, converted to base units, rounded to 3 decimals.
- Trigger (outlet setting): at **PLACED** (default) or at **READY**.
- Consumption is posted per OrderItem; each movement references the OrderItem ID, so reversal is exact.
- Items with no recipe: allowed and sold normally, but flagged. Reports show **recipe coverage %** (items sold with a recipe ÷ items sold).
- The recipe used is the one **at posting time**. Later recipe edits never change past movements.

### 12.6 Cost (weighted average, PRD §13.7)
- On receipt: `new_avg = (old_qty × old_avg + recv_qty × recv_cost) ÷ (old_qty + recv_qty)`.
- If `old_qty ≤ 0` (zero or negative stock): `new_avg = recv_cost` (don't let negative stock create nonsense costs).
- Consumption, wastage and adjustments out are valued at the current average cost.
- Opening stock needs a unit cost (it can be 0 if unknown, but the stock value report then shows "cost missing").
- Receipt cost is the **taxable rate excluding GST** (GST input credit is the accountant's business; we store tax separately on the receipt line).

### 12.7 Negative stock
- Tenant/outlet setting: `ALLOW_WITH_ALERT` (default for sales, so service is never blocked) or `BLOCK`.
- With BLOCK: placing an order that would go negative returns `409 insufficient_stock` listing the ingredients; a manager can override with PIN.
- Wastage and manual adjustments **always** block going below zero (you can't waste what you don't have).
- Negative balances show in red on the stock screen and in the daily digest.

### 12.8 Other stock operations
- **Opening stock:** once per outlet + ingredient. A second attempt → use an adjustment instead.
- **Direct goods receipt:** supplier name (free text or a simple Supplier record), invoice no. (optional), date, lines (ingredient, qty, unit, rate, GST %). Posting is idempotent. A posted receipt can't be edited; to fix it, post a reversing ADJUSTMENT_OUT with reason "receipt correction" and a new receipt.
- **Wastage:** ingredient, qty, unit, reason (`EXPIRED`, `SPOILED`, `PREP_ERROR`, `RETURNED`, `OTHER`), note. Above `wastage_approval_value` (₹) → manager approval.
- **Manual adjustment:** in/out, reason required; above `adjustment_approval_value` → approval.
- **Stock count:** start a count (snapshot of system qty per ingredient at start) → enter counted qty (full or partial list) → post → variance movements are created against the **current** system qty at post time, with a variance report (qty and ₹ value).

### 12.9 Alerts
- Low stock: balance ≤ reorder_level; critical: ≤ critical_level; negative: < 0.
- Dashboard widget (live) + a daily email digest via Celery Beat at the outlet's `low_stock_digest_time` (default 22:30). Tenant-aware task per PRD §16.3.

### 12.10 Screens
Ingredients (list, form, conversions, reorder levels per outlet), Recipes (from the menu item form and a recipe list with a coverage view), Stock on hand (search, filter, low/negative chips, value), Movements (cursor-paginated ledger with filters), Receive goods, Wastage, Adjustment, Stock count (mobile-friendly entry with search).

### 12.11 Edge cases

| # | Case | Expected |
| --- | --- | --- |
| I1 | 100 orders consume the same ingredient in parallel | Exact final balance (row lock); test with real Postgres |
| I2 | Order cancelled after consumption at PLACED | CONSUMPTION_REVERSAL with the same qty and cost as the original movement |
| I3 | Void with "food made" | No reversal; the consumed qty stays and is re-tagged by an equal pair: CONSUMPTION_REVERSAL + WASTAGE (reason "void – food made"), so reports show it as waste |
| I4 | Trigger = READY and the order is cancelled before ready | Nothing was posted, so nothing is reversed |
| I5 | Trigger setting changed while orders are open | Each order records which trigger was used when placed (`consumption_trigger_snapshot`), so it's never posted twice or skipped |
| I6 | Recipe edited after an order was placed | Past movements unchanged; reversal uses the original movement quantities, not the new recipe |
| I7 | Ingredient archived but still in a recipe | Archiving is blocked while it's in an active recipe; the UI lists those recipes |
| I8 | Recipe unit can't convert (pieces vs g, no conversion) | Recipe can't be saved; clear error |
| I9 | Receipt in a purchase unit (crate) | Converted to the base unit with the ingredient conversion; rate converted to the per-base-unit cost |
| I10 | Receipt arrives while the balance is negative | Balance moves up; avg cost = receipt cost (§12.6) |
| I11 | Opening stock entered after sales already happened | Allowed (common at go-live) but warned; it's still the first OPENING for that ingredient |
| I12 | Stock count while service is running | Variance is computed against the system qty **at posting**, so sales during counting are respected; a note tells staff to count quiet items first |
| I13 | Fractional rounding over many orders (e.g. 12.3333 g) | Quantities kept at 3 decimals per movement; tiny drift is accepted and shows in the count variance |
| I14 | Modifier with a recipe on an item without one | Modifier ingredients are still consumed; the item itself is flagged as no-recipe |
| I15 | Same ingredient in the item recipe and a modifier | Both consumed; quantities add up |
| I16 | Item sold at an outlet where the ingredient was never set up | A balance row is auto-created at 0, then goes negative per policy; alert raised |
| I17 | Wastage typed in the wrong unit (kg instead of g) | Shows the converted base qty and ₹ value before confirm; above the threshold needs approval |
| I18 | Goods receipt posted twice | Idempotency → one posting |
| I19 | Deleting a movement | Not possible; only reversing movements |
| I20 | Cross-outlet stock access by a manager of one outlet | 403 / filtered (ISO-8) |

### 12.12 Tests
Posting concurrency (I1); reversal exactness; weighted average including the negative case; unit conversion matrix; BLOCK vs ALLOW policy; stock count variance; ledger reconciliation (`balance == Σ movements` for every ingredient, run as a test and as a nightly check command); ISO-3, ISO-8.

### Done when
For a scripted day of 200 orders, cancels, voids, wastage and a receipt, every balance equals the sum of its movements, and the stock value matches a hand calculation.

---

## 13. Module: Dashboard and reports

### Goal
The owner sees true numbers, the same ones the invoices add up to.

### 13.1 Definitions (PRD §12.3; every report states which it uses)

| Term | Formula |
| --- | --- |
| Gross sales | Σ line gross before discounts, excluding tax |
| Discounts | Σ line + allocated order discounts (complimentary shown separately) |
| Net sales | Gross − discounts (taxable value), excl. tax and service charge |
| Tax | Σ CGST + SGST + IGST + cess |
| Total billed | Net + tax + service charge + round-off |
| Collections | Σ payments received, by method |
| Refunds | Σ credit notes, on the credit note's business date |
| Outstanding | Σ amount_due of ISSUED / PARTIALLY_PAID invoices |
| AOV | Net sales ÷ number of PAID invoices |

Voided invoices are **excluded** from sales totals and shown only in the voids report.

### 13.2 Phase 1 reports

| ID | Report | Filters | Notes |
| --- | --- | --- | --- |
| R1 | Dashboard (today) | Outlet | Gross, net, orders by status, AOV, payments by method, top 5 items, low stock count, open orders, vs same weekday last week |
| R2 | Daily sales | Business date range (≤ 31 days on screen), outlet | One row per day |
| R3 | Item-wise sales | Range, outlet, category | Qty, gross, discount, net; includes variants |
| R4 | Category-wise sales | Range, outlet | |
| R5 | Order type | Range, outlet | Dine-in / takeaway / delivery, plus source |
| R6 | Discounts, comps, voids, cancels after KOT, refunds | Range, outlet, user | Who did it, who approved, reason |
| R7 | Tax summary | Range, outlet | By rate and component; separate rows for credit notes |
| R8 | Payment / collection summary | Range, outlet, method, cashier | |
| R9 | Day-end (Z-report) | Business date, outlet | See §11 |
| R10 | Cashier session report | Session | Expected vs counted |
| R11 | Stock on hand + value | As-of now, outlet, category | Low/negative flags |
| R12 | Stock movements | Range, outlet, ingredient, type | Cursor-paginated |
| R13 | Wastage | Range, outlet, reason | Qty + ₹ value |
| R14 | Consumption vs recipe coverage | Range, outlet | Recipe coverage %, food cost % only when coverage ≥ a threshold, otherwise "insufficient data" |
| R15 | KOT / kitchen timing | Range, outlet, station | Avg time placed → ready |

### 13.3 Rules
- All aggregation in the database (`Sum`, `Count`, grouped by business_date).
- Dashboard cached ≤ 60 s per tenant + outlet + date; the cache is dropped on invoice issue/pay/void/credit note.
- CSV export: synchronous up to 5,000 rows **and** ≤ 31 days; above that → `400` with "narrow the range" (async exports are Phase 2).
- Numbers carry a label: **Actual** (from transactions) or **Calculated** (derived, e.g. stock value, food cost %).
- A manager sees only their outlets; a cashier sees only their own session report.

### 13.4 Edge cases

| # | Case | Expected |
| --- | --- | --- |
| RP1 | Order placed at 00:30 | Counted on the previous business date |
| RP2 | Invoice voided the next day | Removed from the original day's sales; the day-end print taken earlier shows a "revised after close" note when re-printed |
| RP3 | Credit note issued on a later day | Shown on the credit note's day; the original day stays unchanged |
| RP4 | Partially paid invoice at day-end | Shown as outstanding in the day-end report |
| RP5 | Item renamed mid-month | Reports group by menu_item_id and show the **current** name (with the snapshot name on invoice-level drill-down) |
| RP6 | Range across the FY boundary | Allowed; totals are fine; tax report shows FY in rows |
| RP7 | Report requested for an outlet without access | 403 |
| RP8 | No data in range | Empty state, not an error |
| RP9 | Dashboard total ≠ invoice total | Must never happen: automated test compares them for random seeded data |

### Done when
Every report's totals equal a direct sum over the invoices/movements in tests, and Desi Rasoi's owner confirms the day-end matches their own count after a pilot day.

---

## 14. Performance targets (Phase 1)

| What | Target (measured, p95) |
| --- | --- |
| POS menu payload load | < 1.5 s on a mid-range Android over 4G |
| Add item to cart (local) | Instant (no network call until save) |
| Place order / send KOT | < 500 ms server time |
| Issue invoice | < 500 ms server time |
| Record payment | < 300 ms server time |
| Kitchen display poll | < 200 ms server time |
| Dashboard | < 800 ms (cached < 100 ms) |
| Queries per POS write endpoint | ≤ 25 (asserted in tests) |
| Load scenario | 3 outlets × 5 devices, 30 orders/min per outlet for 30 min, no errors |

Record the actual measured numbers in `BUILD_STATUS.md`. Don't claim numbers that weren't measured.

---

## 15. Pilot (go-live) checklist

Before Desi Rasoi bills real customers:

- [ ] Restaurant profile, GSTIN, FSSAI, address correct
- [ ] Tax setup checked by the owner's accountant; "Tax setup verified" ticked
- [ ] Invoice prefix and FY confirmed
- [ ] Full menu, prices, variants, modifiers checked on a printed menu
- [ ] Stations set; every item mapped to a station
- [ ] Tables and areas match the floor
- [ ] Users created with the right roles; manager PINs set
- [ ] Discount limits and approval thresholds set
- [ ] Recipes for the top 20 selling items (at least); coverage % visible
- [ ] Opening stock entered for recipe ingredients
- [ ] Bill and KOT test prints on the restaurant's printers (58/80 mm) look right
- [ ] Devices: counter PC/tablet, kitchen display, waiter phones tested on the restaurant's Wi-Fi/4G
- [ ] Backup ran and a restore was tested
- [ ] Staff trained (30 min per role); a printed one-page guide per role (Hindi + English)
- [ ] Run **in parallel** with the current system for 2–3 days; compare day-end totals each night

---

## 16. Default settings (seeded per outlet)

| Setting | Default |
| --- | --- |
| business_day_cutoff | 04:00 |
| prices_include_tax | false (verify per restaurant) |
| rounding | 1.00 (nearest ₹1) |
| service_charge | off |
| cashier_discount_limit_pct | 10 |
| manager_discount_limit_pct | 30 |
| cashier_cancel_window_min | 5 |
| consumption_trigger | PLACED |
| negative_stock_policy | ALLOW_WITH_ALERT |
| wastage_approval_value | ₹500 |
| adjustment_approval_value | ₹500 |
| cash_variance_approval | ₹100 |
| kot_age_amber_min / red_min | 10 / 20 |
| kitchen_display_enabled | true |
| auto_print_kot / auto_print_bill | false / false (per device) |
| low_stock_digest_time | 22:30 |
| payment methods | Cash, UPI, Card, Other |

---

## 17. Testing summary

| Suite | Contents | When |
| --- | --- | --- |
| Isolation (release blocker) | ISO-1, 3, 5, 6, 8 in Phase 1 (2, 4, 7, 9 when CRM/exports/tasks land) | Every CI run |
| Unit / service | Tax engine vectors, order transitions, numbering, payments, stock posting, unit conversion, business date | Every CI run |
| API / permissions | Role matrix (table-driven), error shapes, pagination of every list route, idempotency replay/reuse | Every CI run |
| Concurrency | 50 parallel invoice issues, 2× settle, 2× ready, 100 parallel consumptions, 2 waiters on one table | Every CI run (real Postgres) |
| Reconciliation | Dashboard = invoices; stock balance = Σ movements; amount_due formula | Every CI run + nightly command in prod |
| Frontend | Typecheck, lint, component tests for cart maths display, payment modal, KOT card | Every CI run |
| E2E (Playwright) | Login → POS order → KOT → ready → bill → split pay → print view; cancel with PIN; void; refund; goods receipt; wastage; day close; cross-tenant URL attempt | Every merge to main |
| Load | Scenario in §14 | Before the pilot |

---

## 18. Open decisions (with the default this plan uses)

| # | Question | Default until decided | Needed by |
| --- | --- | --- | --- |
| D1 | Final product name and domain | `localhost` / placeholder | Sprint 0 |
| D2 | Desi Rasoi GSTIN, registration type, invoice prefix | Seed with placeholders, block go-live | Sprint 2 |
| D3 | Consumption at PLACED or READY | PLACED | Sprint 5 |
| D4 | Negative stock: block or allow | Allow with alert | Sprint 5 |
| D5 | Service charge offered? | Off | Sprint 4 |
| D6 | Inclusive-tax rounding method (§10.3) | Extract components first (this plan) | Sprint 4 — accountant to confirm |
| D7 | Allow 2 open orders per table (O11)? | Yes, only via "new order for same table" | Sprint 3 |
| D8 | Bill before serve allowed? | Yes | Sprint 3 |
| D9 | Phase 2 order: offline billing vs Zomato/Swiggy vs printer agent | Decide after the pilot | End of Sprint 6 |
| D10 | Pricing plan and free trial length | Not needed to build Phase 1 | Before launch |

---

## 19. Phase 2 preview (so Phase 1 doesn't block it)

1. **Offline billing** on the POS (local queue, per-device invoice number blocks, sync with idempotency).
2. **Zomato/Swiggy** through an integration layer (UrbanPiper or similar), using `order_source` / `source_ref`.
3. **Local print agent** for silent printing and station-wise KOT routing to network printers.
4. Purchases (PO → approval → receipt → vendor invoice → supplier payment), lots and expiry (FEFO), stock transfers.
5. CRM basics: customer profile, visit history, khata (credit), WhatsApp bill (after approval).
6. Split bill, merge tables, QR menu, async exports (XLSX/PDF), staff shifts, expenses.

---

*Keep this document updated as decisions are made. Every change from the PRD should get an ADR in `docs/ADR/`, and every sprint gate result goes in `docs/BUILD_STATUS.md` with the date and the real test output.*
