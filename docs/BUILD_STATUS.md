# Build status

Every gate result below was actually run; the output is quoted, not summarised from memory.
Newest sprint first.

---

## Sprint 5 — Inventory core · gate passed locally; not yet committed or run on GitHub CI · 2026-12-10

**Gate:** selling an item reduces stock correctly; cancel/void restore it correctly; the balance always equals the sum of movements. **Passed locally**, results below.

Full report: [sprints/SPRINT_5.md](sprints/SPRINT_5.md). New decision: [ADR 0018](ADR/0018-inventory-ledger-and-consumption.md) (the stock ledger, consumption, negative stock, approvals).

### Tasks

| # | Task | Status | Where |
| --- | --- | --- | --- |
| 5.1 | Units, conversions, ingredients, outlet levels | Done | `apps/tenant/inventory/` (new app, `units.py`, migrations `0001`, `0002`) |
| 5.2 | Balance + append-only ledger, posting under locks | Done | `inventory/posting.py`, Postgres trigger in `0002` |
| 5.3 | Opening stock, goods receipt, weighted average cost | Done | `inventory/services.py` |
| 5.4 | Recipes (item / variant / modifier), coverage | Done | `inventory/services.py`, `selectors.recipe_coverage` |
| 5.5 | Consumption on place or ready, reversal, "food made" | Done | `inventory/consumption.py`, hooks in `orders/services.py`, `orders/0002` |
| 5.6 | Wastage, adjustment, stock count | Done | `inventory/services.py` |
| 5.7 | Low and negative stock alerts, daily email | Done | `selectors.alerts`, `inventory/tasks.py`, Beat schedule |
| 5.8 | Frontend screens | Done | `components/inventory/`, `/inventory/*`, Overview card, POS shortage panel |
| 5.9 | 100 parallel consumptions, ledger reconciliation, ISO-3, ISO-8 | Done | `tools/concurrency_check.py` (checks 9-10), `check_stock_ledger`, `tests/test_isolation.py` |

### Results

| Check | Result |
| --- | --- |
| Backend full suite, in the container | `1637 passed in 272.59s (0:04:32)` |
| ruff check / ruff format --check | `All checks passed!` / `173 files already formatted` |
| mypy | `Success: no issues found in 173 source files` |
| `makemigrations --check --dry-run` | `No changes detected` |
| OpenAPI `spectacular --validate --fail-on-warn` | no warnings; `openapi.yaml: unchanged` |
| `tools/concurrency_check.py --serve 3` | all 11 checks `ok`, including `100 parallel sales of PBM (I1): statuses [200], 5 ingredients, balances exact, ledger chained` and `100 parallel cancels restore stock: statuses [200], every balance back exactly` |
| `manage.py check_stock_ledger` | `desirasoi: ok` · `testcafe: ok` |
| `scripts/smoke.sh` | 18 lines, all `ok`, including `sale used stock (5 ingredients)` and `cancel returned the stock (5 ingredients)` |
| Frontend `pnpm lint`, `pnpm typecheck` | clean |
| Frontend `pnpm test` | `Test Files 29 passed (29)`, `Tests 138 passed (138)` |
| Frontend `pnpm build` | compiled; 32 static pages, including the 8 `/inventory` routes |
| Playwright `pnpm e2e` | `1 passed (7.5s)` |

### Known limitations and notes

- **Not committed, not pushed, so not run on GitHub CI.**
- Nobody has clicked through the inventory screens in a real browser.
- D3 (use stock on place) and D4 (allow negative with an alert) are the defaults and await the owner's confirmation.

---

## Sprint 4 — Billing and payments · gate passed locally; not yet committed or run on GitHub CI · 2026-12-10

**Gate:** the Playwright e2e of order → KOT → bill → split pay → print passes, and the numbering, idempotency and tax tests pass. **Passed locally**, results below. The e2e ran in Google Chrome against the dev stack; it is not in CI yet.

Full report: [sprints/SPRINT_4.md](sprints/SPRINT_4.md). New decisions: [ADR 0016](ADR/0016-billing-issue.md) (issuing a bill: snapshot, discount approval, O11, closing) and [ADR 0017](ADR/0017-payments-corrections-cash-drawer.md) (payments, voids, credit notes, the cash drawer). Updated: [ADR 0012](ADR/0012-invoice-numbering.md) (the number format is decided).

### Tasks

| # | Task | Status | Where |
| --- | --- | --- | --- |
| 4.1 | Tax engine + test vectors | Done | `common/tax_engine.py`, `tests/tax_vectors/` (328 tests) |
| 4.2 | Invoice issue (snapshot), numbering under lock, bill print 58/80 mm/A4 | Done | `apps/tenant/billing/` (new app, migration `billing/0001_initial`); `common/numbering.py` (`DRV/2627/00123`), `restaurant/0003_short_series_prefixes`; `approvals.approve_with_pin`; `orders.services.close_if_settled` and the O11 guards; frontend `components/billing/` and the Orders screen |
| 4.3 | Payments: split, cash change, references, partial, allocation | Done | `billing/cash.py` (`record_payments`, `reverse_payment`); `Payment`, `PaymentAllocation`; migration `billing/0002_payments_credit_notes_sessions` |
| 4.4 | Complimentary, void, credit notes (full / by line / amount) with approval | Done | `billing/corrections.py`; `CreditNote`, `CreditNoteLine`; complimentary in `services.issue_invoice`; `orders.services.reopen_if_closed` |
| 4.5 | Cashier session: open, pay in/out, close, expected vs counted | Done | `CashierSession`, `CashMovement`; `cash.open_session` / `close_session`; `billing/money_views.py` (14 routes) |
| 4.6 | Frontend: bill screen, payment, history, reprint, void/refund, cash close | Done | `components/billing/` (`PaymentForm`, `Corrections`, `CreditNoteSlip`, `BillsHistory`, `CashDrawer`); `/bills`, `/cash`; Bill dialog and Orders panel |
| 4.7 | 50 parallel bills, double settle, payment races, tax vectors, e2e | Done | `tools/concurrency_check.py` (checks 5-8); `tests/test_payments.py`, `test_refunds.py`; `apps/frontend/e2e/checkout.spec.ts` |

### Results (4.3-4.7, the gate)

| Check | Result |
| --- | --- |
| **Playwright e2e** `pnpm e2e` (Chrome, dev stack), run twice | `ok 1 e2e\checkout.spec.ts:36:1 › order -> KOT -> bill -> split pay -> print (5.7s)` · `1 passed (7.1s)` |
| Backend full suite, in the container | `1382 passed in 224.09s (0:03:44)` |
| `test_payments.py` + `test_refunds.py` + `test_billing.py` + `test_role_matrix.py` | `714 passed in 112.16s` (14 + 12 + 26 + 662) |
| ruff check / ruff format --check | `All checks passed!` / `157 files already formatted` |
| mypy | `Success: no issues found in 157 source files` |
| `makemigrations --check --dry-run` | `No changes detected` |
| OpenAPI `spectacular --validate --fail-on-warn`, compared with `openapi.yaml` | no warnings, no difference |
| Frontend `pnpm lint`, `pnpm typecheck` | clean |
| Frontend `pnpm test` | `Test Files 24 passed (24)`, `Tests 122 passed (122)` |
| Frontend `pnpm build` | compiled; 24 static pages, including `/bills` and `/cash` |
| `tools/concurrency_check.py --serve 3` | all 9 checks `ok`: `50 parallel bills: statuses [201], numbers ['DRV/2627'] 44..93`, `same payment sent 5x at once: statuses [201, 409, 409, 409, 409], payments 1, bill PAID`, `two cashiers take one bill at once: statuses [201, 409], payments 1, bill PAID` |
| `scripts/smoke.sh` | all checks `ok` |

### Results (4.2)

| Check | Result |
| --- | --- |
| Backend full suite, in the container | `1258 passed in 182.73s` |
| `tests/test_billing.py` (after the last change) | `26 passed` |
| `tests/test_role_matrix.py` (after the last change) | `564 passed` |
| ruff check / ruff format --check | `All checks passed!` / `152 files already formatted` |
| mypy | `Success: no issues found in 152 source files` |
| `makemigrations --check --dry-run` | `No changes detected` |
| OpenAPI `spectacular --fail-on-warn`, compared with `openapi.yaml` | no warnings, no difference |
| Frontend `pnpm lint`, `pnpm typecheck` | clean |
| Frontend `pnpm test` | `Test Files 21 passed (21)`, `Tests 108 passed (108)` |
| Frontend `pnpm build` | compiled; 22 static pages |
| `tools/concurrency_check.py --serve 3` | all 7 checks `ok`, including `20 parallel bills: statuses [201], numbers ['DRV/2627'] 22..41` and `two bills of one order at once: statuses [201, 409], bills 1` |

### Known limitations and notes

- **Not committed.** Nothing from Sprints 2–4 has been committed or pushed yet.
- The accountant still has to confirm the invoice number format at go-live (D2). Also still open: D5 (service charge, off by default) and D6 (inclusive-tax rounding, ADR 0005).
- A billed order changes only after its bill is voided (no money on it), or through a credit note once money was taken.
- The e2e runs locally only: CI has no running stack yet. Each run leaves one paid takeaway order in the dev tenant.
- `tools/concurrency_check.py` now issues 53 invoices per run (51 zero bills, 2 paid then reversed and voided). Run it only against a development tenant.
- Bills always assume an intra-state supply (CGST + SGST). Inter-state delivery waits for delivery addresses.

### Next

Sprint 5, inventory core (build plan §4). The day-end Z-report and business-day close stay in Sprint 6.3; the drawers and their totals are ready for it.

---

## Sprint 3 — Orders and KOT · gate passed locally; not yet committed or run on GitHub CI · 2026-12-10

**Gate:** order → KOT → preparing → ready → served works end to end on two devices at once.

Full report: [sprints/SPRINT_3.md](sprints/SPRINT_3.md). New decisions: [ADR 0014](ADR/0014-idempotency-keys.md) (idempotency keys) and [ADR 0015](ADR/0015-orders-and-kot.md) (orders, KOT, derived READY, numbering at place).

### Tasks

| # | Task | Status | Where |
| --- | --- | --- | --- |
| 3.1 | Order, OrderItem (snapshots), OrderStatusEvent, numbers per outlet and day | Done | `apps/tenant/orders/models.py`; migration `orders/0001_initial` (one open order per table: partial unique index) |
| 3.2 | Order service | Done | `apps/tenant/orders/services.py`: create, update, edit items, place, send KOT, transition, cancel, void, item cancel, hold, move table |
| 3.3 | Idempotency | Done | `apps/tenant/idempotency/` (`@idempotent`, records for 24 h, nightly purge task); a decorator, not middleware (ADR 0014) |
| 3.4 | KitchenTicket per station, ticket status, derived READY | Done | `KitchenTicket`, `KitchenTicketLine`; `refresh_ready()`; the order is locked before its tickets |
| 3.5 | Table status, the real S5/S6 guards | Done | `GET floor/`; `apps/tenant/orders/guards.py` registers the open-order checks |
| 3.6 | Frontend: POS, Orders, Kitchen display (polling every 5 s) | Done | `app/(tenant)/{pos,orders,kitchen}`, `components/{pos,orders,kitchen}/`, `lib/orders/`, `lib/data/{usePolling,useOnline}.ts`; also `/account/pin` |
| 3.7 | KOT print view, 58 and 80 mm | Done | `components/kitchen/KotSlip.tsx`, `.kot-print` in `globals.css`; `POST kitchen/tickets/{id}/print` counts prints and audits reprints |
| 3.8 | Tests: transitions, concurrency, idempotent place | Done | `tests/test_orders.py`, `test_kitchen.py`, `test_idempotency.py`, the role matrix; real parallel requests in `tools/concurrency_check.py` |

Done in parallel by another session: Sprint 4 task 4.1, the tax engine (`common/tax_engine.py`, `tests/tax_vectors/` with 328 vectors, `docs/sprints/SPRINT_4.md`). Its tests run in the suite below.

### Results

Run on 2026-12-10 against the running development stack (all nine services healthy). Docker Desktop had to be restarted first; the frontend container was rebuilt and the backend restarted with the Sprint 3 code.

**Migrations** (`makemigrations idempotency orders`, then `migrate_schemas`):

```
[standard:public]   Applying idempotency.0001_initial... OK
[standard:public]   Applying orders.0001_initial... OK
[1/2 (50%) standard:desirasoi]   Applying idempotency.0001_initial... OK
[1/2 (50%) standard:desirasoi]   Applying orders.0001_initial... OK
[2/2 (100%) standard:testcafe]   Applying idempotency.0001_initial... OK
[2/2 (100%) standard:testcafe]   Applying orders.0001_initial... OK
```

**The gate, two devices at once.** Two separate sessions through the live backend:
- device A: the cashier, front of house;
- device B: the owner, on the kitchen screen.

```
A placed       #23 T1 PLACED
B sees KOTs    [(1, 'Kitchen', 'NEW')]
A sees         PREPARING          (B tapped Start)
A sees         READY              (B tapped Ready; READY derived from the tickets)
served         200 SERVED         (A, POST transition {"to": "SERVED"})
B screen left  0 active tickets   (B tapped Bump)
clean-up void  200 VOIDED
```

**Real parallel requests** (`python tools/concurrency_check.py --serve 3 --password …`, threads released together by a barrier). The tool starts its own gunicorn with 3 workers × 4 threads, so up to 12 requests really run at the same time. The development backend runs one worker, which would have queued them.

```
testing a server with 3 workers x 4 threads
ok    20 parallel places: statuses [200], numbers 117..136
ok    same key placed 5x at once: statuses [200, 409, 409, 409, 409], order numbers [137], KOTs 1
ok    two READY taps at once: statuses [200, 409]
ok    two opens of table T1: statuses [201, 409]
cleaned up 22 orders
```

The same check passed three more times against the 12-thread server, with 30 orders in parallel each time (numbers 24..53, 55..84 and 86..115), with identical results. An earlier run against the one-worker backend also passed, but it proves nothing about locking: that worker answered the five same-key copies one after another (`[200, 200, 200, 200, 200]`).

How to read it:
- Twenty orders placed at the same instant got twenty different numbers, with no gaps and no duplicates.
- Five copies of one place request (one Idempotency-Key, e.g. a retry after a lost reply) gave one order number and one KOT. The four that arrived while the first was still running were told `409` (key in progress), and a later retry replays the stored answer.
- Two cooks tapping Ready together: one wins, the other gets `409`.
- Two waiters opening table T1 together: one order, one `409`.

**Smoke test through the proxy** (`SMOKE_PASSWORD=… sh scripts/smoke.sh`; the last three lines are new):

```
ok    proxy health (200)
ok    backend ready (db + redis) (200)
ok    frontend app shell (200)
ok    unknown API path is a JSON 404 (404)
ok    unknown tenant host is a 404 (404)
ok    desirasoi owner logs in (200)
ok    desirasoi owner lists outlets (200)
ok    testcafe owner logs in (200)
ok    testcafe owner lists outlets (200)
ok    desirasoi session refused on testcafe (401 session_tenant_mismatch)
ok    desirasoi seeded menu has Paneer Butter Masala (200)
ok    desirasoi go-live checklist (200)
ok    desirasoi POS menu for outlet 7264c0c1-71ac-42f5-b81c-a8e49e89530c (200)
ok    desirasoi order placed, retry replayed (201 200 200 200)
ok    desirasoi KOT 1 on the kitchen screen (200)
ok    desirasoi smoke order cancelled (200)
```

**Backend** (in the backend container):

```
ruff check .                                   All checks passed!
ruff format --check .                          145 files already formatted
mypy .                                         Success: no issues found in 145 source files
manage.py check                                System check identified no issues (0 silenced).
manage.py makemigrations --check --dry-run     No changes detected
spectacular ... --validate --fail-on-warn      openapi.yaml regenerated (84 operations, was 66); a second run is identical
pytest --cov=common --cov=apps                 1183 passed in 259.96s · coverage TOTAL 94%
```

Tests per file:
- Sprint 3: orders 35, kitchen 10, idempotency 8, role matrix 529 (was 403; the 18 new operations × 7 roles).
- Sprint 4.1 (other session): tax vectors 328.
- Unchanged: every Sprint 0–2 file.

Coverage of the new modules:

| Module | Coverage |
| --- | --- |
| orders views | 98% |
| orders models | 96% |
| orders services | 91% |
| orders guards, urls | 100% |
| idempotency decorator | 94% |
| idempotency models | 95% |
| idempotency `tasks.py` | 0% |

`tasks.py` is the nightly Celery wrapper that loops over the tenants. The `purge_expired()` it calls is tested.

**Frontend:**

```
pnpm gen:api      schema.d.ts regenerated (orders, tickets, floor)
pnpm lint         exit 0
pnpm typecheck    exit 0
pnpm test         Test Files 18 passed (18) · Tests 96 passed (96)
pnpm build        Compiled successfully; 22 routes, all prerendered as static
                  (new: /pos, /orders, /kitchen, /account/pin)
```

New frontend tests:

| File | Tests |
| --- | --- |
| `cart.test.ts` | 6 |
| `kitchen.test.ts` | 3 |
| `KitchenDisplay.test.tsx` | 3 |
| `CancelOrderDialog.test.tsx` | 2 |
| `PosScreen.test.tsx` | 2 |
| `nav.test.ts` | +1 (the waiter) |

`PosScreen.test.tsx` covers the lost reply: the retry reuses the same keys and sends nothing twice.

`/pos`, `/orders`, `/kitchen` and `/account/pin` answer 200 through the proxy on `desirasoi.localhost` from the rebuilt container.

### Changes to CI

The Compose job has a new step, "Two devices at once, real parallel requests (Sprint 3 gate)", which runs `tools/concurrency_check.py --serve 3` (its own 12-thread server, since the compose backend has one worker). `scripts/smoke.sh` gained three Sprint 3 checks:
- place with a key and replay it;
- the KOT on the kitchen screen;
- cancel.

It also makes its UUID without `uuidgen`, which Git Bash doesn't have.

### Known limitations and notes

- **Not committed, not pushed, so not yet run on GitHub CI** (true for Sprints 1 and 2 as well). Every CI command passes locally (above).
- No person has clicked through the POS and kitchen screens on two real devices. The gate was run through the same API calls those screens make, from two sessions. The screens are covered by component tests, the build and HTTP checks.
- The kitchen screen polls (5 s) instead of using WebSockets.
- KOTs print through the browser; there is no thermal-printer agent yet.
- Cancelled lines record `food_made`; stock reversal or wastage comes with inventory (Sprint 5).
- BILL_PRINTED and CLOSED come with billing (Sprint 4).
- **Invoice number format:** decided (`DRV/2627/00123`, prefix ≤ 5 characters); applied in Sprint 4.2.
- While the gate ran, the stack was restarted once (`docker compose down`, volumes kept, then `up`) by another session, at the user's request, to cap memory use. That restart also set `mem_limit`s and a single gunicorn worker with `--reload` in `docker-compose.yml`. Every result above comes from the stack after that restart.

### Next

Sprint 4: billing. Invoices issued from orders (4.2), payments and split bills, discounts with limits, the bill print, and closing the order. The tax engine (4.1) is done.

---

## Sprint 2 — Restaurant set-up and menu · gate passed locally; not yet committed or run on GitHub CI · 2026-12-09

**Gate:** Desi Rasoi is fully set up from the seed; menu edits are audited; permission tests pass.

Full report: [sprints/SPRINT_2.md](sprints/SPRINT_2.md). New decisions: [ADR 0011](ADR/0011-menu-pricing-variants-stations.md) (pricing with variants, stations per outlet), [ADR 0012](ADR/0012-invoice-numbering.md) (invoice numbering; offline number blocks), [ADR 0013](ADR/0013-setup-defaults-and-go-live.md) (defaults, placeholders, go-live checklist).

### Tasks

| # | Task | Status | Where |
| --- | --- | --- | --- |
| 2.1 | RestaurantProfile, Outlet, Area, Table, KitchenStation | Done | `apps/tenant/restaurant/` (profile), `apps/tenant/outlets/` (outlet details, Area, RestaurantTable, KitchenStation, guard registry for S5/S6) |
| 2.2 | Tax configuration, categories, rates (effective-dated) + templates | Done | `apps/tenant/restaurant/` (TaxConfiguration, TaxCategory, TaxRate; overlap checks S1/S2; three templates; "tax verified" cleared by any tax change) |
| 2.3 | InvoiceSeries + numbering service | Done | `common/numbering.py`, `allocate_number()` (row lock; FY from issue time, S3/S4). The format was decided and applied in Sprint 4.2 (`DRV/2627/00123`, ADR 0012) |
| 2.4 | Outlet settings | Done | `OutletSettings` with the §16 defaults; cutoff on the outlet with the S10 warning; `common/business_date.py` |
| 2.5 | Menu: categories, items, variants, modifiers, outlet availability/price, 86 | Done | `apps/tenant/menu/` (models, services, `pricing.py`, cached `pos.py` with ETag). Deviations in ADR 0011 |
| 2.6 | Menu CSV import with a validation report | Done | `apps/tenant/menu/csv_import.py`: all or nothing, per-row errors, dry run, UTF-8 with BOM |
| 2.7 | `seed_desi_rasoi` | Done | `apps/tenant/restaurant/management/commands/seed_desi_rasoi.py`; placeholders block go-live (D2) |
| 2.8 | Frontend: Settings and Menu screens | Done | `app/(tenant)/settings/**` (6 screens), `app/(tenant)/menu/**` (5 screens), `components/settings/`, `components/menu/`, `lib/data/`, `lib/settings/`, `lib/menu/` |

### Results

Run on 2026-12-09 against the running development stack (all nine services healthy; the frontend container rebuilt with the Sprint 2 code).

**The seed** (`python manage.py seed_desi_rasoi`, second run on an already-seeded tenant):

```
Desi Rasoi is set up in 'desirasoi'.
Go-live is blocked until these are done (expected for a demo):
  - No sample (placeholder) details are left
  - Tax setup verified with your accountant
  - At least one manager or owner has an approval PIN
```

**Smoke test through the proxy** (`SMOKE_PASSWORD=… sh scripts/smoke.sh`; the last three lines are new):

```
ok    proxy health (200)
ok    backend ready (db + redis) (200)
ok    frontend app shell (200)
ok    unknown API path is a JSON 404 (404)
ok    unknown tenant host is a 404 (404)
ok    desirasoi owner logs in (200)
ok    desirasoi owner lists outlets (200)
ok    testcafe owner logs in (200)
ok    testcafe owner lists outlets (200)
ok    desirasoi session refused on testcafe (401 session_tenant_mismatch)
ok    desirasoi seeded menu has Paneer Butter Masala (200)
ok    desirasoi go-live checklist (200)
ok    desirasoi POS menu for outlet 7264c0c1-71ac-42f5-b81c-a8e49e89530c (200)
```

**Menu edits are audited** (curl as the owner through the proxy):

1. `PATCH menu/items/{Masala Dosa}/` with `{"version": 1, "base_price": "125.00"}` → 200.
2. The same request again, still with version 1 → `409 concurrent_update`, `details.current_version: 2`.
3. `GET audit/events/?page_size=1` → newest event:

```json
{"action":"menu.price_changed","actor":{"email":"owner@desirasoi.test",…},"actor_role":"OWNER",
 "target_type":"menu_item","target_id":"317f6b87-…",
 "data":{"item":"Masala Dosa","short_code":"MD","price":"base",
         "before":{"price":"150.00"},"after":{"price":"125.00"}},"request_id":"d6f1a80d…"}
```

The price was then set back to 150.00 the same way.

**Backend** (in the backend container):

```
ruff check .                                   All checks passed!
ruff format --check .                          125 files already formatted
mypy .                                         Success: no issues found in 125 source files
manage.py check                                System check identified no issues (0 silenced).
manage.py makemigrations --check --dry-run     No changes detected
spectacular ... --validate --fail-on-warn      openapi.yaml: unchanged (66 operations, was 19)
pytest --cov=common --cov=apps                 676 passed in 108.42s · coverage TOTAL 94%
```

Tests per file:
- Sprint 2: role matrix 403 (was 88; all 66 operations × 7 roles), menu 30, restaurant set-up 28, set-up rules 27.
- Unchanged: Sprint 0 and 1 files (188).

Coverage of the new modules: menu 86–100% (CSV import 86%, services 88%), restaurant 93–99%, outlets 89–100%.

**Frontend:**

```
pnpm gen:api      schema.d.ts: unchanged
pnpm lint         exit 0
pnpm typecheck    exit 0
pnpm test         Test Files 13 passed (13) · Tests 77 passed (77)
pnpm build        Compiled successfully; 18 routes, all prerendered as static
                  (/settings, /settings/{profile,outlets,floor,tax,invoices},
                   /menu, /menu/{availability,categories,modifiers,import}, plus Sprint 0–1 pages)
```

Every new page answers 200 through the proxy on `desirasoi.localhost` from the rebuilt container (`docker compose up -d --build --wait frontend`).

### Changes to CI

The Compose job runs `seed_desi_rasoi` twice after provisioning (the second run proves it is re-runnable). `scripts/smoke.sh` gained three Sprint 2 checks: the seeded menu, the go-live checklist, and the POS menu.

### Known limitations and notes

- **Not committed, not pushed, so not yet run on GitHub CI** (true for Sprint 1 as well). Every CI command passes locally (above).
- **Invoice number format vs GST's 16-character limit** is an open decision for the owner and their accountant before Sprint 4 (ADR 0012).
- The go-live checklist reports but doesn't block yet; Sprint 4 makes invoice issue depend on it.
- The S5/S6 blocks (open orders, occupied tables) are wired through the guard registry and tested with a fake check; Sprint 3 registers the real ones.
- Images and logos are URLs; uploads come with object storage.
- No person has clicked through the screens in a real browser yet. They are covered by component tests, the production build, HTTP checks of every page, and the API sequences the pages make.
- On this machine `pnpm build` now runs natively. The Sprint 0 note about Windows Application Control blocking Next's compiler no longer applied today.

### Next

Sprint 3: orders and KOT. Orders and their numbers per business date, the order service (draft, add, place, cancel, hold), idempotency, kitchen tickets per station, the kitchen display, and table status. It also registers the real S5/S6 guards.

---

## Sprint 1 — Tenancy, auth, roles · gate passed locally; not yet committed or run on GitHub CI · 2026-12-08/09

**Gate:** two tenants (`desirasoi`, `testcafe`) run side by side; the isolation tests pass.

Full report: [sprints/SPRINT_1.md](sprints/SPRINT_1.md). Developer guide: [AUTH_AND_PERMISSIONS.md](AUTH_AND_PERMISSIONS.md).

### Tasks

| # | Task | Status | Where |
| --- | --- | --- | --- |
| 1.1 | Client, Domain, provisioning service + `provision_tenant` command + Celery task | Done | `apps/shared/tenancy/` (services, tasks, `provision_tenant` command, `ProvisioningEvent`, superadmin API). Four recorded steps; a failed set-up resumes (T5) |
| 1.2 | User, TenantMembership, outlet access, permission codes as data, role seeding | Done | `identity.TenantMembership` (public); `apps/tenant/access/` (catalog.py, Role, RolePermission, OutletAccess, staff API, `sync_roles`); minimal `apps/tenant/outlets/` (ADR 0008) |
| 1.3 | Login, logout, me, CSRF, password reset (Mailpit), session tenant binding (AUTH-01…10) | Done | `apps/shared/identity/` (views, services, session store, `TenantSessionMiddleware`, throttling, email task). ADR 0003 implemented |
| 1.4 | DRF permission classes: `IsTenantMember`, `HasPermission`, outlet filter, object check | Done | `common/permissions.py`, `apps/tenant/access/context.py` |
| 1.5 | Manager PIN set/verify + approval helper | Done | `PUT /auth/pin`, `apps/tenant/access/approvals.py` (`authorize`), approvers endpoint (ADR 0009) |
| 1.6 | TenantAuditEvent + audit helper | Done | `apps/tenant/audit/` + `apps/shared/platform_audit/`; append-only in Django and by a PostgreSQL trigger |
| 1.7 | Tests ISO-1, ISO-5, ISO-6 + role matrix | Done | `tests/test_isolation.py` (36), `tests/test_role_matrix.py` (88), plus provisioning, auth, members, approvals, audit, sessions |
| 1.8 | Frontend: login, tenant context, permission-aware nav, 401/403 handling | Done | `app/(auth)/`, `components/session/`, `components/auth/`, `lib/auth/`, `lib/nav.ts` (ADR 0010) |

### Results

Run on 2026-12-09, after restarting the stopped stack with `docker compose up -d --wait` (data volumes kept): all ten services healthy, `migrate` exited 0.

**Two tenants side by side** (`provision_tenant` for `desirasoi` and `testcafe`, then `SMOKE_PASSWORD=… sh scripts/smoke.sh`):

```
ok    proxy health (200)
ok    backend ready (db + redis) (200)
ok    frontend app shell (200)
ok    unknown API path is a JSON 404 (404)
ok    unknown tenant host is a 404 (404)
ok    desirasoi owner logs in (200)
ok    desirasoi owner lists outlets (200)
ok    testcafe owner logs in (200)
ok    testcafe owner lists outlets (200)
ok    desirasoi session refused on testcafe (401 session_tenant_mismatch)
```

**Backend** (in the backend container):

```
ruff check .                                   All checks passed!
ruff format --check .                          95 files already formatted
mypy .                                         Success: no issues found in 95 source files
manage.py check                                System check identified no issues (0 silenced).
manage.py makemigrations --check --dry-run     No changes detected
spectacular ... --validate --fail-on-warn      openapi.yaml: unchanged (19 operations)
pytest --cov=common --cov=apps                 276 passed in 35.75s · coverage TOTAL 95%
```

Tests per file: isolation 36, role matrix 88, provisioning 29, auth 19, members 14, approvals 8, audit 12, sessions 4, and the Sprint 0 files (66) unchanged.

**Frontend:**

```
pnpm gen:api      schema.d.ts: unchanged
pnpm lint         exit 0
pnpm typecheck    exit 0
pnpm test         Test Files 9 passed (9) · Tests 65 passed (65)
next build        (docker compose build frontend) Compiled successfully;
                  /, /login, /forgot-password, /reset-password, /_not-found prerendered as static
```

**Manual checks on the running stack** (2026-12-08, curl through the proxy):

- Every page answers 200 through the proxy: `/login` (title "Sign in · Restaurant OS"), `/forgot-password`, `/reset-password?uid=…&token=…`, `/`.
- `GET /api/v1/tenant/context` on `desirasoi.localhost` → `{"tenant":{"name":"Desi Rasoi","slug":"desirasoi"},…}`; on `nosuch.localhost` → JSON 404.
- The browser's own sequence: `GET auth/csrf` → 200; `POST auth/login` with `Owner@DesiRasoi.test` (mixed case) → 200; `GET auth/me` → role OWNER with every non-request code; `POST auth/logout` → 204; `GET auth/me` → 401.
- Staff onboarding, end to end through the **real Celery worker**:
  1. The owner adds `cashier@desirasoi.test` (`POST members/` → 201).
  2. Mailpit receives "You've been added to Restaurant OS: set your password", with the link `http://desirasoi.localhost/reset-password?uid=…&token=…`.
  3. `auth/password/reset/confirm` with that link's values → 204.
  4. The cashier signs in → role CASHIER, exactly the build plan §3 cashier codes.
  5. The cashier tries `GET members/` → 403 `permission_denied` with `details.permission = "users.manage"`.
- Earlier the same day: A's cookie on testcafe → 401 `session_tenant_mismatch`; the superadmin route on a tenant host → 404; login without CSRF → 403 (`details.reason = "csrf"`); the audit list is cursor-paginated.

### Changes to CI

The Compose job now provisions `desirasoi` and `testcafe` with a random owner password and runs the two-tenant section of `scripts/smoke.sh`. The backend job needs nothing new (Redis was already a service; tests use Redis database 9 for the cache).

### Known limitations and notes

- **Not committed, not pushed, so not yet run on GitHub CI.** Every CI command passes locally (above).
- No person has clicked through the screens in a real browser yet. They are covered by component tests, the production build, HTTP checks of every page, and the exact API sequence the pages make.
- There are no screens yet for managing staff or setting a PIN (API only), and the superadmin API has no UI. Branding is the restaurant's name and initial until `RestaurantProfile` (Sprint 2).
- Login lockout counters live in the Redis cache, so a Redis restart resets them. The manager-PIN lockout is in the database.

### Next

Sprint 2: restaurant set-up and menu. Restaurant profile, outlets in full, areas, tables, kitchen stations, tax configuration, invoice series, outlet settings, menu.

---

## Sprint 0 — Foundation · gate passed locally; CI on GitHub needs one more push · 2026-12-08

**Gate:** `docker compose up` from a clean checkout passes every health check; lint, typecheck and test commands run in CI.

### Tasks

| # | Task | Status | Where |
| --- | --- | --- | --- |
| 0.1 | Monorepo skeleton, `.env.example`, README | Done | `README.md`, `.env.example`, `.gitignore`, `.gitattributes`, `.editorconfig` |
| 0.2 | Docker Compose: proxy, backend, frontend, db, redis, worker, beat, object storage, mailpit; health checks | Done | `docker-compose.yml`, `infra/proxy/Caddyfile`. One-shot `migrate` service runs `migrate_schemas --shared`, `migrate_schemas`, `create_public_tenant` before backend/worker/beat start. Object storage is SeaweedFS, not MinIO (ADR 0007) |
| 0.3 | Django + DRF + django-tenants settings, `create_public_tenant` | Done | `apps/backend/config/`, `apps/shared/tenancy` (Client, Domain), `apps/shared/identity` (User, created now because the user model can't change after the first migration) |
| 0.4 | Next.js (App Router, strict TS, Tailwind), design tokens, app shell | Done | `apps/frontend/`. Tokens from PRD §5.5 in `app/globals.css`. Shell: sidebar, top bar, mobile drawer, overview empty state. Branding comes from a neutral default until `/tenant/context` exists (Sprint 1) |
| 0.5 | `common/`: money, error format, pagination, request-ID logging | Done | `common/money.py`, `errors.py`, `pagination.py`, `logging.py`, `health.py`; frontend `lib/money.ts` (BigInt paise), `lib/api/client.ts` |
| 0.6 | drf-spectacular + openapi-typescript in CI | Done | `apps/backend/openapi.yaml` → `apps/frontend/lib/api/schema.d.ts`; CI fails if either is stale |
| 0.7 | CI: lint → type check → tests (Postgres + Redis services) | **Frontend job green on GitHub; backend job fixed locally, not yet re-run** | `.github/workflows/ci.yml`: backend (ruff, mypy, Django checks, pytest, OpenAPI drift), frontend, and a Compose smoke job (`scripts/smoke.sh`). See "CI on GitHub" below |
| 0.8 | ADRs | Done | `docs/ADR/0001`–`0007`: stack versions, identity model, session store, business date, tax-inclusive rounding, middleware order, dev object storage |

### Results

**Clean bring-up** (`docker compose down -v`, then `docker compose up -d --build --wait --wait-timeout 300`): all healthy in 60 s.

```
SERVICE    STATUS
backend    Up 17 seconds (healthy)
beat       Up 17 seconds (healthy)
db         Up 30 seconds (healthy)
frontend   Up 30 seconds (healthy)
mailpit    Up 30 seconds (healthy)
migrate    Exited (0) 17 seconds ago
proxy      Up 11 seconds (healthy)
redis      Up 30 seconds (healthy)
storage    Up 30 seconds (healthy)
worker     Up 17 seconds (healthy)
```

**Smoke test through the proxy** (`sh scripts/smoke.sh`):

```
ok    proxy health (200)
ok    backend ready (db + redis) (200)
ok    frontend app shell (200)
ok    unknown API path is a JSON 404 (404)
ok    unknown tenant host is a 404 (404)
```

**Backend** (in the backend container):

```
ruff check .                                   All checks passed!
ruff format --check .                          40 files already formatted
mypy .                                         Success: no issues found in 40 source files
manage.py check                                System check identified no issues (0 silenced).
manage.py makemigrations --check --dry-run     No changes detected
spectacular ... --validate --fail-on-warn      openapi.yaml: unchanged
pytest --cov=common --cov=apps                 66 passed in 6.48s · coverage TOTAL 93%
```

**Frontend:**

```
pnpm gen:api      schema.d.ts: unchanged
pnpm lint         exit 0
pnpm typecheck    exit 0   (next typegen && tsc --noEmit, strict + noUncheckedIndexedAccess)
pnpm test         Test Files 4 passed (4) · Tests 32 passed (32)
next build        (in Docker) Compiled successfully; / prerendered as static
```

**Manual checks:**

- Celery round trip: `ping.delay()` from `manage.py shell` → worker log `Task common.ping[…] succeeded … 'pong'`.
- Object storage refuses anonymous S3 requests: `GET http://storage:8333/` → `403 AccessDenied`.
- Unknown tenant host (`desirasoi.localhost` before provisioning) → `404 {"error": {"code": "not_found", …, "request_id": …}}`, same body as any other 404.
- Proxy responses carry `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, and no `Server` header.

### CI on GitHub

The repo was pushed to `rajvardhansinghchawda/Resturant-Mangement-Pragyan` (commit `935ee72`). First run: [run 47903985267](https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan/actions/runs/47903985267), 2026-12-07 19:49 UTC.

| Job | Result |
| --- | --- |
| frontend | **success**: install, API types check, lint, type check, tests, build all passed on GitHub |
| backend | **failure at "Set up job"**: GitHub couldn't resolve `astral-sh/setup-uv@v10`. That action publishes only full version tags (`v10.4.2` exists, `v10` returns 404). No project code ran |
| compose | skipped (needs backend) |

Fix: the workflow now pins `astral-sh/setup-uv@v10.4.2` (actionlint: no problems). **Not yet pushed.** The gate is fully closed once a push turns all three jobs green; record that run here.

### Changes after the first write-up (same day)

- **Backend type checking added**: mypy 2.4.1 with django-stubs 6.1.3 and djangorestframework-stubs 3.18.2, configured in `pyproject.toml`, run in CI between lint and tests. It found 15 issues (missing annotations, and attributes that django-tenants and DRF add at runtime but the stubs don't declare); all fixed, no behaviour change, all 66 tests still pass.
- **Documentation for newcomers**: `docs/README.md` (index + glossary), `docs/sprints/SPRINT_0.md` (full sprint report), `docs/ARCHITECTURE.md`, `docs/API_CONTRACT.md`, `docs/DEVELOPMENT.md`.

### Known limitations and notes

- **The backend and Compose CI jobs haven't passed on GitHub yet** (see above). Every command in them passes locally.
- **On this development machine**, a Windows Application Control policy blocks native Python extension DLLs and Next's SWC binary, so the backend (and `next build`/`next dev`) run only in Docker here. Frontend lint, typecheck, tests and `gen:api` run natively. This is a machine restriction, not a project one.
- Celery tasks are not tenant-aware yet. The tenant-aware base task (schema from a validated payload, PRD §16.3) arrives with the first tenant task (provisioning, Sprint 1).
- Sessions use Django's stock DB model in the public schema as a placeholder; Sprint 1 switches to the tenant-bound model in ADR 0003.
- The storage bucket isn't created yet (Sprint 2, menu images).
- Production pieces not built: TLS proxy config, the `runtime` image in a prod Compose override, Sentry, backups. Pilot hardening is Sprint 6.

### Next

Sprint 1: tenancy, auth and roles. Provisioning service and command, TenantMembership and outlet access, permission codes as data, login/logout/reset with tenant-bound sessions, DRF permission classes, manager PIN, TenantAuditEvent, isolation tests ISO-1/5/6, frontend login and permission-aware navigation.
