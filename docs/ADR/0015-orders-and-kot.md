# ADR 0015: Orders and KOTs: derived READY, tickets per station, and the API shape

- Status: Accepted
- Date: 2026-12-10
- Build plan: §9 (orders and KOT), §9.4 (state machine), §9.5 (KOT), §9.7 (tables), §9.8 (API), §4 Sprint 3
- Code: `apps/tenant/orders/` (`models.py`, `services.py`, `views.py`, `guards.py`), `apps/frontend/components/{pos,orders,kitchen}/`

## Context

The build plan fixes the order states and transitions (§9.4), the KOT rules (§9.5) and a list of endpoints (§9.8). Writing the code raised questions the plan leaves open. This ADR records the answers and the few places where the API differs from the plan's sketch.

## Decisions

### 1. READY is worked out from the tickets

- An order is READY when every **live** kitchen ticket is READY or DONE. A live ticket is a NEW-kind ticket with at least one active line.
- The order moves PLACED/ACCEPTED → PREPARING when any ticket is started or marked ready. It moves to READY when the last ticket is ready. `services.refresh_ready` does this inside the same transaction as the ticket change.
- There is no "mark order ready" button that could disagree with the screen.
- A ticket whose lines were all cancelled is not waited for.
- Kitchen status changes don't bump the order's `version`. Otherwise a cook tapping "Start" would make the waiter's next edit fail as stale.

### 2. Outlets without a kitchen screen (edge case O17)

When `OutletSettings.kitchen_display_enabled` is off, the kitchen works from paper KOTs and nobody taps tickets. In that mode:
- `POST /orders/{id}/transition {"to": "READY"}` is allowed from PLACED, ACCEPTED or PREPARING.
- SERVED may be set straight from those states.
- The order's tickets are closed along with it (READY, or DONE when served).

### 3. Adding items after READY or SERVED

A new KOT sends the order back to PREPARING; the move is recorded as a system move with reason "new items". `served_at` keeps the **first** serve; `preparing_at` and `ready_at` show the latest round.

### 4. One ticket per station per send; KOT numbers per order

- Every send (place, or a later "send KOT") makes one NEW ticket per station for the lines not sent yet.
- Cancelling sent lines makes one CANCEL ticket per station. A void does the same, but only for stations still cooking.
- `kot_no` counts 1, 2, 3… within the order. Order numbers count per outlet per business date, from `OrderNumberSequence`, which is locked with `SELECT … FOR UPDATE`.
- A line's station is its outlet's station for the item, else the outlet's default station (ADR 0011). If the outlet has no active station, the order can't be sent and says so.

### 5. Sent lines are never edited

- A line that reached the kitchen can't change quantity or be removed through `items/`. Cancelling it, or part of it, goes through `POST /orders/{id}/items/{item_id}/cancel`.
- A partial cancel splits the line: 3 naan with 1 cancelled becomes an active line of 2 plus a cancelled line of 1 (`split_from` points back). The kitchen gets a CANCEL slip for 1 (O18).
- If every line ends up cancelled, the order becomes CANCELLED before cooking or VOIDED after (O10).

### 6. Cancel or void, and who approves

- **Cancel** applies to DRAFT, PLACED and ACCEPTED orders:
  - a draft by its creator, or by a holder of `orders.cancel_after_kot`;
  - a placed order by a manager, or by front staff holding `orders.cancel_before_kot` within `cashier_cancel_window_min` of placing;
  - anyone else with a manager's PIN.
- **Void** applies to PREPARING, READY and SERVED orders. It needs `orders.cancel_after_kot`, or the request permission plus a PIN, and records "was the food made?" (`food_made`) for wastage in Sprint 5.
- Approval runs in the view (`authorize`) **before** the service transaction, so a wrong PIN counts towards the lockout even though the action fails (ADR 0009). The cancel service is told the status the view saw. If the order changed in between, the answer is `409 concurrent_update`, so a check made against one state can't apply to another.

### 7. Version rules

- Editing a **draft** requires the `version` the client loaded (two devices on one draft: the second gets 409, O2). For a placed order, `version` is optional and checked if sent.
- `PATCH` always requires it.
- The order type can change only while the order is a draft. Changing to takeaway or delivery frees the table.

### 8. Business date and order number

- `business_date` is set when the order is created, using the outlet's cutoff (ADR 0004).
- `order_no` is assigned when it is **placed**, so abandoned drafts don't leave gaps in the numbers staff see.

### 9. Tables

- A table's state (FREE, OCCUPIED, and BILL_PRINTED from Sprint 4) is **worked out** from open orders, never stored.
- A partial unique index allows one open order per table. Two waiters opening the same free table at once: one gets the order, the other gets `409 invalid_transition` with `existing_order`, so the POS can offer to open it (O1).
- The table guard (S5) counts every open order. The outlet guard (S6) ignores drafts, so a forgotten empty draft doesn't block closing an outlet.

### 10. API differences from the §9.8 sketch

| Plan | Built | Why |
| --- | --- | --- |
| Item changes and cancels through `POST /orders/{id}/items` | `POST /orders/{id}/items/` adds, changes or removes **unsent** lines; `POST /orders/{id}/items/{item_id}/cancel` cancels a sent line | Cancelling needs a reason, `food_made`, maybe a PIN and an idempotency key. Removing an unsent line needs none of these |
| `GET /kitchen/tickets/{id}/print` | `POST /kitchen/tickets/{id}/print` | It changes state: it counts prints, and a second print is audited as `kot.reprinted` and says REPRINT |
| `GET /tables/status` | `GET /floor/?outlet=` | One document per outlet: areas, tables, state and the open order. It is what the POS draws; the plain table list already lives at `/tables/` |
| Order status buttons | `POST /orders/{id}/transition {"to": …}` for ACCEPTED, PREPARING, SERVED (and READY at outlets without a kitchen screen) | One endpoint whose permission depends on the target: kitchen moves need `kitchen.update_status`, front-of-house moves need `orders.mark_served` |
| Hold / resume as a flag on update | `POST /orders/{id}/hold`, `/resume` | Separate actions are easier to permission and to log |

## Consequences

- The kitchen screen and the order status can't disagree.
- Reprints and cancellations are visible in the audit log (`kot.reprinted`, `order.cancelled`, `order.voided`, `order.item_cancelled`, `order.table_moved`).
- Stock movement on cancel or void (reversal or wastage) is left for inventory in Sprint 5. `food_made` is already recorded.
- Tests: `tests/test_orders.py`, `tests/test_kitchen.py`, `tests/test_role_matrix.py` (every new route for all seven roles), and `tools/concurrency_check.py` for real parallel requests.
