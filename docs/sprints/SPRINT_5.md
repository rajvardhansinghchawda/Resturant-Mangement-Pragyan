# Sprint 5 report: Inventory core

| | |
| --- | --- |
| Sprint | 5, Inventory core (build plan §4 Sprint 5, §12 · PRD Milestone 5, part) |
| Dates | 2026-12-10 |
| Goal | Selling food uses up stock by recipe; goods in, waste and counts keep it true |
| Gate | Selling an item reduces stock correctly; cancel/void restore it correctly; the balance always equals the sum of movements |
| Result | **Gate passed locally.** All of 5.1-5.9 is built. Not yet committed or run on GitHub CI |

---

## 1. What was built

Decisions in [ADR 0018](../ADR/0018-inventory-ledger-and-consumption.md).

### Backend: `apps/tenant/inventory/` (new app)

| Task | Piece | What it does |
| --- | --- | --- |
| 5.1 | `UnitOfMeasure`, `Ingredient`, `IngredientUnitConversion`, `OutletIngredientSetting`; `units.py` | Base units g, ml, pc. Standard units (kg, l, dozen) plus per-ingredient packs ("box = 40 pc"). Reorder and critical levels per outlet |
| 5.2 | `StockBalance`, `StockMovement`; `posting.py` | The only way stock changes. Balances locked in ingredient order; one movement per line. The ledger can't be edited or deleted (Django guard and a Postgres trigger) |
| 5.3 | `services.post_opening_stock`, `create_receipt` | Opening stock once per ingredient and outlet. Direct goods receipt in any unit, GST kept per line, weighted average cost |
| 5.4 | `Recipe`, `RecipeIngredient`, `ModifierRecipe`; `selectors.recipe_coverage` | Recipes per item, per size and per modifier, with batch yield and wastage %. Coverage of the menu and of what was sold |
| 5.5 | `consumption.py`; hooks in `orders/services.py` | Stock is used on place (or on ready, per outlet). Cancel gives it back from the ledger. "Food made" keeps it used and books it as waste |
| 5.6 | `record_wastage`, `adjust_stock`, `start_count` / `post_count` | Wastage and adjustments never go below zero; above ₹500 they need a manager. Counts post differences against stock at that moment |
| 5.7 | `selectors.alerts`, `tasks.py`; `ledger.py`, `check_stock_ledger` | Negative / critical / low status; a daily email at 22:30 outlet time; a nightly check that every balance equals its movements |

23 routes under `/api/v1/inventory/` ([API contract](../API_CONTRACT.md#inventory-sprint-5-adr-0018)). Migrations: `inventory/0001_initial`, `inventory/0002_ledger_guard_and_units`, `orders/0002` (the consumption trigger snapshot and per-line posted flags).

`seed_desi_rasoi` now also adds 21 ingredients, a recipe for each of the 9 menu items, two modifier recipes, opening stock and levels. It stays safe to re-run.

### Frontend (5.8)

| Screen | What it does |
| --- | --- |
| `/inventory` | Stock on hand: value, what needs reordering, what is negative; a row opens its movements |
| `/inventory/ingredients` | Add, edit, archive; pack sizes; reorder levels per outlet. Archiving a used ingredient names the recipes (I7) |
| `/inventory/recipes` | Coverage figures; a recipe editor per item or size; modifier recipes |
| `/inventory/movements` | The ledger, filterable by ingredient, kind and day |
| `/inventory/receive` | Goods received (live GST total) and opening stock |
| `/inventory/wastage`, `/inventory/adjustments` | Shows what the quantity means in base units and rupees before saving (I17); asks for a manager's PIN above the limit |
| `/inventory/counts` | Start, enter, post or cancel a count |
| Overview | Low-stock card for anyone who can see stock |
| POS | At a BLOCK outlet, lists what is short and offers "Send anyway" (own permission, or a manager's PIN) |

---

## 2. The tests

| Suite | Result |
| --- | --- |
| `tests/test_inventory.py` | 28 tests: unit conversions; weighted average, including from negative stock (I10); append-only ledger; opening once (I11); receipt in a pack unit and double submit (I9, I18); recipe rules (I7, I8); consumption with modifiers (I14, I15); cancel and partial cancel (I2, I6); food made (I3); READY trigger and trigger change (I4, I5); BLOCK and override; never-set-up ingredient (I16); wastage and adjustment limits (I17); counts during service (I12); alerts and digest; ledger command; a scripted day that reconciles |
| `tests/test_isolation.py` | ISO-3 (another restaurant's inventory is 404 and unchanged) and ISO-8 (a manager of one outlet can't read or write another's stock). 39 tests in the file |
| `tests/test_role_matrix.py` | 32 inventory endpoint rows × 7 roles. 886 tests in the file |
| `tests/test_menu.py` | The seed test now checks the inventory data and that a second run changes nothing |
| Full backend suite | `1637 passed in 272.59s (0:04:32)` |
| ruff check, ruff format, mypy (173 files), `makemigrations --check`, OpenAPI `--fail-on-warn` and no diff | Clean |
| Frontend `pnpm lint`, `typecheck`, `test`, `build` | Clean. **138 tests** in 29 files |
| Playwright e2e (order → KOT → bill → split pay → print) | Still passes with the POS changes |

**Real parallel requests** (5.9), `tools/concurrency_check.py --serve 3` (3 workers × 4 threads). Checks 9 and 10 are new:

```
ok    50 parallel places: statuses [200], numbers 213..262
ok    same key placed 5x at once: statuses [200, 409, 409, 409, 409], order numbers [263], KOTs 1
ok    two READY taps at once: statuses [200, 409]
ok    two opens of table T1: statuses [201, 409]
ok    50 parallel bills: statuses [201], numbers ['DRV/2627'] 152..201
ok    two bills of one order at once: statuses [201, 409], bills 1
ok    same payment sent 5x at once: statuses [201, 409, 409, 409, 409], payments 1, bill PAID, change ['1706.00']
ok    two cashiers take one bill at once: statuses [201, 409], payments 1, bill PAID
ok    100 parallel sales of PBM (I1): statuses [200], 5 ingredients, balances exact, ledger chained
ok    100 parallel cancels restore stock: statuses [200], every balance back exactly
ok    zero bills close when ready: open: none
```

**Through the proxy**, `scripts/smoke.sh` gained two checks, both passing:

```
ok    desirasoi sale used stock (5 ingredients)
ok    desirasoi cancel returned the stock (5 ingredients)
```

After all of it, `manage.py check_stock_ledger` prints `desirasoi: ok` and `testcafe: ok`.

---

## 3. Deviations from the plan

| Plan | Built | Why |
| --- | --- | --- |
| Negative stock policy ALLOW or ALLOW_WITH_ALERT | Both behave the same: the sale goes through and the ingredient shows as negative | Alerts are computed from the balance, so there is nothing to switch off |
| BLOCK policy | Applies when an order is placed or sent under the PLACED trigger; not to READY postings | Refusing a "ready" tap would strand the ticket in the kitchen (ADR 0018 §4) |
| A permission to sell below zero | Reuses `inventory.adjust.approve` | Keeps the permission catalog as the build plan's table |
| Daily email digest | A Beat job every 15 minutes that sends once per outlet per day after the outlet's time | Each outlet has its own time and time zone |
| Count chosen items | The API takes a list of ingredients; the screen counts all active ones | A picker can come when a restaurant asks for it |

---

## 4. How to run the tests

```bash
docker compose exec -T backend pytest tests/test_inventory.py tests/test_isolation.py -q
docker compose exec -T backend python manage.py check_stock_ledger
docker compose exec -T backend python tools/concurrency_check.py --serve 3 --password "$SMOKE_PASSWORD"
SMOKE_PASSWORD=... sh scripts/smoke.sh
cd apps/frontend && pnpm lint && pnpm typecheck && pnpm test && pnpm build
```

---

## 5. What is done and what is left

All of 5.1-5.9 is done.

Left for later:
- Nobody has clicked through the inventory screens in a real browser yet. They are covered by component tests and the production build, but only the checkout flow runs in the e2e.
- Purchase orders, suppliers, vendor invoices, lots and expiry, and transfers between outlets are later phases.
- Inventory reports are Sprint 6.
- Each run of the concurrency check adds 100 sales and their cancellations to the development ledger, and may post a top-up receipt so the sales don't run out of stock.

Decisions the owner should confirm: **D3** (stock is used when the order is placed) and **D4** (negative stock is allowed with an alert). Both are the defaults and can be changed per outlet in settings.
