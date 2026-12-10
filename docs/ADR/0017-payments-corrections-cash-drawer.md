# ADR 0017: Payments, voids, credit notes and the cash drawer

- Status: Accepted
- Date: 2026-12-10
- Build plan: §10.6 (payments), §10.7 (void and credit notes), §10.8 (complimentary), §11 (cashier session); edge cases B2-B4, B8-B10, B13-B15, B21, C1, C3, C5 · PRD §12, §13
- Code: `apps/tenant/billing/` (`cash.py`, `corrections.py`, `money_views.py`, migration `0002_payments_credit_notes_sessions`), `apps/tenant/orders/services.py` (`reopen_if_closed`), `apps/frontend/components/billing/`

## Context

Sprint 4.2 issues a bill (ADR 0016). Sprint 4.3-4.5 takes money for it, takes money back, and accounts for the cash. The build plan fixes the rules a cashier sees. It leaves open the following:
- how the amounts on an invoice stay consistent;
- where a payment's cash goes;
- what can be undone on the day and what needs a credit note;
- how a partial refund splits the tax.

## Decisions

### 1. Four money fields and one formula, enforced by the database

An invoice keeps `amount_paid`, `amount_credited` (the total of its credit notes) and `amount_refunded` (the money paid back on those credit notes), and

```
amount_due = grand_total - amount_paid - amount_credited + amount_refunded
```

Two check constraints hold this formula in Postgres: `billing_due_formula`, and `billing_refund_limits` (refunded ≤ paid, refunded ≤ credited). Code can't drift from it. `cash.apply_amounts` recomputes the status after every change:
- nothing due → PAID;
- money kept (paid − refunded > 0) → PARTIALLY_PAID;
- otherwise → ISSUED;
- VOIDED stays VOIDED.

A credit note with money paid back moves `amount_credited` and `amount_refunded` by the same amount, so the due doesn't change. A credit note without a payout only lowers what is owed.

### 2. A payment goes into a drawer

- Every payment belongs to the **open cashier session of the person taking it**, at the bill's outlet. Without one: `409 session_not_open` (C3). The web app then asks for the opening cash, opens the drawer, and retries with the same Idempotency-Key.
- One request can carry several tenders (split bill).
- Only cash may be more than what is left. The payment is capped at the due, and `tendered` and `change` are recorded (B10). Card, UPI or other above the due → `409 payment_exceeds_due` with `details.amount_due` and `details.index`. Paying a bill that is already paid gets the same answer, so of two cashiers paying in full at once, one wins (B4).
- A method the outlet has switched off → field error `payments[i].method` (B21).
- A `PaymentAllocation` row links a payment to the invoice. Today each payment pays one bill. The table lets a later sprint pay several bills at once without a migration.
- The idempotent decorator makes a double tap record one payment set (B3).

### 3. Undo today, credit note otherwise

| Mistake | Fix | Rules |
| --- | --- | --- |
| A wrong payment, today | **Reverse** it (B8) | Same business date; its drawer still open; no refund already depends on it. The bill's due goes back up. A closed order (a paid takeaway, say) **reopens** to the status it had before it closed (`orders.services.reopen_if_closed`); its table is dropped if someone else has taken it |
| A bill that should not exist, no money on it | **Void** it | Refused once a completed payment or a credit note exists. `then: REBILL` keeps the order open for a new bill (a new number; the voided one stays in the sequence). `then: END` also ends the order: cancel if the kitchen hasn't started, otherwise void it with `food_made` |
| Anything after money was taken | **Credit note** | Below |

The void, reversal and credit-note endpoints need `billing.void`, or `billing.void.request` plus a manager's PIN (ADR 0009). Each is audited with the approver.

### 4. Credit notes are built from what is left of each part of the bill

`corrections.remaining(invoice)` lists **buckets**:
- each line;
- the service charge (with its tax, now stored per component on the invoice; the migration backfills it);
- the round-off.

Each bucket holds what has not yet been credited, per tax component. All three modes take from these buckets:

| Mode | Takes |
| --- | --- |
| FULL | everything left, round-off included |
| LINES | the quantity asked of each line. The whole remaining quantity takes all its remaining value (so paise always add up); less takes a proportional share. The service charge follows in proportion. The round-off goes in only when the last of everything is credited |
| AMOUNT | the same fraction of every bucket. The paise left over from rounding go into the round-off part, so the total is exactly the amount asked |

The consequences:
- Tax is **reversed per component** (CGST, SGST, IGST, cess) at the rates on the bill (B14).
- A credit note can never take more than the bill. Asking for more than a line has left → `409` with `details.refundable_quantity` (B15).
- The number comes from the outlet's CREDIT_NOTE series in the **current** financial year (B13), e.g. `DRVC/2627/00007`.
- `refund_method` names how money goes back. It must be ≤ paid − refunded, and needs the cashier's open drawer, so cash refunds come out of the expected cash. An empty `refund_method` pays nothing back and must be ≤ the due.
- An unpaid bill (ISSUED) is refused with "Void it instead".

`POST invoices/{id}/credit-note-preview` returns the same plan without saving, for the refund screen.

### 5. Complimentary is a 100% discount with its own permission

A complimentary bill sends `complimentary_reason` with the issue request. It is issued as a 100% discount with no service charge: ₹0.00, PAID at once, and it closes its order as a zero bill does (B11). The bill is marked `is_complimentary` with the reason and approver, audited as `billing.invoice_complimentary`, and prints COMPLIMENTARY.

It needs `billing.complimentary` through `authorize()`. Without it, the answer is `approval_required` and a manager types a PIN. The discount limit doesn't apply. Voiding a complimentary bill reopens its order.

### 6. One drawer per person per outlet, counted at close

- A partial unique index allows one OPEN session per (outlet, user) (C1). A second open → `409 invalid_transition` with the open session's id and business date.
- The business date is the outlet's at opening (C5, ADR 0004).
- **Expected cash** = opening + cash payments − cash refunds + pay-ins − pay-outs. Reversed payments don't count. Totals per method are kept for the close report.
- **Close:** the counted cash gives `variance = counted − expected`. If |variance| is above the outlet's `cash_variance_approval` (₹100 by default):
  - a note is required;
  - the closer needs `cash_session.manage` or a manager's PIN (`approve_with_pin`).
- A closed drawer takes no more payments, movements or refunds.
- `cash_session.own` sees and closes only the user's own drawer. `cash_session.manage` sees every drawer at its outlets and can close them.

### 7. Locks

The order is always taken first: order → kitchen tickets → invoice → cashier session → number series. `cash.lock_invoice` locks the order, then the invoice. Payment races serialise on the invoice row, and numbering on the series row (ADR 0012).

## Consequences

- The day-end Z-report (Sprint 6.3) can read the drawers, payments and credit notes as they are. Nothing here is computed only in the frontend.
- A bill paid yesterday can only be corrected by a credit note. This is intended (GST), and the reversal error says so.
- Credit notes against a previous financial year's bill take the current year's number. The original invoice number stays on the note.
- A future "pay several bills at once" needs no schema change. Only `record_payments` would loop over allocations.
