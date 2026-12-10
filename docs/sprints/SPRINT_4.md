# Sprint 4 report: Billing and payments

| | |
| --- | --- |
| Sprint | 4, Billing and payments (build plan §4 Sprint 4, §10, §11 · PRD Milestone 4, part 2) |
| Dates | 2026-12-10 |
| Goal | Bill an order with correct GST, take cash/UPI/card (split allowed), void and refund safely, and close the cash drawer |
| Gate | Playwright e2e of order → KOT → bill → split pay → print passes; numbering, idempotency and tax tests pass |
| Result | **Gate passed locally.** All of 4.1-4.7 is built. The Playwright e2e (order → KOT → bill → split pay → print) passes in Chrome against the dev stack. The numbering, idempotency and payment race checks pass against a 3-worker server, and the tax vectors and the full backend suite pass. Not yet committed or run on GitHub CI |

---

## 1. Why the sprint started with 4.1 only

Every Sprint 4 task except the tax engine works on an **order**: an invoice snapshots an order's lines, a payment settles an invoice, and a void sends an order back. Sprint 3 creates the `Order` and `OrderItem` models. When Sprint 4 started, Sprint 3 was still being written in the same working tree (by another session). Building invoices on a model that is still changing would mean re-doing the work.

The tax engine depends on nothing but numbers, so it went first. It is also the piece with the most risk: a wrong paisa on a bill is a legal problem, and the build plan makes its test vectors release-blocking.

Task 4.2 started once Sprint 3 passed its gate and its session handed the files over.

---

## 2. What was built

### 4.1 Tax engine: `apps/backend/common/tax_engine.py`

One function, `compute_bill(BillInput) -> BillResult`. Pure arithmetic: no database, no request, no clock. Whoever calls it (the invoice service in 4.2, a cart preview, credit notes in 4.4) gives it everything it needs, so the same order always gives the same bill.

**Input**

| Type | Holds |
| --- | --- |
| `LineInput` | `key` (the caller's line id), `qty`, `unit_price` (variant and modifiers already added), `rates`, optional line `discount` |
| `Rates` | CGST / SGST / IGST / cess as percentages, e.g. `Rates.of(cgst="2.5", sgst="2.5", igst="5")`. `Rates.from_row(tax_rate)` reads a `restaurant.TaxRate` row |
| `Discount` | `Discount.percent(10)` or `Discount.flat("50.00")` |
| `ServiceCharge` | `pct` and the `rates` it is taxed at |
| `BillInput` | the lines, an optional order discount, `prices_include_tax`, `composition`, `inter_state`, `service_charge`, `rounding` (`NONE` / `0.50` / `1.00`) |

**Output**

`BillResult` holds, for each line, the gross, the line discount, the line's share of the order discount, the taxable value, each tax component and the line total. For the bill it holds the subtotal, the discount totals, the taxable total, the service charge and its tax, `total_before_round`, `round_off`, `grand_total`, the bill type (`TAX_INVOICE` / `BILL_OF_SUPPLY`), and a **tax summary per component and rate** ("CGST @ 2.5% on ₹648.00 = ₹16.20") for the bill footer (§10.9).

**The calculation, in order** (build plan §10.3)

1. `gross = unit_price x qty`, rounded to paise.
2. The line discount comes off. Then the order discount is **shared across lines in proportion** to what is left of each line. Each share is rounded; the leftover paisa goes to the **largest line, first on a tie**.
3. Tax per line:
   - Prices **exclude** tax: each component = `taxable x rate`.
   - Prices **include** tax: each component = `amount x rate / (1 + total rate)`, and taxable = amount minus the components. The line then totals exactly the menu price. This is ADR 0005, a change from the PRD, still waiting for the accountant (decision D6).
   - Intra-state → CGST + SGST (+ cess). Inter-state → IGST (+ cess). Rates of 0 produce no tax row.
   - A **composition** dealer charges no GST: no tax rows, and the bill becomes a "Bill of Supply".
4. Service charge = `pct x total taxable`, taxed on top with its own rates (untaxed for composition).
5. `total_before_round` = taxable + tax + service charge + its tax.
6. Round-off half-up to the outlet setting; `round_off` may be negative.

**What it refuses** (400 `validation_error`, with the field named, e.g. `lines[0].discount`): no lines (B19), quantity of zero or less, a negative price, a percentage outside 0-100, a negative discount, a flat discount with fractions of a paisa, and any discount bigger than what it applies to (V10). Floats are refused outright (`TypeError`), as everywhere in the money code.

**What it does not decide.** Who may give a discount, which tax rate is in force today, whether the sale is inter-state, and whether a bill is complimentary are decided by the caller (the invoice service), not by the engine. The engine only does the arithmetic.

### 4.2 Invoice issue, numbering under lock, bill print

Decisions in [ADR 0016](../ADR/0016-billing-issue.md) (billing) and [ADR 0012](../ADR/0012-invoice-numbering.md) (the number format).

**Invoice numbers: the owner's decision applied.** The PRD format `DRV/2026-27/000123` (18 characters) breaks GST Rule 46, which allows 16 characters. The owner chose **`DRV/2627/00123`** (14 characters), with credit notes as `DRVC/2627/00007`.
- `common/numbering.py` (`format_number`, `short_fy`, `default_prefixes`) now builds numbers in that shape.
- Prefixes are at most 5 characters and unique within a financial year across all outlets.
- A series stops at 99,999 numbers a year, so the longest number (`AAAAA/2627/99999`) is exactly 16 characters.
- Migration `restaurant 0003` shortened the existing prefixes; Desi Rasoi is now `DRV` / `DRVC`. No invoice had been issued.
- The accountant still confirms the format at go-live (D2).

**Backend: `apps/tenant/billing/` (new app)**

| Piece | What it does |
| --- | --- |
| `Invoice`, `InvoiceLine`, `InvoiceTax` | A full snapshot of the bill. `invoice_no` is unique; there is one live invoice per order (partial unique index); `amount_due` stays between 0 and `grand_total` (check constraints) |
| `services.plan_bill` / `preview` | Works the bill out from the order with the tax set-up, rates, rounding and service charge in force now. Refuses drafts, finished orders, empty orders and unsent lines |
| `services.issue_invoice` | One transaction: lock the order, re-plan, re-check the discount limit, take the number, save. A ₹0.00 bill is PAID at once and closes its order when it is served (B11) |
| `services.print_invoice` | Counts prints. From the second print the slip says DUPLICATE and `billing.invoice_reprinted` is audited |
| Discount limits | Cashier 10%, manager 30% (outlet settings), owner and admin unlimited. Above the limit, a manager's PIN via the new `approvals.approve_with_pin`. The approver's own limit must cover the discount |
| Orders (O11) | Once billed, items, KOTs, cancel and void answer `409 invoice_already_issued`. Tables show `BILL_PRINTED` while the bill is unpaid. A paid order closes when served (dine-in) or ready (takeaway, delivery) |
| Audit | `billing.invoice_issued`, `billing.discount_applied` (with reason and approver), `billing.invoice_reprinted` |
| API | `POST /orders/{id}/bill-preview`, `POST /orders/{id}/invoice` (idempotent), `GET /invoices/`, `GET /invoices/{id}/`, `POST /invoices/{id}/print` (all `billing.settle`) |

**Frontend**

| Piece | What it does |
| --- | --- |
| `components/billing/BillDialog.tsx` | "Bill" on an order in Orders. Shows the server's preview (recalculated 300 ms after the cashier stops typing), discount type, value and reason, the service-charge switch where removable, and the manager-PIN fields when the discount is above the limit. "Generate bill · ₹624.00" carries one Idempotency-Key for the life of the panel |
| `components/billing/BillSlip.tsx` | The printed bill at 58 mm, 80 mm or A4 (chosen per device, kept in the browser). Seller details, Tax Invoice or Bill of Supply, lines (HSN on A4), discount, service charge, taxable value, tax per component and rate, round-off, total, DUPLICATE and VOID markers, footer |
| `components/orders/OrdersQueue.tsx` | Billed orders show the bill number and status, a Print bill button, and hide the item edits, cancel and void that the server would refuse |
| `lib/billing/api.ts` | Typed calls (from the regenerated OpenAPI types), status labels, helpers |

### 4.3-4.5 Payments, voids, credit notes, complimentary bills, the cash drawer

Decisions in [ADR 0017](../ADR/0017-payments-corrections-cash-drawer.md). Migration `billing/0002_payments_credit_notes_sessions` adds the tables. It also stores the service charge's tax per component on each invoice (backfilled), so a partial refund can reverse it exactly.

**Backend** (`apps/tenant/billing/`)

| Piece | What it does |
| --- | --- |
| Money on the invoice | `amount_paid`, `amount_credited`, `amount_refunded`, and `amount_due = grand_total − paid − credited + refunded`, held by two database check constraints. `cash.apply_amounts` sets ISSUED / PARTIALLY_PAID / PAID after each change |
| `cash.record_payments` (4.3) | Locks order then invoice. One or more tenders (split). Cash over the due is capped and the change recorded (B10). Card/UPI over the due → `payment_exceeds_due` (B4). Disabled method → field error (B21). Every payment goes into the cashier's open drawer, or `409 session_not_open` (C3). A paid order closes when served or ready |
| `cash.reverse_payment` (B8) | Same business date, drawer still open, `billing.void` or a PIN. Reopens a closed order (`orders.services.reopen_if_closed`) |
| `corrections.void_invoice` (4.4) | Only with no money and no credit notes. `REBILL` keeps the order for a new bill; `END` cancels or voids it (`food_made`) |
| `corrections.issue_credit_note` (4.4) | FULL / LINES / AMOUNT. Each is built from what is left of every line, the service charge and the round-off, with tax reversed per component (B14). It never takes more than the bill (B15). The number comes from the current financial year's CREDIT_NOTE series (B13), e.g. `MAINC/2627/00001`. It pays back by a method (needs the drawer) or lowers the due ("no money back"). Preview endpoint; DUPLICATE on reprint |
| Complimentary (§10.8) | `complimentary_reason` on the issue request: a 100% discount without service charge, `billing.complimentary` or a PIN, `is_complimentary` with reason and approver, audited, COMPLIMENTARY on the slip |
| `cash.open_session` / `close_session` (4.5) | One open drawer per person per outlet (C1, partial unique index). Business date at opening (C5). Expected cash = opening + cash payments − cash refunds + pay-ins − pay-outs, plus totals per method. A variance over `cash_variance_approval` (₹100) needs a note and `cash_session.manage` or a PIN. A closed drawer takes nothing more |
| API (`money_views.py`) | 14 routes: payments, reverse, void, credit-note preview/issue/list/detail/print, cash sessions list/open/current/detail/movements/close. All writes are idempotent. Every route is in the role matrix |
| Audit | `billing.payment_recorded`, `payment_reversed`, `invoice_voided`, `credit_note_issued`, `credit_note_reprinted`, `invoice_complimentary`, `cash.session_opened`, `session_closed`, `cash.movement` |

### 4.6 Frontend

| Piece | What it does |
| --- | --- |
| `components/billing/PaymentForm.tsx` | Method buttons from the outlet's enabled methods. Amount, and cash handed over with a large change preview. "Split: add a payment" starts the next row at what is left. Warns on a non-cash overpay and on a large bill. On `session_not_open` it asks for the opening cash, opens the drawer and retries with the same Idempotency-Key. After payment: "Give back ₹X". `PaymentDialog` wraps it for any bill |
| `BillDialog.tsx` | A Complimentary switch (reason; the PIN fields when the user lacks `billing.complimentary`). After issue, the "Take payment" step follows in the same panel |
| `OrdersQueue.tsx` | "Take payment · ₹X" on a billed order with money due |
| `BillsHistory.tsx` · `/bills` | Bills by outlet, business date, status and number. The detail shows lines, money, payments (Reverse) and credit notes (Print), and offers Take payment, Reprint (DUPLICATE), Refund and Void |
| `Corrections.tsx` | Void (reason, "end the order too", food made), Reverse payment, and Refund. Refund offers Everything / Some items / An amount, money back by a method or none, a live preview of parts, GST reversed and total, and a reason. The PIN fields appear up front without `billing.void`, or when the server asks |
| `CreditNoteSlip.tsx` | The credit note print view and its print button |
| `CashDrawer.tsx` · `/cash` | Your drawer: open with a float; totals (expected cash, per method); pay in / pay out; close with the count. The difference shows live (red when short). A note and a PIN are asked for past the limit. Managers also see everyone's open drawers and can close them |
| `BillSlip.tsx` | COMPLIMENTARY marker, "Paid by …" lines with cash handed over and change, refunds |
| `lib/nav.ts` | Bills (`billing.settle`) and Cash drawer (`cash_session.own` / `.manage`) |

### 4.7 Races and the end-to-end test

- `tools/concurrency_check.py` now places and bills **50** orders at once by default (B2), and has two payment checks:
  - the same payment sent five times with one key (B3);
  - two cashiers taking one bill with different keys (B4).
  It opens a drawer for the run if the owner has none and closes it again. It reverses its payments and voids its paid bills afterwards.
- `apps/frontend/e2e/checkout.spec.ts` with `playwright.config.ts` (`pnpm e2e`). It uses the installed Google Chrome, so no browser download is needed. It signs in as the owner and runs the whole flow:
  - order a Masala Dosa as a takeaway in the POS and send it to the kitchen;
  - find its KOT in Orders, then bill it;
  - pay ₹100 in cash from ₹500 (change ₹400) plus the rest by UPI with a reference, opening the drawer inline if needed;
  - print. The test checks that the slip shows the bill number and both payments, and that `window.print()` ran once.

---

## 3. The tests

### 4.1 tests: `apps/backend/tests/tax_vectors/test_vectors.py`

328 tests, all passing.

| Test | What it proves |
| --- | --- |
| V1 | Exclusive tax, 10% order discount, round to ₹1: 680.40 → **680.00**, round-off −0.40; tax summary rows |
| V2 | ₹105 incl. 5% → 2.50 + 2.50 + 100.00 = **105.00** |
| V3 | ₹99 incl. 5% → 2.36 + 2.36 + 94.28 = **99.00** (the PRD method gives 99.01) |
| V4 | ₹50 off 3 × ₹100 → shares **16.66, 16.67, 16.67**; and a second case where the leftover goes to the largest line, not the first |
| V5 | Inter-state → IGST 10.00, total 210.00 |
| V6 | Composition → Bill of Supply, no tax, 648.00 |
| V7 | Service charge 32.40 + its tax 1.62 → 714.42 → **714.00**; untaxed under composition |
| V8 | 100% discount → everything 0.00, no round-off |
| V9 | 0.500 × ₹360 → 180.00 + 4.50 + 4.50 = 189.00 |
| V10 | Six ways a discount can be too big or malformed are rejected, each naming the field |
| B11 | A ₹0.40 bill rounds to 0.00 |
| B19 | An empty bill is rejected |
| B20 | Tax-inclusive price plus a discount: tax is taken out of the discounted price (two cases; this was the "vector to add" in §10.4) |
| Extra | Rounding settings; mixed 5%/18% rates plus cess summarised per rate; 0% lines; bad quantity and price; floats refused |
| Invariants × 300 | Random bills (1-8 lines, mixed rates, fractional quantities, line and order discounts, inclusive/exclusive, composition, inter-state, service charge, every rounding). For each one: no negative amount, everything in whole paise, the order discount totals exactly, tax-inclusive lines total exactly the discounted price, the totals add up, round-off is at most 50 paise, and the tax summary equals the tax total |

**Do the tests catch real mistakes?** Two deliberate bugs were planted in a copy of the engine and the suite was run against each:

- using the PRD's inclusive-tax method → 91 tests fail;
- giving the leftover paisa to the *last* largest line instead of the first → V4 fails.

### 4.2 tests

| Suite | Result |
| --- | --- |
| `tests/test_billing.py` | 26 tests, all passing. A hand-worked bill (660 − 10% → 624.00, round-off +0.30); consecutive numbers; double tap gives one invoice (B1); drafts and unsent items refused; the order frozen after billing (O11); BILL_PRINTED; the rate in force at issue (B5); composition; tax-inclusive prices; service charge added, taxed and removed; rounding off; discount approvals (PIN needed, wrong PIN, flat discount as a percentage, a manager above their own limit, owner unlimited, a reason always); zero bills closing (dine-in when served, takeaway when ready); a full series rolls back; prefix clash; snapshot never changes; DUPLICATE reprint; list filters; other outlet and tenant isolation; unknown ids; finished orders |
| `tests/test_role_matrix.py` | The 5 new routes for all seven roles (564 tests in the file) |
| `tests/test_setup_rules.py`, `test_restaurant_setup.py`, `test_menu.py` | Updated for the new format; the longest number is 16 characters |
| Full backend suite (container) | **1258 passed** |
| ruff check, ruff format, mypy (152 files), `makemigrations --check`, OpenAPI `--fail-on-warn` and no diff | Clean |
| Frontend: `pnpm lint`, `typecheck`, `test`, `build` | Clean; **108 tests** in 21 files, including `BillDialog.test.tsx` (preview totals, issue, PIN step and same key on retry, an order that can't be billed), `BillSlip.test.tsx` and `lib/billing/api.test.ts` |

**Real parallel requests.** `tools/concurrency_check.py` gained two checks. It was run against a 3-worker server (`--serve 3`):

```
ok    20 parallel places: statuses [200], numbers 159..178
ok    same key placed 5x at once: statuses [200, 409, 409, 409, 409], order numbers [179], KOTs 1
ok    two READY taps at once: statuses [200, 409]
ok    two opens of table T1: statuses [201, 409]
ok    20 parallel bills: statuses [201], numbers ['DRV/2627'] 22..41
ok    two bills of one order at once: statuses [201, 409], bills 1
ok    zero bills close when ready: open: none
```

The first run found a real problem. The second of two cashiers billing the same order got "this order is closed", because the first bill was ₹0.00 and had closed the order. `check_billable` now looks for a live bill before it checks the status, so the answer is `invoice_already_issued` with the bill number. A regression test was added. The billed orders get a 100% discount so they can close (a billed order can't be cancelled until 4.4), which uses 21 invoice numbers per run: point it only at a development tenant.

### 4.3-4.7 tests

| Suite | Result |
| --- | --- |
| `tests/test_payments.py` | 14 tests. Payment needs a drawer (C3); split with change; partial payment; only cash may exceed the due; idempotent retry (B3); disabled method (B21); reverse with PIN reopens the order (B8); same-day reversal only; one drawer per person per outlet (C1); the §11 example (expected ₹1,120); a variance of −₹150 needs a note and a manager; a closed drawer takes no money; drawer privacy and scoping; business date across the cutoff (C5) |
| `tests/test_refunds.py` | 12 tests. Complimentary with approval; void and rebill (new number); void and end (cancel, or void with food made); void refused once money exists; voiding a complimentary bill reopens the order; full cash refund (number `MAINC/2627/…`, tax reversed); by line (236.26 + 387.74 = 624.00, then 409 with `refundable_quantity`, B15); an amount spread over the bill (₹100.00, tax 4.78, round-off −0.01); credit without payout lowers the due; an unpaid bill must be voided instead; list and DUPLICATE print; a seeded random walk of payments, reversals and credit notes that checks `amount_due` after every step |
| `tests/test_role_matrix.py` | The 14 new routes for all seven roles (662 tests in the file) |
| `tests/test_payments.py`, `test_refunds.py`, `test_billing.py`, `test_role_matrix.py` together | `714 passed in 112.16s` |
| Full backend suite (container) | **`1382 passed in 224.09s`** |
| ruff check, ruff format, mypy (157 files), `makemigrations --check`, OpenAPI `--fail-on-warn` and no diff | Clean |
| Frontend `pnpm lint`, `typecheck`, `test`, `build` | Clean. **122 tests** in 24 files, new: `PaymentForm.test.tsx` (split and change; drawer opened and retried with the same key; non-cash overpay blocked), `Corrections.test.tsx` (refund by line with preview and PIN; void), `CashDrawer.test.tsx` (variance helpers; a matching close; −₹150 needs a note and PIN; a manager needs no PIN), a complimentary test and the payment step in `BillDialog.test.tsx`, payment helpers in `lib/billing/api.test.ts`, the cashier in `nav.test.ts`. The build lists `/bills` and `/cash` |
| Stack smoke (`scripts/smoke.sh`) | all checks ok |

**The gate.**

`pnpm e2e` (Playwright 1.65, Google Chrome, against the dev stack at `http://desirasoi.localhost`). It ran twice: the first run opened the owner's drawer inline, the second found it already open.

```
Running 1 test using 1 worker
  ok 1 e2e\checkout.spec.ts:36:1 › order -> KOT -> bill -> split pay -> print (5.7s)
  1 passed (7.1s)
```

`tools/concurrency_check.py --serve 3` (3 workers × 4 threads):

```
ok    50 parallel places: statuses [200], numbers 4..53
ok    same key placed 5x at once: statuses [200, 409, 409, 409, 409], order numbers [54], KOTs 1
ok    two READY taps at once: statuses [200, 409]
ok    two opens of table T1: statuses [201, 409]
ok    50 parallel bills: statuses [201], numbers ['DRV/2627'] 44..93
ok    two bills of one order at once: statuses [201, 409], bills 1
ok    same payment sent 5x at once: statuses [201, 409, 409, 409, 409], payments 1, bill PAID, change ['1706.00']
ok    two cashiers take one bill at once: statuses [201, 409], payments 1, bill PAID
ok    zero bills close when ready: open: none
```

The tax vectors (328) are part of the full suite.

### Deviations in 4.3-4.7

| Plan | Built | Why |
| --- | --- | --- |
| Payment allocation across bills | A `PaymentAllocation` table, but each payment pays one bill | Nothing in Phase 1 pays several bills at once; the table makes it possible later without a migration |
| Refund any payment | Reverse only today's payments into an open drawer; credit notes otherwise | GST: a bill from a closed day is corrected by a credit note, not by editing it (ADR 0017 §3) |
| Void any bill | Only before money or credit notes | Money taken must leave a trail: reverse it first, or refund with a credit note |
| E2E in CI | Run locally against the dev stack | CI has no running stack yet. The test uses the installed Chrome, so it needs no browser download |
| Separate refund permission | `billing.void` covers reversal, void and credit notes | The catalog (build plan §3) has one code, "Void an invoice or refund it" |

### Deviations in 4.2

| Plan | Built | Why |
| --- | --- | --- |
| PRD number format `DRV/2026-27/000123` | `DRV/2627/00123`, prefix ≤ 5 | GST Rule 46 allows 16 characters; the owner chose the format (ADR 0012) |
| A discount-approval permission to request | `approve_with_pin()` gives `approval_required` to anyone billing | The catalog has no `.request` for discounts, and `authorize()` would answer `permission_denied` (ADR 0016 §3) |
| `inter_state` from place of supply | Always intra-state | Dine-in and takeaway are supplied at the outlet; inter-state delivery waits for delivery addresses |
| Bill print through a print agent | Browser print with a per-device paper size | The print agent is a later phase, as for KOTs |

---

## 4. How to run the tests

The normal way, inside the backend container:

```bash
docker compose exec -T backend pytest tests/tax_vectors tests/test_billing.py -q
docker compose exec -T backend pytest tests/test_payments.py tests/test_refunds.py -q
docker compose exec -T backend python tools/concurrency_check.py --serve 3 --password "$SMOKE_PASSWORD"
cd apps/frontend && pnpm lint && pnpm typecheck && pnpm test && pnpm build
cd apps/frontend && E2E_PASSWORD="$SMOKE_PASSWORD" pnpm e2e     # needs the stack, the seed and Google Chrome
```

**How 4.1 was first run.** Docker Desktop's engine was returning 500 errors, so the container wasn't available. The engine and its tests need only Django, DRF and pytest, so they were run in a throwaway virtualenv outside the repo: host Python 3.14 with the project's pinned `django`, `djangorestframework`, `pytest` and `ruff`, a minimal settings module, and `--noconftest`, which skips the tenant fixtures that need Postgres. ruff `check` and `format --check` are clean with the project's config. mypy (pure-Python build, because Application Control blocks the compiled one) passes with the project's strict flags; the Django plugin was left out, which is safe because the engine touches no models. Once Docker was back, the full suite ran in the container during 4.2: 1258 passed.

---

## 5. What is done and what is left

| Task | Status |
| --- | --- |
| 4.1 Tax engine + vectors | **Done** |
| 4.2 Invoice issue, numbering under lock, bill print | **Done** |
| 4.3 Payments (split, cash change, references, partial, allocation) | **Done** |
| 4.4 Complimentary, void, credit notes (full and partial) with approval | **Done** |
| 4.5 Cashier session: open, pay in/out, close with expected vs counted | **Done** |
| 4.6 Frontend: bill screen, payment, history, reprint, void/refund, cash close | **Done** |
| 4.7 Numbering, idempotency, payment races, tax vectors, Playwright e2e | **Done**; the e2e runs locally, not in CI yet |

Left for later:
- The day-end Z-report and the business-day close are Sprint 6.3. The drawers and their totals are ready for it.
- The e2e needs a CI job that starts the stack.
- Every run of `tools/concurrency_check.py` adds 51 zero bills and 2 voided bills to the dev tenant, and every `pnpm e2e` adds one paid takeaway order.

Open decisions that need the owner or accountant: **D5** (service charge: off by default), **D6** (inclusive-tax rounding, ADR 0005), and the accountant's sign-off on the invoice number format (`DRV/2627/00123`, ADR 0012, go-live item D2).
