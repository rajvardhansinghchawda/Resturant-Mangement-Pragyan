# Sprint 2 report: Restaurant set-up and menu

| | |
| --- | --- |
| Sprint | 2, Restaurant set-up and menu (build plan §4 Sprint 2, §7, §8 · PRD Milestone 3, partial) |
| Dates | 2026-12-09 |
| Goal | A restaurant can describe itself (legal details, outlets, floor, kitchen stations, GST, invoice numbering, outlet rules) and its menu, through screens and an API, with every change checked, versioned and audited |
| Gate | Desi Rasoi is fully set up from the seed; menu edits are audited; permission tests pass |
| Result | **Gate passed locally.** `seed_desi_rasoi` sets up the whole restaurant and is re-runnable; price, availability and menu edits write audit events (checked by tests and live on the stack); the role matrix calls all 66 tenant operations as all seven roles. 676 backend tests, 94% line coverage; 77 frontend tests. Not yet committed or run on GitHub CI; see [What is not done](#9-what-is-not-done) |

---

## 1. What Sprint 2 is for

Sprint 1 answered "which restaurant, who, what may they do". Before anyone can take an order (Sprint 3) or print a bill (Sprint 4), the system must know **what the restaurant sells and how it must bill**:

1. **Who the restaurant is, legally.** Legal name, GSTIN, FSSAI licence and address: they appear on every bill.
2. **Where it sells.** Outlets, the areas and tables in each, and the kitchen stations that cook.
3. **How it taxes and numbers bills.** GST registration, tax categories with rates that change over time, and an invoice number series per outlet and financial year.
4. **The house rules.** Business-day cutoff, discount limits, approval thresholds, rounding, service charge, kitchen timers, payment methods.
5. **The menu.** Categories, items, variants (Half/Full), modifiers (spice level, extra cheese), per-outlet prices and stations, and the "86" switch for sold-out items.

What you can do now: sign in as an owner and use **Settings** (go-live checklist, business profile, outlets, floor and kitchen, tax, invoice numbering) and **Menu** (items, today's availability, categories, modifier groups, CSV import). Kitchen staff and managers can mark items sold out at their outlet. Nobody can take an order yet.

---

## 2. The result in one picture

```
 tenant schema "desirasoi" after `seed_desi_rasoi`
 ┌───────────────────────────────────────────────────────────────────────────────────────┐
 │ RestaurantProfile  "Desi Rasoi", Jabalpur (state 23)   placeholder_fields: [legal_name, │
 │                    brand colour #B5452C                 gstin, fssai_no, phone]         │
 │ TaxConfiguration   REGULAR, prices exclusive of tax, from 2017-07-01                    │
 │ TaxCategory        Restaurant service 5% ─ TaxRate 2.5 + 2.5 (IGST 5), from 2017-07-01  │
 │                    Restaurant service 18% (with ITC) · Nil-rated / exempt 0%  [templates]│
 │ Outlet MAIN "Vijaynagar" ─┬─ OutletSettings (cutoff 04:00, discounts 10%/30%, …)        │
 │                           ├─ InvoiceSeries DRV/2026-27 · DRV-CN/2026-27                  │
 │                           ├─ Area Ground floor: T1–T8 (4 seats) · Terrace: R1–R4 (2)    │
 │                           └─ KitchenStation Kitchen (default) · Tandoor · Beverages     │
 │ Menu  6 categories · 9 items (PT HBK PBM VB BN MD CC FLS GJ) · 2 modifier groups         │
 │       OutletMenuItem: BN HBK PT → Tandoor, CC FLS → Beverages, the rest → default       │
 │ MenuState revision ── bumped by every menu change ── keys the cached POS menu           │
 └───────────────────────────────────────────────────────────────────────────────────────┘
 GET settings/go-live/  →  ready: false — placeholders, tax not verified, no manager PIN
```

Every write in this sprint follows one pattern:

```
view: input serializer validates shape ──► service (transaction.atomic)
        lock the row (SELECT … FOR UPDATE) and compare `version`  → 409 concurrent_update if stale
        apply the business rules                                  → 400 validation_error / 409 invalid_transition
        save, version + 1, record_event(before/after)             → audit log
        bump the menu revision (menu changes)                     → POS cache invalid
```

---

## 3. What was built, task by task

### 2.1 Restaurant profile, outlets, areas, tables, kitchen stations

**Models.** `RestaurantProfile` is in the new `restaurant` app; the rest extend the `outlets` app.

| Model | Holds | Rules |
| --- | --- | --- |
| `RestaurantProfile` | Legal and brand name, logo URL, brand colour, GSTIN, state, address, city, PIN code, FSSAI no., phone, email, currency, time zone, `placeholder_fields`, tax verification (who, when) | Exactly one row (database constraint). GSTIN: 15 characters in the official pattern, and its first two digits must be the state code (S8). FSSAI: 14 digits. PIN code: 6 digits |
| `Outlet` (extended) | Address, city, state, PIN code, optional GSTIN, phone, time zone, business-day cutoff, opening hours | Last active outlet can't be deactivated. Deactivating asks the **guard registry** first (S5, below) |
| `Area` | Name, sort order, per outlet | Unique active name per outlet. Can't be deactivated while it has active tables |
| `RestaurantTable` | Code, seats, area, QR token | Code unique per outlet among active tables, case-insensitive. Seats ≥ 1. Soft delete only (S6). There is no status column: table status is derived from orders in Sprint 3 |
| `KitchenStation` | Name, sort order, `is_default` | One active default per outlet (database constraint). The default can't be deactivated or lose its flag. Deactivating another station moves its items to the default (S7) |

**Guard registry** ([`apps/tenant/outlets/guards.py`](../../apps/backend/apps/tenant/outlets/guards.py)). Deactivating an outlet must be blocked while it has open orders (S5), and deleting a table while it is occupied (S6). Orders don't exist yet. Instead of a forward reference, other apps **register** a check:

```python
guards.register("outlet", lambda outlet: ["3 open orders"] if … else [])
```

`update_outlet` and `update_table` refuse with `409 invalid_transition` while any check returns a reason. Sprint 3 registers the order checks. Tests use a fake check to prove the blocking works now.

**Outlet endpoints:** `GET/POST outlets/`, `GET/PATCH outlets/{id}/`, and `GET/POST areas/ · tables/ · stations/` with `?outlet=` and `?include_inactive=true`, plus `GET/PATCH …/{id}/`.
- Reading needs only membership, limited to your outlets.
- Writing needs `settings.manage`.
- Changing the cutoff returns a **warning** with the saved outlet (S10, below).

### 2.2 Tax configuration, categories and rates

| Model | Holds |
| --- | --- |
| `TaxConfiguration` | Registration type (REGULAR / COMPOSITION / UNREGISTERED), prices include tax or not, `effective_from`/`to`. Business-wide (outlet empty) or for one outlet |
| `TaxCategory` | Name (unique, case-insensitive), HSN/SAC (4–8 digits), description, `is_template` |
| `TaxRate` | CGST, SGST, IGST, cess (0–100%, up to 4 decimals), `effective_from`/`to` |

**Effective dating.**
- `rate_for(category, on_date)` and `tax_configuration_for(outlet, on_date)` return what is in force on a day. An outlet's own configuration wins over the business-wide one.
- Overlapping dates are refused with a message naming the range in force (S2), e.g. "These dates overlap the rate in force from 1 Jul 2017 (open-ended)…".
- When adding a new rate, `close_previous: true` ends the open-ended previous rate the day before the new one starts. That is the normal way to change a rate (S1).

**Templates and verification** ([ADR 0013](../ADR/0013-setup-defaults-and-go-live.md)):
- Every tenant starts with three template categories labelled "Template — verify with your accountant".
- An owner confirms the tax set-up explicitly (`POST settings/tax-verification`). **Any** tax change clears that confirmation again, and the clearing is audited.

Other rules:
- A tax category used by an active item can't be deactivated.
- Editing a template makes it the restaurant's own (`is_template` off).

The tax **engine** (calculating a bill) is Sprint 4. This sprint stores the inputs it needs.

### 2.3 Invoice series and numbering

`InvoiceSeries(outlet, kind INVOICE|CREDIT_NOTE, fy, prefix, next_number)` and `allocate_number()` give numbers like `DRV/2026-27/000123`.

| Rule | How |
| --- | --- |
| Unique, consecutive, safe with two cashiers | The series row is locked while a number is taken, inside the issuing transaction |
| Financial year from the **issue** time (S4) | 1 April–31 March, in the outlet's time zone |
| New year | Its series is created on first use, starting at 1, with last year's prefix |
| Prefix change mid-year (S3) | Allowed until the first number of that year is issued; then `409 invalid_transition` |

Endpoints: `GET settings/invoice-series/` (`?outlet=`), `PATCH settings/invoice-series/{id}/` (prefix only). Design and the proposed offline number blocks: [ADR 0012](../ADR/0012-invoice-numbering.md).

> **Open decision before Sprint 4.** GST Rule 46 limits an invoice number to 16 characters. The PRD's format `DRV/2026-27/000123` has 18. ADR 0012 lists compliant formats for the owner and their accountant to choose from; only `format_number()` changes. No number has been issued yet.

### 2.4 Outlet settings

`OutletSettings`, one per outlet, created with the build plan §16 defaults. Read: `GET outlets/{id}/settings/` (any member of that outlet). Write: `PATCH` with `settings.manage`.

| Group | Settings (default) |
| --- | --- |
| Bill | Rounding (to the rupee), service charge (off; %, removable), invoice footer |
| Discounts and approvals | Cashier discount limit 10%, manager 30%; cashier cancel window 5 min; wastage and adjustment approval above ₹500; cash variance approval above ₹100 |
| Stock | Consumption at PLACED; negative stock allowed with an alert; low-stock digest at 22:30 |
| Kitchen | KOT age amber 10 min, red 20 min; kitchen display on; auto-print KOT/bill off |
| Payment methods | Cash, UPI, Card, Other (any subset, at least one; stored in a fixed order) |

Database checks:
- the cashier's discount limit ≤ the manager's;
- amber < red;
- service charge 0–100%.

A composition dealer may turn on service charge; no tax is shown on it (S9; the bill does that in Sprint 4).

**Business-day cutoff (S10).** The cutoff (default 04:00) is on the outlet. Changing it saves, and returns a warning: "applies to new orders only". `common/business_date.py` implements ADR 0004: `business_date(at, tz, cutoff)`, and `outlet_business_date(outlet)`.

### 2.5 Menu

New app `menu` ([`apps/tenant/menu/`](../../apps/backend/apps/tenant/menu/)).

| Model | Holds | Rules |
| --- | --- | --- |
| `MenuCategory` | Name, sort order | Name unique (case-insensitive). Deactivating one with active items succeeds and returns a warning listing them; they disappear from the POS (M10) |
| `MenuItem` | Name, short code, category, food type (veg/non-veg/egg), base price, tax category, HSN/SAC, description, image URL, `allow_fractional_qty`, sort order | Short code unique, case-insensitive (`PBM`); same name in two categories is fine (M7). Price ≥ 0, zero allowed (M6). Tax category required and active (M11). Never deleted, only archived |
| `MenuItemVariant` | Name, price, `is_default` | Exactly one active default. Archived, never deleted (M5) |
| `ModifierGroup` / `ModifierOption` | min/max selections; options with a price change (may be negative) | `0 ≤ min ≤ max`, `max ≥ 1`, and `min` ≤ number of active options |
| `OutletMenuItem` | Per item and outlet: `is_available` (86), `price_override`, `station` | Station must belong to that outlet |
| `MenuState` | One row: `revision` | +1 on every menu change |

**Price rule** ([`pricing.py`](../../apps/backend/apps/tenant/menu/pricing.py)). This differs from the plan: see [ADR 0011](../ADR/0011-menu-pricing-variants-stations.md).

```
item with variants:     the chosen variant's price           (choosing one is required)
item without variants:  this outlet's override, else the base price
then:                   + each chosen modifier's price change; never below zero
```

`check_quantity()` allows fractions (0.5 kg) only for items marked `allow_fractional_qty` (M12). Sprint 3 calls both functions when an item is added to an order, and stores the result on the line (M3).

**Variants and modifier groups are saved with the item** in the same request: `variants: [...]` and `modifier_group_ids: [...]`. One save, one version check.

**86 (sold out).**
- `PATCH menu/items/{id}/availability` with `{outlet, is_available}`. Needs `menu.availability`: Kitchen and Manager for their own outlets; Owner and Admin anywhere.
- Audited as `menu.availability_changed`.
- The POS sees it at its next menu poll.

**POS menu** (`GET menu/pos-menu/?outlet=`). One JSON document per outlet:
- active categories in order, each with its items;
- each item with this outlet's price, availability and **resolved** station, its variants and modifier groups;
- today's tax rates.

It is built once and cached in Redis. The key includes the schema, outlet, menu revision and business date: any menu change, or a new day (rates are date-based), gives a new key. It carries an `ETag`, and `If-None-Match` gets `304`. A test builds 500 items and checks the payload stays under 300 KB gzipped (M13). Sold-out items are included with `is_available: false` so the POS can grey them out (M1 is enforced on add, in Sprint 3).

**Audit** (build plan §6.10):

| Event | When |
| --- | --- |
| `menu.item_created`, `menu.item_updated` | With before and after for each changed field |
| `menu.price_changed` | Once per price that changed. `price` names which: base, outlet override or variant |
| `menu.availability_changed` | 86 on or off |
| `menu.category_*`, `menu.modifier_group_*` | Created or updated |
| `menu.outlet_item_updated` | An outlet's station or override changed |
| `menu.imported` | One event per CSV import, with counts |

### 2.6 Menu CSV import

`POST menu/import` (multipart: `file`, `dry_run`), needs `menu.edit` ([`csv_import.py`](../../apps/backend/apps/tenant/menu/csv_import.py)).

- **Columns.** Required: `category`, `name`, `short_code`, `base_price`, `tax_category`. Optional: `food_type`, `hsn_sac`, `description`, `is_active`, `allow_fractional_qty`, `sort_order`, `variants` (`Half:150; Full:220`).
- **Matching.** A known short code updates that item; a new one creates an item. Unknown categories are created; tax categories must exist.
- **All or nothing (M8).** Every row is checked first. Any problem → `400 validation_error`, nothing saved, and `details.rows` lists `{line, column, message}` for each problem (at most 200 listed, `details.error_count` is the total). Problems found include duplicate short codes in the file, a bad price, and an unknown tax category.
- **Hindi names (M9).** UTF-8 with or without Excel's byte-order mark. Other encodings get a clear message.
- **Limits.** 2 MB and 2,000 rows.
- **Dry run.** `dry_run=true` reports what would be created, updated or left unchanged, without saving.

### 2.7 `seed_desi_rasoi`

```sh
docker compose exec backend python manage.py seed_desi_rasoi       # --slug desirasoi is the default
```

- **Prerequisite:** the tenant exists (`provision_tenant`).
- **What it sets up:** everything in the picture in [section 2](#2-the-result-in-one-picture). The menu is the 9 demo items from PRD §5, at their PRD prices, on the "Restaurant service 5%" tax category.
- **Placeholders:** legal name, GSTIN, FSSAI and phone hold obviously fake values, listed in `placeholder_fields` (build plan decision D2). Go-live stays blocked until real ones are saved.
- **Re-runnable:** a second run finds everything by its natural key (codes, names) and changes nothing. A test runs it twice; CI runs it twice.
- **Output:** it ends by printing the go-live items still open.

### 2.8 Frontend: Settings and Menu

Both sidebar entries are now live. **Settings** needs `settings.manage` (Owner, Admin). **Menu** shows for `menu.edit` or `menu.availability`.

| Screen | Path | What it does |
| --- | --- | --- |
| Go-live checklist | `/settings` | Each check as Done / Required / Recommended, with a **Fix** link to the right screen |
| Business profile | `/settings/profile` | Legal and brand details, GSTIN with state check, FSSAI, brand colour; a notice lists placeholder fields still to replace |
| Outlets | `/settings/outlets` | Add an outlet; edit address, GSTIN, time zone, cutoff (with the S10 warning), deactivate; the outlet's settings form (bill, discounts, kitchen, stock, payment methods) |
| Floor & kitchen | `/settings/floor` | Per outlet: areas, tables (code, seats, area), kitchen stations (default marked) |
| Tax | `/settings/tax` | Registration and price-inclusive configurations; tax categories with their current rate and rate history; add a rate (closing the previous one); "Tax set-up verified" switch |
| Invoice numbering | `/settings/invoices` | Each outlet's series for this year with the next number; prefix editable until the first bill |
| Items | `/menu` | Search (name or short code), category and active/archived filters, pagination; the item editor (fields, variants, modifier groups, per-outlet price and station) opens in a dialog. Read-only for roles without `menu.edit` |
| Available today | `/menu/availability` | One switch per item for the chosen outlet: Available / Sold out, with a count |
| Categories | `/menu/categories` | Add, rename, reorder (move up/down), archive (shows the M10 warning) |
| Modifier groups | `/menu/modifiers` | Groups with min/max and their options |
| Import CSV | `/menu/import` | Template download, "check only" first, a summary, or a table of every problem by line and column |

**Building blocks added:**
- `lib/data/useApiData.ts`: load one resource; keeps old data on screen while reloading.
- `lib/data/useSave.ts`: busy flag, field errors, and a friendly message for 409 `concurrent_update` that reloads the latest version.
- `lib/settings/api.ts`, `lib/menu/api.ts`: typed calls built on the generated schema.
- `lib/menu/form.ts`: item form ↔ API, sending only changed fields.
- UI pieces in `components/ui/`: `Panel` (a native `<dialog>`), `SelectField`, `Toggle`, `Badge`, `Notice`, `SubNav`, `PageSection`. `Button` gained variants.

**Editing in a dialog, not on a `/menu/{id}` page.** Every page is a static route. With Cache Components, a dynamic route segment would need extra Suspense plumbing for no benefit here. All 18 routes prerender.

---

## 4. Where this differs from the plan, and why

| Plan said | We did | Reason |
| --- | --- | --- |
| Effective price = override ?? variant ?? base (§8) | Variant price wins; overrides apply only to items without variants and are refused (and cleared, with an audit event) on items with variants | One override can't stand for Half and Full at once ([ADR 0011](../ADR/0011-menu-pricing-variants-stations.md)) |
| `MenuItem.station` (§8 Data) | Station chosen per outlet on `OutletMenuItem`; empty = the outlet's default | Stations belong to outlets; a shared item can't point at every outlet's Tandoor (ADR 0011) |
| `items/{id}/variants/` endpoint (§8 API) | Variants (and modifier groups) are part of the item's create/update | One save, one version check, never a half-saved item (ADR 0011) |
| — | `version` field on every editable set-up and menu object; a stale save gets `409 concurrent_update` with `details.current_version` | Two managers editing the same item must not overwrite each other silently |
| Station/outlet/table checks for open orders (S5, S6) | Guard registry, filled in by Sprint 3 | Orders don't exist yet; no forward imports |
| Images "lazy-loaded thumbnails" (M13) | `image_url` and `logo_url` are plain URLs | Uploads to object storage need pre-signed URLs (PRD SEC-08); deferred, the field shape won't change |
| Defaults "seeded" (no mechanism given) | Data migration for tenant-wide defaults, `ensure_outlet_setup()` for per-outlet ones | One path for new and existing tenants ([ADR 0013](../ADR/0013-setup-defaults-and-go-live.md)) |
| Go-live checklist (§13, a document) | Also an endpoint and a screen | The checklist can then be checked by the system, and by Sprint 4 enforced |
| — | Tenant context branding now comes from the profile (brand name, accent colour, "Vijaynagar · Jabalpur" subtitle when there's one outlet) | Promised in Sprint 1 (§4 of its report) |

---

## 5. Problems found during the sprint and how they were solved

| Problem | Cause | Fix |
| --- | --- | --- |
| Frontend types marked every response field optional | drf-spectacular marks a field required in responses only if it is read-only | Response serializers are fully read-only; input has separate serializers. Generated types became exact |
| The go-live test failed for the second test outlet | It was created directly in the test, skipping `create_outlet`, so it had no invoice series | The fixture calls `ensure_outlet_setup()`. Rule: any code that creates an outlet calls it |
| A save message vanished right after saving | The form was keyed by `version`, so it remounted with fresh state after the save | `useSave` lives above the keyed form; new items use a stable key plus a one-time message |
| An empty CSV upload got DRF's generic "Some fields are invalid" | DRF's `FileField` rejects empty files before the import code runs | Accepted: the field error says the file is empty. The test asserts that |
| `UnorderedObjectListWarning` on the category list | Annotating with `item_count` dropped the model's default ordering | Explicit `order_by("sort_order", "name", "id")` |
| mypy couldn't type `record_event(**changed)` | The before/after dict was untyped | `common/changes.py` returns a `TypedDict` (`Change`) |
| Clearing outlet overrides when variants were added wrote no audit event | It used a bulk `update()` | Each cleared override is now a `menu.price_changed` event (found while writing ADR 0011; test added) |
| The plan's invoice number format breaks GST's 16-character rule | PRD example predates the check | Recorded as an open decision in ADR 0012; nothing issues numbers yet |
| The role-matrix guard test failed on the first run | 47 new routes weren't in the matrix yet | Intended behaviour: every route was added with its expected permission |

---

## 6. How to check it yourself

```sh
docker compose up -d --build --wait
# The two restaurants from Sprint 1 (skip if they exist)
docker compose exec backend python manage.py provision_tenant --slug desirasoi \
    --name "Desi Rasoi" --owner-email owner@desirasoi.test --owner-password dev-owner-pass-123
docker compose exec backend python manage.py provision_tenant --slug testcafe \
    --name "Test Cafe" --owner-email owner@testcafe.test --owner-password dev-owner-pass-123

docker compose exec backend python manage.py seed_desi_rasoi
SMOKE_PASSWORD=dev-owner-pass-123 sh scripts/smoke.sh
```

The smoke test now ends with three Sprint 2 lines (full output in [BUILD_STATUS.md](../BUILD_STATUS.md)):

```
ok    desirasoi seeded menu has Paneer Butter Masala (200)
ok    desirasoi go-live checklist (200)
ok    desirasoi POS menu for outlet <MAIN public_id> (200)
```

**In the browser** (http://desirasoi.localhost, as `owner@desirasoi.test`):

1. **Settings** opens on the go-live checklist: three required items are open (placeholders, tax verification, manager PIN). Follow **Fix** on "placeholders" and replace the GSTIN with a valid one for state 23: the item turns green.
2. **Settings → Tax**: tick "Tax set-up verified". Then add a rate to "Restaurant service 5%": the tick clears itself. The audit log shows both.
3. **Menu**: search `pbm`; open Paneer Butter Masala; change the price and save. `GET /api/v1/audit/events/?action=menu.price_changed` shows before and after.
4. Open the same item in two tabs, save in one, then save in the other: the second says someone else saved first and loads the latest version.
5. **Menu → Available today**: mark Masala Dosa sold out. `GET /api/v1/menu/pos-menu/?outlet=<id>` now has `"is_available": false` for it, and a new ETag.
6. **Menu → Import CSV**: download the template, add a row with a wrong tax category, check it: the problem is listed by line and nothing changes.
7. Add a Kitchen user for MAIN (see [DEVELOPMENT.md](../DEVELOPMENT.md#try-it-with-different-roles)). They see Menu with Items and Available today, but no Settings, and can't edit items.

---

## 7. What the tests prove

**Backend: 676 tests** (was 276). Real PostgreSQL and Redis. Line coverage of `common` and `apps` is 94% (Sprint 1: 95%), and 94% for the new Sprint 2 modules alone.

| File | Tests | Proves |
| --- | --- | --- |
| `test_restaurant_setup.py` | 28 | A new tenant has its defaults; profile validation (GSTIN pattern and state, FSSAI, colour), stale version → 409, changes audited and placeholders cleared; login-page branding comes from the profile; tax: overlap refused with the period named (S2), `close_previous` starts the new rate on its date (S1), dates in order, outlet configuration wins, any tax change clears verification, a category used by items can't be deactivated; invoice numbers sequential and formatted, FY from the issue time in the outlet's zone (S4), prefix locked after the first number (S3); outlet settings validated and audited, managers read only their outlets' settings; a new outlet gets settings, station and series; outlet GSTIN state checked; cutoff warning (S10); a guard blocks deactivating an outlet with open orders (S5); last active outlet protected; table codes unique per outlet; occupied table can't be removed (S6); waiters see tables but can't add them; default station rules; a removed station's items go to the default (S7); go-live blocked until every required item is done |
| `test_menu.py` | 30 | Item rules (short code case-insensitive, M6, M7, M11); every change audited with before/after; price changes audited per price; 86 per outlet, Kitchen limited to its outlet; outlet override and station; adding variants clears overrides with an audit event; variants synced with one default; price rule (variant wins, modifiers min/max, never below zero); fractional quantities (M12); category deactivation warning (M10); POS menu: content, ETag/304, cache refreshed by any change, 500 items < 300 KB gzipped (M13); CSV: create/update, dry run, all-or-nothing with per-row errors (M8), BOM and Hindi (M9), limits; `seed_desi_rasoi` builds the restaurant and is idempotent |
| `test_setup_rules.py` | 27 | Pure helpers: GSTIN normalisation and errors, business date around the cutoff and in another time zone (ADR 0004), financial year and number format, prefix rules, `diff` |
| `test_role_matrix.py` | 403 (was 88) | All 66 tenant operations (47 new) as all seven roles: 403 exactly when the role lacks the code; reads limited to the user's outlets; no route escapes the matrix |
| Sprint 0 and 1 files | 188 | Unchanged and still passing |

**Frontend: 77 tests** (was 65):

| File | Proves |
| --- | --- |
| `lib/menu/form.test.ts` | The item form accepts a complete item with a zero price (M6), names every problem at once, and refuses duplicate or unnamed variants before calling the API; only changed fields are sent on save |
| `components/menu/MenuImport.test.tsx` | Template download link; a dry run is sent first and its summary shown; a rejected file lists each problem by line and column; choosing another file clears old results |
| `components/menu/AvailabilityGrid.test.tsx` | Marking an item sold out calls the availability endpoint for the right outlet and updates the count and the switch |
| `components/settings/GoLiveChecklist.test.tsx` | Counts required items still to do, marks recommended ones, links each open item to its fix; "ready" message |
| `lib/api/client.test.ts` | Adds: a `FormData` body is sent untouched (no JSON content type, browser sets the multipart boundary), with CSRF |

---

## 8. Rules established for all future work

In addition to the Sprint 0 and 1 rules:

1. **Editable objects carry `version`.** Updates require it, lock the row with `lock_versioned()`, and raise `409 concurrent_update` when it differs. The frontend reloads on 409 (`useSave`'s `onConflict`).
2. **Audit with before/after.** Use `snapshot()` before and `diff()` after (`common/changes.py`), and pass the result as `**changed` to `record_event`. Price changes get their own `menu.price_changed` event.
3. **Any menu change calls `bump_menu_revision()`**, or the POS keeps serving the cached menu.
4. **Creating an outlet anywhere calls `ensure_outlet_setup(outlet)`.**
5. **New tenant-wide defaults are a new data migration**, never an edit to an old one.
6. **Blocking rules that depend on later modules** (open orders, occupied tables) register a guard in `apps/tenant/outlets/guards.py`.
7. **Response serializers are read-only; input serializers are separate.** This keeps the generated TypeScript types exact.
8. **Frontend pages stay static.** Edit in a `Panel` dialog, or use query strings read in the browser, rather than dynamic route segments.

---

## 9. What is not done

| Item | Status | What's needed |
| --- | --- | --- |
| **Sprint 1 and 2 on GitHub CI** | Every check passes locally; nothing committed or pushed. CI now also seeds Desi Rasoi twice and runs the Sprint 2 smoke lines | Commit, push, confirm all three jobs pass; record the run in BUILD_STATUS.md |
| **Invoice number length (GST 16 characters)** | Open decision ([ADR 0012](../ADR/0012-invoice-numbering.md)) | Owner and accountant pick a format before Sprint 4 issues numbers |
| Desi Rasoi's real legal details | Placeholders; go-live blocked, as planned (D2) | GSTIN, legal name, FSSAI, phone, registration type from the owner |
| Tax rates checked by an accountant | Templates only, labelled as such | The owner's accountant, then the "verified" tick |
| Open-order / occupied-table blocks (S5, S6) | Mechanism built and tested with a fake check | Sprint 3 registers the real checks |
| Go-live **enforcement** | Checklist reports only | Sprint 4: invoice issue refuses while not ready |
| Image and logo upload | URLs only | Object storage with pre-signed URLs (PRD SEC-08) |
| Screens for staff and approval PINs | API only (Sprint 1) | Staff screen; PIN screen with the first approval in Sprint 3 |
| Parallel-issue test for invoice numbers | Lock and unique constraint in place; not exercised with threads | Threaded test with invoice issue in Sprint 4 |
| Click-through in a real browser | Covered by component tests, the production build, HTTP checks of every page and the API sequence | A person, or Playwright, once |

**Next sprint:** Sprint 3, orders and KOT (build plan §4): orders and their numbers per business date, the order service (draft, add, place, cancel, hold), idempotency, kitchen tickets per station, the kitchen display, and table status.
