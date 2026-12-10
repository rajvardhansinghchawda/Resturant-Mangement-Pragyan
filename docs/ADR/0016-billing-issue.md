# ADR 0016: Issuing a bill: snapshot, discount approval, and what billing does to the order

- Status: Accepted
- Date: 2026-12-10
- Build plan: §10.2 (invoice issue), §10.3 (calculation), §10.5 (discounts), §10.9 (bill print), §9.4 (closing), edge cases B1, B5, B11, O11 · PRD §12
- Code: `apps/tenant/billing/` (`models.py`, `services.py`, `views.py`), `apps/tenant/access/approvals.py` (`approve_with_pin`), `apps/tenant/orders/services.py` (`close_if_settled`, `_ensure_not_billed`), `apps/frontend/components/billing/`

## Context

Sprint 4.2 turns an order into a GST invoice. The build plan fixes the transaction (§10.2) and the arithmetic (§10.3, `common/tax_engine.py`). Writing the code raised questions it leaves open: what an invoice keeps from the order, how a discount above the cashier's limit is approved when the permission catalog has no request permission for it, what billing does to the order and table, and when a paid order closes.

## Decisions

### 1. One transaction, and the invoice is a snapshot

`issue_invoice` does all of this in one transaction:

1. lock the order;
2. work out the bill with the rates in force **now** (B5);
3. take the next number under the series lock (ADR 0012);
4. save the invoice, its lines and its tax rows.

The lock order is the same everywhere: order, then kitchen tickets, then invoice, then invoice series.

The invoice **copies** everything it prints:
- the seller (legal name, GSTIN, address, FSSAI);
- the outlet name, order number, table, guests, customer and cashier;
- each line's name, HSN, quantity, price and per-component tax rate and amount;
- the totals and the footer text.

A later menu, price, rate or profile change never alters an issued bill. Reprints read only the invoice. A test renames the item, changes its price, the legal name and the GST rates after issue, and checks that the bill reads back unchanged.

### 2. Who can bill what

- Any order from PLACED to SERVED can be billed. A bill may come before the food (D8).
- These cases are refused:
  - a draft;
  - a finished order;
  - an order with no active lines;
  - an order with lines not yet sent to the kitchen: the cashier sends or removes them first, so the kitchen never misses a billed item.
- **One live bill per order:** a partial unique index on `Invoice(order)` where status is not VOIDED. A second issue gets `409 invoice_already_issued` with the bill's number.
  - This check comes **before** the order-status check. A zero bill closes its order at once, and the second of two cashiers who tapped together should hear "already billed", not "closed".
- Issue carries an `Idempotency-Key` (ADR 0014). A double tap or a retry returns the same invoice and number (B1). Two cashiers with different keys get one 201 and one 409. Both cases are tested with real parallel requests in `tools/concurrency_check.py`.
- Place of supply is the outlet's state, and `inter_state` is always false. Dine-in and takeaway are supplied where the restaurant is. Delivery to another state comes later, with delivery addresses.

### 3. Discount limits and `approve_with_pin`

The order discount is checked as a percentage of the bill after line discounts. A flat ₹100 on ₹660 is 15.15%. The limits by role:

| Who gives it | Limit without approval |
| --- | --- |
| Owner, Admin | none |
| Manager | `OutletSettings.manager_discount_limit_pct` (30) |
| Everyone else | `OutletSettings.cashier_discount_limit_pct` (10) |

Above the limit, a manager approves with their PIN on the cashier's device. The catalog has `billing.discount.above_limit` for the approver, but no `.request` permission for the cashier. ADR 0009's `authorize()` would answer `permission_denied`, and the POS would show a dead end.

So `approvals.approve_with_pin()` does the PIN step on its own: no approval in the request → `403 approval_required` (with the discount and the limit in `details`); an approval → the same approver checks and PIN lockout as `authorize()`.

- The approver must hold `billing.discount.above_limit` at the outlet, and **their own** limit must cover the discount. A manager can't approve 40% when their limit is 30% (`approval_required`, `reason: approver_limit`); the owner can.
- As in ADR 0009, the PIN is checked in the view **before** the service transaction, so a wrong PIN counts towards the lockout even though the issue fails. The view passes the approved limit into the service. The service re-checks the discount against the order **under the lock**. If the order changed in between, the discount may now be above what was approved; the service then refuses rather than issues.
- Every discount needs a reason. `billing.discount_applied` is audited with the percentage, the amount, the reason and the approver.

### 4. Service charge

The service charge follows the outlet settings (D5: off by default). A guest may ask to remove it (`remove_service_charge`) only where `service_charge_removable` is on; otherwise the request is refused with a field error. The charge needs a tax category unless the restaurant is a composition dealer, and the bill says so rather than issue an untaxed charge.

### 5. What billing does to the order (edge case O11)

- **Once a live bill exists, the order's items are frozen.** These answer `409 invoice_already_issued` ("Void the bill to change the order"):
  - adding, changing or cancelling lines;
  - sending a KOT;
  - cancelling or voiding the order.

  Hold, resume and moving the table still work, because they don't change what was billed. Voiding the bill comes in Sprint 4.4 and unfreezes the order.
- **Table state BILL_PRINTED** is worked out, like FREE and OCCUPIED (ADR 0015 §9): a table shows it while its open order has an unpaid live bill.
- **Closing (§9.4):** a paid order closes when it is SERVED (dine-in), or when it is READY or SERVED (takeaway and delivery). `orders.services.close_if_settled` runs in two places:
  - when the bill becomes paid: a ₹0.00 bill is PAID at issue (B11), and payments arrive in 4.3;
  - when the order reaches READY or SERVED.

  The table is free once the order closes.

### 6. Printing

- `POST /invoices/{id}/print` returns the invoice for the browser to print and counts the print. It is a POST because it changes state, like KOT print (ADR 0015).
- From the second print onwards, the slip says DUPLICATE and `billing.invoice_reprinted` is audited.
- Paper size (58 mm, 80 mm, A4) is a per-device choice kept in the browser. Printing to a thermal printer goes through the browser's print dialog until the print agent (later phase).
- An A4 bill adds HSN codes. Every size shows:
  - the tax summary per component and rate ("CGST @ 2.5%");
  - "Tax Invoice" or "Bill of Supply";
  - the place of supply.

## API

| Method and path | Permission | What it does |
| --- | --- | --- |
| `POST /orders/{id}/bill-preview` | `billing.settle` | The bill as it would be issued now, with the discount and service-charge choice. Includes `needs_approval`, `discount_limit_pct`, `service_charge_removable`. Changes nothing |
| `POST /orders/{id}/invoice` | `billing.settle` | Issue. Idempotent. Body: `discount`, `remove_service_charge`, `device_id`, `approval` |
| `GET /invoices/` | `billing.settle` | List; filter by `outlet`, `business_date`, `status`, `order`, `search` (part of the number) |
| `GET /invoices/{id}/` | `billing.settle` | One invoice, with lines and tax rows |
| `POST /invoices/{id}/print` | `billing.settle` | Print data, `duplicate` true from the second print |

Every route is in the role matrix (`tests/test_role_matrix.py`) for all seven roles.

## Consequences

- An issued bill can't drift from what the guest was shown, and the number is never reused (ADR 0012).
- A cashier can't give a big discount alone, and every discount leaves an audit trail with a reason.
- An order can't change after billing without voiding the bill. Voiding (with a credit note when paid) is Sprint 4.4.
- Tests: `tests/test_billing.py` (26 cases), `tests/test_role_matrix.py`, `tools/concurrency_check.py` (checks 5 and 6), the tax vectors (`tests/tax_vectors/`), and frontend `components/billing/*.test.tsx` and `lib/billing/api.test.ts`.
