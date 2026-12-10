# ADR 0018: The stock ledger, consumption and stock corrections

- Status: Accepted
- Date: 2026-12-10
- Build plan: §4 Sprint 5, §12 (inventory), edge cases I1-I20 · decisions D3, D4 · PRD Milestone 5
- Code: `apps/tenant/inventory/` (`posting.py`, `consumption.py`, `services.py`, `units.py`, `selectors.py`, `ledger.py`, `tasks.py`, migrations `0001`-`0002`), `apps/tenant/orders/services.py` and `views.py` (the consumption hooks and the stock override), `orders/0002`, `apps/frontend/components/inventory/`

## Context

Sprint 5 makes sales move stock. The build plan fixes the rules: base units, weighted average cost, consumption at PLACED or READY, reversal on cancel, the "food made" void, and the negative-stock policy. These questions were left open:
- how the ledger stays exact when many tills sell the same ingredient at once;
- what a reversal reverses when the recipe has changed since the sale;
- who may let a sale take stock below zero, and under which policy;
- where the approval thresholds are checked.

## Decisions

### 1. One posting function, row locks in ingredient order, two passes

Every stock change goes through `posting.post_movements(Posting, [PostLine])`:

1. Insert any missing `StockBalance` rows (`bulk_create(ignore_conflicts=True)`; I16: an ingredient sold at an outlet where it was never set up starts at 0).
2. Lock the balances with `SELECT … FOR UPDATE ORDER BY ingredient_id`. Every posting locks in the same order, so two tills selling paneer and butter can't deadlock.
3. Pass 1 checks every line: would a BLOCK line go below zero? If any would, nothing is written and the answer is `409 insufficient_stock` listing each short ingredient (`ingredient`, `name`, `available`, `needed`, `unit`).
4. Pass 2 writes one `StockMovement` per line, with `balance_after` and `avg_cost_after`, and saves the new balance.

`StockMovement` is append-only twice over: the Django model refuses updates and deletes, and a Postgres trigger (migration `0002`) refuses them too (I19). A correction is a new movement. `manage.py check_stock_ledger` and the nightly task `inventory.check_ledgers` compare each balance with the sum of its movements.

**Why.** The row lock makes 100 parallel sales of one item land exactly (I1). `tools/concurrency_check.py` proves it against 3 real workers: the balance moves by exactly 100 × the per-plate quantity, and each movement's `balance_after` follows from the one before it.

### 2. Costs: weighted average; outbound at the current average

- Inbound with a cost (opening, receipt, reversal of a sale): `new_avg = (old_qty × old_avg + qty × cost) / (old_qty + qty)`. When the old balance is zero or negative, the new average is simply the cost (I10), so negative stock can't produce a nonsense cost.
- Outbound movements, and adjustments in, are valued at the current average.
- Costs are stored with 6 decimals per base unit (a gram of saffron costs fractions of a paisa); quantities with 3 decimals (I13).
- A receipt line's GST is stored on the line for the accountant. Stock is valued at the rate before GST.

### 3. Consumption: snapshot the trigger, post per line, reverse what was posted

- The order records its trigger when it is placed (`Order.consumption_trigger_snapshot`, PLACED or READY; I5). Changing the outlet setting later never makes an open order post twice or never.
- Each order line remembers whether it has been posted (`OrderItem.stock_posted_at`) and whether it had a recipe (`stock_has_recipe`, for the coverage report).
- The recipe is found as: the variant's recipe, else the item's, else none. Quantity = recipe quantity × unit factor × (1 + wastage %) × line quantity ÷ yield, plus each modifier's recipe (I14, I15).
- **A reversal never reads the recipe.** It reverses what is outstanding on that line in the ledger: its sales minus its earlier reversals, at the cost they went out at. Editing a recipe after a sale therefore changes nothing about the sale (I6). A partial cancel reverses the cancelled share of what is outstanding.
- A void with "food made" on a line that was posted keeps the stock used and re-tags it with an equal pair: `CONSUMPTION_REVERSAL` + `WASTAGE` (reason "void - food made"), both at the original cost and without moving the average (I3). On a line that was never posted (trigger READY), the food was still made, so it is booked straight as `WASTAGE` from the recipe.
- Cancelled before READY under the READY trigger: nothing was posted, so nothing is reversed (I4).

### 4. Negative stock: BLOCK applies to sales the cashier is making now

| Policy (D4) | A sale that goes below zero |
| --- | --- |
| `ALLOW_WITH_ALERT` (default) and `ALLOW` | Goes through. The ingredient shows as NEGATIVE in stock, on the Overview and in the digest |
| `BLOCK` | `409 insufficient_stock`, unless the request carries `allow_negative_stock: true` from someone holding `inventory.adjust.approve`, or with a manager's PIN (`approval`). The override is audited as `inventory.negative_stock_override` |

- BLOCK is applied only where the cashier can act on it: placing an order and sending a KOT under the PLACED trigger. Postings that happen later (READY taps, reversals, food-made re-tags) always go through, because refusing them would leave a ticket stuck in the kitchen or a cancel half done.
- Wastage and adjustments out never take stock below zero, whatever the policy: you can't waste what you don't have.
- No new permission code: letting a sale go negative is a stock correction, so it reuses `inventory.adjust.approve` (Owner, Admin, Manager). The catalog and the role matrix stay as the build plan's table.

### 5. Approval thresholds: estimated in the view, checked again in the service

Wastage and adjustments above `wastage_approval_value` / `adjustment_approval_value` (₹500 each by default, per outlet) need `inventory.wastage.approve` / `inventory.adjust.approve`, or that person's PIN.
- The view estimates the value at the current average cost and asks for the PIN **before** the transaction (the PIN lockout must commit even when the action fails).
- The service re-checks the value of the movement it actually posts. If that is above the limit and nobody approved, it raises `403 approval_required` and everything rolls back.
- A stock count compares the **gross** value of its variances (ins and outs added up, not netted) with the adjustment limit.
- `POST inventory/preview` shows, before saving, what a typed quantity means in base units and rupees and whether it will need approval (I17: "2" typed in kg instead of g).

### 6. Stock counts count against the quantity at posting

A count notes each ingredient's system quantity when it starts. When it is posted, the variance is `counted − system quantity now`, so sales made during the count are not counted as a loss (I12). There is one open count per outlet (partial unique index).

### 7. Alerts are computed, not stored; the digest is sent once a day

- Stock status (NEGATIVE / CRITICAL / LOW / OK) is a database annotation over the balance and the outlet's levels, so it is never stale.
- `inventory.send_low_stock_digests` runs every 15 minutes from Celery Beat. Once an outlet's local time has passed its `low_stock_digest_time` (22:30 by default), it emails the alerts to the outlet's members who hold `reports.inventory`. A `StockDigestLog` row per outlet and day makes it at most once, whatever Beat does.

## Consequences

- Stock is only as good as the recipes. Recipe coverage (`GET inventory/recipe-coverage`) shows which items, and what share of sales, move no stock.
- A sale and its stock post in one transaction, so a POS send now also waits for the ingredient row locks. 100 simultaneous sales of one item completed without errors on a 3-worker server.
- The ledger grows by about one row per ingredient per sold line. Reports read balances, not the ledger, except where they need history.
- Purchase orders, suppliers, vendor invoices, lots and expiry, and transfers between outlets are later phases. The movement table already has `lot_id` and `reference_type`/`reference_id` for them.
