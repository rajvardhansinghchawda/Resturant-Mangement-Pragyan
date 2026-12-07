# ADR 0004: Business date

- Status: Accepted (new; not in the PRD)
- Date: 2026-12-08
- Build plan: §6.4, edge cases O12, O15, C5, RP1

## Context

Restaurants trade past midnight. An order at 00:40 on Sunday belongs to Saturday's takings. Grouping by calendar date would split one service across two "days", break order-number resets, and make the day-end close impossible to reconcile.

## Decision

- Outlet setting `business_day_cutoff`, default **04:00** local time.
- `business_date = (local_time_in_outlet_tz − cutoff).date()`, computed by one helper in `common/business_date.py`.
- Stored on Order, Invoice, Payment, CreditNote, CashierSession and StockMovement **when the record is created**, and never recalculated.
- Order numbers reset per outlet per business date. Every "daily" report groups by business date, not calendar date.
- Changing the cutoff affects new records only; the settings screen warns about this.
- An order still open past the cutoff keeps its original business date (O12). A cashier session keeps its opening business date and blocks only that date's day-end; payments after the cutoff carry the new date in reports but stay in the session for cash counting (C5).

## Consequences

- Reports never use `created_at::date`. A test asserts the helper around the cutoff, including DST-free Asia/Kolkata and a non-Indian zone.
- Timestamps stay UTC (`timestamptz`). Business date is a separate `date` column, indexed with outlet.
