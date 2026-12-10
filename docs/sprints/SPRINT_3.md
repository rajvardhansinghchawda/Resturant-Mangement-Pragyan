# Sprint 3 report: Orders and the kitchen

| | |
| --- | --- |
| Sprint | 3, Orders and KOT (build plan §4 Sprint 3, §9 · PRD Milestone 4, partial) |
| Dates | 2026-12-09 – 2026-12-10 |
| Goal | A waiter or cashier takes an order on one device, the kitchen sees it on another, and the order moves placed → preparing → ready → served, safely, even when two people tap at once or the network drops a reply |
| Gate | Order → KOT → preparing → ready → served works end to end on two devices at once |
| Result | **Gate passed locally** on 2026-12-10. Two sessions (cashier and kitchen) took an order through placed → preparing → ready → served. Real parallel requests got no duplicate numbers, orders or KOTs. 1183 backend tests (94% coverage), 96 frontend tests, the build and 16 smoke checks pass. Not yet committed or run on GitHub CI ([BUILD_STATUS](../BUILD_STATUS.md)) |

---

## 1. What Sprint 3 is for

Sprint 2 described the restaurant and its menu. Sprint 3 makes it **work a service**:

1. **Take an order.** At a table, for takeaway or for delivery, with sizes, add-ons and notes. The order keeps a copy (snapshot) of every price and name, so a later menu change can't alter it.
2. **Tell the kitchen.** Each kitchen station gets its own ticket (KOT). Items added later go out on a new KOT. Cancelled items go out as a CANCEL slip.
3. **Run the kitchen.** A screen shows live tickets oldest first and colours them as they age. Cooks tap Start, Ready and Bump. The order becomes ready by itself when every station is done.
4. **Handle mistakes.** Cancel before cooking, void after; both need a manager's PIN when the person asking may not decide alone. Cancel part of an item. Hold an order. Move a table.
5. **Survive real conditions.**
   - Two waiters opening the same table.
   - Two cooks tapping Ready on the same ticket.
   - A reply lost on bad Wi-Fi, followed by a retry.

   None of these may produce two orders, two KOTs or two order numbers.

What you can do now: sign in and use **POS** (take and send orders), **Orders** (open, ready, on hold, finished), **Kitchen** (the display) and **Approval PIN** (user menu). Bills and payments come in Sprint 4.

---

## 2. The result in one picture

```
 POS (waiter, tablet)                         Django                              Kitchen screen (polls every 5 s)
 ─────────────────────                        ──────                              ───────────────────────────────
 tap T4, Paneer Tikka ×2, Masala Chai
 "Send to kitchen"  ─ POST orders/ (public_id made by the POS) ─► DRAFT, business date
                    ─ POST orders/{id}/items/  (version 1)    ─► lines with snapshots
                    ─ POST orders/{id}/place   Idempotency-Key ─► lock order
                                                                  order_no 12 (sequence row locked)
                                                                  KOT 1 Tandoor  [Paneer Tikka ×2]  ─────► KOT 1 · #12 · T4  [Start]
                                                                  KOT 2 Beverages [Masala Chai]     ─────► KOT 2 · #12 · T4  [Start]
                                                                  PLACED
                                                         ◄── tap Start (KOT 1) ── order → PREPARING
                                                         ◄── tap Ready (KOT 2) ── still PREPARING (KOT 1 cooking)
                                                         ◄── tap Ready (KOT 1) ── every live ticket ready → READY
 Orders → #12 → "Mark served" ─ POST orders/{id}/transition {SERVED} ─► SERVED
 add Butter Naan, "Send new items" ─ POST items/ + send-kot ─► KOT 3 Tandoor ─► back to PREPARING
                                                                                (served_at keeps the first serve)
```

Every change follows one pattern:

```
view: validate the body ─► authorize() if a PIN may be needed (wrong PIN counted, before any lock)
      @idempotent: claim the key (own transaction) ─► replay / 409 in progress / 422 other body
service (transaction.atomic):
      lock the order row (then ticket rows) ─► check the state allows it  → 409 invalid_transition
      apply ─► OrderStatusEvent for every move ─► audit event for cancels, voids, moves, reprints
```

---

## 3. What was built, task by task

### 3.1 Orders, lines, status history, numbers

`apps/tenant/orders/models.py`.

- **`Order`**:
  - `public_id`, made by the POS, so a retried create returns the same order;
  - outlet, business date (set at creation from the outlet's cutoff, ADR 0004);
  - `order_no` (set when placed), type (dine-in, takeaway, delivery), source (POS now; Zomato and Swiggy later);
  - table, guests, customer name, phone and address, notes;
  - status, `is_on_hold`, cancel reason;
  - one timestamp per status, `version`, the creating user, the waiter.
- **`OrderItem`**:
  - the menu item and variant;
  - **snapshots**: name, short code, variant name, veg/non-veg, the modifiers chosen with their price changes, the unit price, the tax category and HSN/SAC;
  - quantity, notes, station;
  - status (ACTIVE or CANCELLED), the KOT it went out on, `split_from` (partial cancels);
  - cancel reason, `food_made`, who cancelled, who approved.
- **`OrderStatusEvent`**: every move, with the actor and approver (`None` = the system, e.g. "all tickets ready").
- **`OrderNumberSequence`**: one row per outlet and business date, locked to hand out the next number.

Database rules:
- one order number per outlet and day;
- **one open order per table** (a partial unique index);
- one `(source, source_ref)`, for aggregator orders later;
- quantity > 0, price ≥ 0.

### 3.2 The order service

`apps/tenant/orders/services.py`. Every function locks the order first and checks its state.

| Function | What it does | Edge cases |
| --- | --- | --- |
| `create_order` | A draft. Dine-in needs a table, others must not have one, delivery needs name, phone and address. A taken table → 409 naming the open order | O1, O21 |
| `update_order` | Guests, customer, notes. The type only while a draft; leaving dine-in frees the table | |
| `edit_items` | Add lines (priced with `pricing.unit_price`, variants and modifiers checked, unavailable items refused). Change or remove **unsent** lines. Version required on a draft | O2, O5, O7, M1, M12 |
| `place_order` | DRAFT → PLACED: one KOT per station, the order number | O4, O5 |
| `send_kot` | New items → a new KOT; READY/SERVED orders go back to PREPARING | |
| `transition` | Accept and start (kitchen), serve (front of house, dine-in only); READY by hand only without a kitchen screen | O17 |
| `cancel_order` | Before cooking; reason required; CANCEL slips; NEW tickets cleared | O9 |
| `void_order` | After cooking started; `food_made`; CANCEL slips for stations still cooking | O14 |
| `cancel_item` | Unsent → removed. Sent → cancelled, split if partial, CANCEL slip; nothing left → the order is cancelled or voided | O7, O8, O10, O18 |
| `set_hold`, `move_table` | Park or resume; move to a free table (audited) | O13 |

### 3.3 Idempotency

`apps/tenant/idempotency/`, [ADR 0014](../ADR/0014-idempotency-keys.md).
- `@idempotent()` sits on place, send KOT, cancel, void, item cancel, and adding items after placing.
- The key is claimed in its own transaction before the action runs.
- Only successful answers are stored, for 24 hours, per user and endpoint.
- A replay returns the same status and body with `Idempotent-Replayed: true`.
- A nightly Celery beat task purges old records in every tenant.

### 3.4 Kitchen tickets

- **`KitchenTicket`**:
  - `kot_no` per order, kind NEW or CANCEL;
  - status NEW → PREPARING → READY → DONE ("bump"; CANCEL slips go NEW → DONE);
  - print count, timestamps.
- **`KitchenTicketLine`**: what the ticket said at the time (quantity, name, variant, modifiers, notes).
- **READY is derived.**
  - Starting or readying any ticket moves the order to PREPARING.
  - When every live ticket is READY or DONE, the order becomes READY in the same transaction.
  - A ticket whose lines were all cancelled isn't waited for.
- **Lock order.** The order row is locked first, then the ticket. Two taps on the same ticket: the second gets `409` with `current_status`.

### 3.5 Tables

`GET /floor/?outlet=` returns every active table by area with its state and open order. The state is worked out from orders, never stored: FREE or OCCUPIED, with BILL_PRINTED arriving in Sprint 4.

The Sprint 2 guard registry now has the real checks:
- a table with an open order can't be deactivated (S5);
- an outlet with placed orders can't be closed (S6). Drafts don't count, so a forgotten empty draft can't block an outlet.

### 3.6 Frontend: POS, Orders, Kitchen

| Screen | Path | Who | What it does |
| --- | --- | --- | --- |
| POS | `/pos` | `orders.create` (or `billing.settle`) | Outlet, order type, connection dot. **Tables** view (state, order number, amount) or **Menu** view (category tabs, search by name or short code, Enter adds a single match, sold-out items greyed). Options dialog for sizes and add-ons. Cart with +/−, notes, total before tax. **Send to kitchen** / **Send new items (KOT)**, **Hold**, **Cancel order**; sent lines can be cancelled one by one; held orders listed to resume; print buttons for the KOTs just sent |
| Orders | `/orders` | `orders.view` | Tabs Open / Ready / On hold / Finished, search by number, refresh every 10 s. Panel: lines (cancelled ones struck through), Mark served, Mark ready (outlets without a kitchen screen), Add items in the POS, Hold/Resume, Move to a free table, Cancel or Void, reprint each KOT |
| Kitchen | `/kitchen` | `kitchen.view` | Live tickets oldest first, polled every 5 s (paused while the tab is hidden). Station filter. Age in minutes, amber and red from the outlet's settings. One big button per ticket: Start → Ready → Bump (Seen for CANCEL slips). Cancelled lines struck through. "Connection lost" banner that keeps the last tickets on screen. Paper width 58 or 80 mm for this device |
| Approval PIN | `/account/pin` (user menu) | any member | Set or change the 4–6 digit PIN, confirmed with the password |

**How the POS keeps a send safe:**
- The cart, the order id and the "send" keys are saved in `localStorage` for each outlet.
- The order id is made before the first call.
- The Idempotency-Keys are made on the first tap and kept until the send succeeds.
- If the reply is lost:
  - the cart lines are cleared only after the server has them;
  - "tap again" re-sends with the same keys.

  So the order, the lines and the KOT each exist exactly once. `PosScreen.test.tsx` proves this with a failing network.

### 3.7 KOT print view

`POST /kitchen/tickets/{id}/print` counts the print. Any print after the first is a REPRINT: the slip says so, and `kot.reprinted` is audited.

The browser prints only the slip (`.kot-print` in `globals.css`), sized for 58 or 80 mm paper. It shows:
- the outlet and station;
- CANCEL in large letters for a cancel slip;
- the KOT and order number, the table or order type, the time, who sent it;
- the lines with quantity, size, add-ons and notes, and the order note.

### 3.8 Tests

See [§7](#7-what-the-tests-prove).

---

## 4. Where this differs from the plan, and why

Full reasons in [ADR 0015](../ADR/0015-orders-and-kot.md) and [ADR 0014](../ADR/0014-idempotency-keys.md).

| Plan said | We did | Reason |
| --- | --- | --- |
| Item changes and cancels through `POST /orders/{id}/items` | `items/` adds or changes **unsent** lines; `items/{item_id}/cancel` cancels sent ones | A cancel needs a reason, `food_made`, maybe a PIN and a key; removing an unsent line needs none |
| `GET /kitchen/tickets/{id}/print` | `POST` | It changes state (print count) and is audited on reprint |
| `GET /tables/status` | `GET /floor/?outlet=` | One document the POS draws in one go: areas, tables, states, open orders |
| Order READY set by staff | READY derived from the tickets (by hand only at outlets without a kitchen screen) | The kitchen screen and the order status can't disagree |
| Idempotency "middleware" (task 3.3) | A decorator on the views that need it | Exactly the listed endpoints; no guessing from URLs |
| — | `version` required for draft edits, optional for placed orders; kitchen moves don't bump it | A cook tapping Start mustn't make the waiter's next edit fail |
| — | `order_no` given when placed, not when created | Abandoned drafts don't leave gaps in numbers staff see |
| — | `tools/concurrency_check.py` for the parallel tests (task 3.8 "two Ready clicks") | pytest runs each test in one transaction on one connection, so it can't race two requests |
| Approval PIN screen "with the first approval in Sprint 3" (Sprint 2 report) | `/account/pin`, linked from the user menu | Managers need a PIN before anyone can ask them to approve |

---

## 5. Problems found during the sprint and how they were solved

| Problem | Cause | Fix |
| --- | --- | --- |
| Docker Desktop's engine stopped answering for over two hours (every call `500 Internal Server Error`) | Docker Desktop on the development machine | Frontend checks ran on the host (node). Backend lint ran with the pinned ruff through `uvx`. The engine was restarted, then migrations, backend tests and the gate ran |
| At outlets without a kitchen screen, "Mark ready" put CANCEL slips into READY, a state they can't leave | The bulk update didn't look at the ticket kind | CANCEL slips go to DONE; only NEW tickets go to READY/DONE |
| The role matrix couldn't express "any of two codes" or "asks for a PIN" | It assumed one code per endpoint and a plain 403 | Tuple permissions (`required_permission = (a, b)`), an `APPROVAL` set (`.request` roles expect `approval_required`) and an `IDEMPOTENT` set (send the header) |
| The shared test fixture tripped ruff (`F811`) when imported into other test files | Fixtures used as parameters look like redefinitions | `tests/orders_kit.py` holds the kit and helpers; `conftest.py` exposes the fixture |
| A kitchen test showed "24 min" instead of "25 min" | The ticket time was computed a few ms before the screen's clock | The test builds times half a minute inside the bucket |
| `openapi.yaml` wouldn't regenerate (`--fail-on-warn`): "enum naming collision" for `status` and `kind` | Orders, order lines, tickets and invoice series each have a field called `status` or `kind` with different choices | `ENUM_NAME_OVERRIDES` in `SPECTACULAR_SETTINGS` names them: `OrderStatusEnum`, `OrderItemStatusEnum`, `TicketStatusEnum`, `TicketStatusTargetEnum` (the moves staff may ask for, `TICKET_STATUS_TARGETS`), `TicketKindEnum` |
| Strict mypy found 20 errors once Docker was back | The view factories were typed `-> type`; `get_serializer_context()` returns a read-only `Mapping`; test helpers returned `Any`; a serializer field named `update` shadows `Serializer.update` | `-> type[GenericAPIView]`, `dict(...)` around the context, `cast()` in the test kit, and a targeted `type: ignore` on the `update` field (the field name is part of the API) |
| One order test failed: setting a PIN in the test kit | The kit expected `200`; `PUT auth/pin` answers `204` (Sprint 1 contract) | The kit expects `204`. The frontend PIN form already handles `204` |
| `scripts/smoke.sh` stopped at the Sprint 3 lines on Windows | `uuidgen` doesn't exist in Git Bash, nor does `/proc/sys/kernel/random/uuid` | Falls back to a version-4 UUID built from `/dev/urandom` with `od` and `sed` |
| While the checks ran, every `restaurant-os` container was stopped and removed (volumes kept), which killed a mypy run | Another session restarted the stack at the user's request to cut memory use (`docker compose down`, then `up`, with new `mem_limit`s in `docker-compose.yml`) | Waited for it to come back healthy; every result was taken after that |
| The first concurrency run passed, but the five same-key copies all answered `200`, one after another | After the memory restart the development backend runs **one** gunicorn worker, which handles requests one at a time, so nothing was really parallel | `concurrency_check.py --serve 3` starts its own 3-worker × 4-thread server inside the container and stops it afterwards. CI and the docs use it. Run that way, the copies get `409` while the first is in progress, as designed, and every check passes |

---

## 6. How to check it yourself

```sh
docker compose up -d --build --wait
docker compose exec backend python manage.py seed_desi_rasoi           # if not done in Sprint 2
SMOKE_PASSWORD=dev-owner-pass-123 sh scripts/smoke.sh
docker compose exec -T backend python tools/concurrency_check.py --serve 3 --password dev-owner-pass-123
```

The smoke test ends with the Sprint 3 lines, and the concurrency check prints one line per race. Full output is in [BUILD_STATUS.md](../BUILD_STATUS.md):

```
ok    desirasoi order placed, retry replayed (201 200 200 200)
ok    desirasoi KOT 1 on the kitchen screen (200)
ok    desirasoi smoke order cancelled (200)
```

**In the browser**: two windows, or a laptop and a phone on the same network at http://desirasoi.localhost.

1. Window A, as the owner: user menu → **Approval PIN**, set `1357`.
2. Add a waiter and a kitchen user for Vijaynagar ([DEVELOPMENT.md](../DEVELOPMENT.md#try-it-with-different-roles)).
3. Window B, as the kitchen user: open **Kitchen**.
4. Window A, as the waiter, **POS**:
   1. tap table T1, then Paneer Tikka (choose a spice level) and Masala Chai;
   2. tap **Send to kitchen**. Within five seconds B shows a Tandoor KOT and a Beverages KOT.
5. B: **Start** the Tandoor ticket. In **Orders** on A the order is Preparing. Mark both tickets **Ready**: the order is Ready.
6. A: **Orders** → the order → **Mark served**. Back in **POS**, tap T1 (occupied), add Butter Naan, **Send new items**. B shows KOT 3, and the order is Preparing again.
7. A, as the waiter: cancel the naan. The PIN step appears. Choose the owner, type `1357`. B shows a CANCEL slip.
8. Print a KOT twice: the second slip says REPRINT, and `GET /api/v1/audit/events/?action=kot.reprinted` lists it.
9. Turn the Wi-Fi off on A and tap **Send**: the connection dot turns red and nothing is sent twice when it comes back.

---

## 7. What the tests prove

Run on 2026-12-10; the full output is in [BUILD_STATUS.md](../BUILD_STATUS.md#sprint-3--orders-and-kot--gate-passed-locally-not-yet-committed-or-run-on-github-ci--2026-12-10).

**The gate, on the live stack.**
- Two sessions: the cashier (front of house) and the owner (kitchen screen).
- The order went PLACED → PREPARING (Start) → READY (Ready, derived from the ticket) → SERVED.
- The kitchen screen then had no active tickets.

**Races, with real parallel requests** (`tools/concurrency_check.py --serve 3`: a 3-worker × 4-thread server, threads released together by a barrier; passed four times):

| Race | Result |
| --- | --- |
| 20 orders placed at the same instant | 20 different numbers, consecutive, no gaps |
| One place request sent 5 times at once with the same key | 1 order number, 1 KOT; the copies that arrive while the first runs get `409` (in progress) |
| Two cooks tap Ready on one ticket | `200` and `409` |
| Two waiters open the same table | `201` and `409` |

**Backend: 1183 tests, 94% coverage.** Sprint 3 added:
- 35 order tests;
- 10 kitchen tests;
- 8 idempotency tests;
- 126 role-matrix cases (18 new operations × 7 roles).

The 1183 also include the 328 tax vectors from Sprint 4.1.

| Area | Tests prove |
| --- | --- |
| Placing | One KOT per station with the right lines; numbers per outlet and business date, given at place; a retried create with the same `public_id` returns the same order |
| Edge cases | O1 table taken (409 names the open order), O21 delivery needs name, phone and address, O4 empty order can't be placed, O2 unavailable item refused, O7/O18 item cancel after KOT (split for partial), O5 100 lines, O10 last line cancelled cancels the order, O17 serve only dine-in, O23 list filters |
| Prices | Variant and modifier prices, min/max choices, snapshots unchanged after a menu edit, station routing per outlet |
| Status | Every allowed move and every refused one (`409 invalid_transition`), status events with actor, READY derived when the last ticket is ready, back to PREPARING on an add-on KOT |
| Approvals | Cancel inside the cashier's window without a PIN; after it, `approval_required` then success with a manager's PIN; once cooking starts it is a void, not a cancel; kitchen staff can't cancel or void; a manager cancels a sent item without a PIN |
| Idempotency | Replay returns the same body with `Idempotent-Replayed: true`; another body with the same key → `422`; a key still in progress → `409`; a failed attempt is not stored, so the fixed request can reuse the key; expired records purged; keys are per user and endpoint |
| Kitchen | Screen oldest first, station and status filters, age; Start/Ready/Bump; CANCEL slips; reprint counted and audited |
| Guards | A table with an open order can't be deactivated (S5); an outlet with placed orders can't be closed, drafts don't block (S6) |
| Permissions | Every new endpoint × every role in `tests/test_role_matrix.py`, including the "any of two codes" endpoints and the approval ones |

**Frontend: 96 tests** (17 new):

| File | What it proves |
| --- | --- |
| `cart.test.ts` (6) | Prices with variants and modifiers; choices enforced; same choices merge; draft saved per outlet |
| `kitchen.test.ts` (3) | The next step per tap; age colours at the outlet's limits; cancel vs void |
| `KitchenDisplay.test.tsx` (3) | Tickets render with age; a tap moves the ticket; the second cook is told it is already ready (O6); a lost connection keeps the last tickets on screen |
| `CancelOrderDialog.test.tsx` (2) | The PIN step appears after `approval_required`; the same key is reused on retry |
| `PosScreen.test.tsx` (2) | Send to kitchen; **a failed reply is retried with the same keys and nothing is created twice**; the cart survives a reload |
| `nav.test.ts` (+1) | A waiter sees Orders, POS and Kitchen, not Settings |

The production build prerenders all 22 routes. `/pos`, `/orders`, `/kitchen` and `/account/pin` answer 200 through the proxy.

---

## 8. Rules established for all future work

In addition to the Sprint 0–2 rules:

1. **Anything that changes money or the kitchen takes an `Idempotency-Key`.** Put `@idempotent()` on the view method. The client makes the key when the person starts the action and keeps it until success. Add the view to `IDEMPOTENT` in the role matrix.
2. **Approve, then lock.** Call `authorize()` in the view before the service's transaction. The service locks the row and re-checks the state the view saw (`expected_status`).
3. **Lock the order first, then its tickets** (and, in Sprint 4, its invoice) to avoid deadlocks.
4. **Status that can be derived is derived** (READY from tickets, table state from orders), never set by hand where it could disagree.
5. **Order lines are snapshots.** Read the price, name and tax from the line, never from the menu.
6. **Every status move writes an `OrderStatusEvent`**; cancels, voids, item cancels, table moves and reprints also write an audit event.
7. **Shared test kits live in `tests/*_kit.py`** and are exposed through `conftest.py`.

---

## 9. What is not done

| Item | Status | What's needed |
| --- | --- | --- |
| **Sprints 1–3 on GitHub CI** | Nothing committed or pushed. CI now also runs the Sprint 3 smoke lines and `tools/concurrency_check.py` | Commit, push, confirm all jobs pass; record the run |
| Bills, payments, CLOSED status, BILL_PRINTED table state | Sprint 4 | Invoice issue closes the loop; the tax engine (`common/tax_engine.py`, Sprint 4 task 4.1, built by a parallel session) is ready |
| Stock movement on cancel or void | `food_made` recorded on every cancelled line | Sprint 5: reversal or wastage from recipes |
| Live updates by WebSocket | Polling every 5 s (kitchen) and 10 s (orders) | Later: Django Channels or SSE; the API doesn't change |
| Automatic KOT printing to a thermal printer | Browser print of a 58/80 mm slip; `auto_print_kot` setting exists | A print agent or ESC/POS bridge (PRD) |
| Click-through on two real devices | Covered by API tests, the concurrency script, component tests and the smoke run | A person, or Playwright, once |
| Waiter app / QR orders / aggregators | `order_source` and `source_ref` are ready | Later phases |
| **Invoice number length (GST 16 characters)** | Decided by the owner: `DRV/2627/00123`, prefix at most 5 characters ([ADR 0012](../ADR/0012-invoice-numbering.md) still lists it as open) | Sprint 4.2 applies it in `format_number()` and records the decision in ADR 0012 |
| Nightly purge of idempotency records | `purge_expired()` is tested; the Celery task that loops over tenants is not (0% coverage) | A test with the tenant loop, alongside the other beat tasks |

**Next sprint:** Sprint 4, billing (build plan §4): the tax engine (started), invoices from orders, payments and split bills, discounts with limits, the bill print, and closing the order.
