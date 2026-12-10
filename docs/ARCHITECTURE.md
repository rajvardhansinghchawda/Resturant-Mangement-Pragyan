# Architecture

How Restaurant OS is put together. This describes the system as it **is** (end of Sprint 2); sections marked *planned* say what later sprints add. The full target design is in the PRD §6–§7.

## 1. Services

| Service | Technology | Job | Reachable from your machine |
| --- | --- | --- | --- |
| `proxy` | Caddy 2.11 | Front door. Sends `/api/*` to the backend and everything else to the frontend; adds security headers; logs requests as JSON | Port 80 (`PROXY_HTTP_PORT`) |
| `backend` | Django 5.2 + DRF + django-tenants, gunicorn | The API and all business rules | Only through the proxy |
| `frontend` | Next.js 16 (standalone server) | The web app | Only through the proxy |
| `db` | PostgreSQL 18 | The source of truth for all data | No |
| `redis` | Redis 8 | Cache, Celery job queue, short locks. **Disposable**: nothing that matters is stored only here | No |
| `worker` | Celery (backend image) | Background jobs: tenant provisioning, password and invite emails (`notifications` queue); later alerts, digests, heavy reports | No |
| `beat` | Celery Beat (backend image) | Starts scheduled jobs: daily expired-session cleanup; later the nightly low-stock email | No |
| `storage` | SeaweedFS 4.56 (S3 API) | Files: menu images, exports. Development only; production uses a managed S3 service | No |
| `mailpit` | Mailpit | Catches every email sent in development so none reach real people | UI on port 8025 |
| `migrate` | backend image, runs once | Applies database migrations and creates the public tenant, then exits | n/a |

Start-up order and health checks are described in the [Sprint 0 report](sprints/SPRINT_0.md#02-docker-compose-with-health-checks).

## 2. The path of a request

Example: the browser at `http://desirasoi.localhost` calls `GET /api/v1/orders/`.

```
1. Browser ──► proxy            Host: desirasoi.localhost, cookie (same origin, so it's sent)
2. proxy   ──► backend:8000     path starts with /api/ → backend. Host header passed through unchanged
3. backend middleware, in order:
   a. HealthCheckMiddleware     answers /api/v1/health/* immediately; otherwise passes on
   b. RequestIdMiddleware       assigns the request ID; every log line from now on carries it
   c. TenantMainMiddleware      "desirasoi.localhost" → Domain table → tenant → switch DB to schema "desirasoi"
                                unknown host → JSON 404, stop
   d. SecurityMiddleware, UtcApiMiddleware (API datetimes in UTC)
   e. session, CSRF, authentication middleware (Django). Sessions live in the public schema (ADR 0003)
   f. TenantSessionMiddleware   tenant SUSPENDED → 423; not ACTIVE → 404;
                                session made on another tenant → 401 session_tenant_mismatch;
                                older than the absolute timeout → 401; refreshes the idle timer
4. URL routing                  tenant hosts use config/urls_tenant.py; public hosts use config/urls_public.py
5. Permission classes           IsTenantMember (active membership here) → HasPermission (role has the
                                view's code) → outlet checks (AUTH_AND_PERMISSIONS.md)
6. View (thin) → service / selector → database (already scoped to the tenant's schema)
7. Response, or an error converted to the standard error format; X-Request-ID header added
```

The frontend's own pages (`/`, `/pos`, …) go from the proxy to Next.js instead. Next.js reads the hostname only to choose a layout. It never decides who may see what; the API does.

## 3. Multi-tenancy

**One database, one schema per restaurant.** A PostgreSQL schema is a named set of tables. django-tenants switches the connection's `search_path` per request, so code says `Order.objects.all()` and only ever sees the current restaurant's orders.

| Schema | Holds | Apps (`config/settings/base.py`) |
| --- | --- | --- |
| `public` | Tenants (`Client`), web addresses (`Domain`), provisioning steps (`ProvisioningEvent`), user accounts (`User`), memberships and roles per tenant (`TenantMembership`), sessions (`UserSession`), platform audit log (`SaaSAuditEvent`) | `SHARED_APPS`: `apps.shared.tenancy`, `apps.shared.identity`, `apps.shared.platform_audit` |
| one per tenant (e.g. `desirasoi`) | Everything about that restaurant. Now: outlets, areas, tables, kitchen stations, roles and their permission codes, outlet access, manager PINs, audit log, restaurant profile, tax set-up, invoice series, outlet settings, the menu, orders and kitchen tickets, idempotency records, invoices, payments, credit notes, cashier sessions. Later: stock | `TENANT_APPS`: `apps.tenant.outlets`, `apps.tenant.access`, `apps.tenant.audit`, `apps.tenant.restaurant`, `apps.tenant.menu`, `apps.tenant.idempotency`, `apps.tenant.orders`, `apps.tenant.billing`, more each sprint |

**Host → schema**

| Host | Resolves to | Status |
| --- | --- | --- |
| `localhost`, `www.localhost` | public schema; nobody signs in here | Created by `create_public_tenant` |
| `admin.localhost` | public schema; platform superadmins sign in here; superadmin API | Created by `create_public_tenant` |
| `<slug>.localhost` (e.g. `desirasoi.localhost`) | that tenant's schema, once it is ACTIVE (provisioning still running → 404; suspended → 423) | Created by provisioning (Sprint 1) |
| anything else | JSON 404, never another tenant | Done |

Browsers resolve every `*.localhost` name to your own machine, so no hosts-file changes are needed. Production uses `*.<your domain>` with a wildcard certificate.

**Isolation rules** (PRD §7.6):

- The tenant is taken only from the hostname. A tenant ID sent by the frontend is never trusted.
- Looking up an object from another tenant returns 404 (not 403), so its existence isn't revealed.
- Tenant tables never have foreign keys into the public schema. They store a user's ID as a plain value (ADR 0002).
- Cache keys include the schema name (`django_tenants.cache.make_key`), so cached data can't leak across tenants.
- Log lines include the schema (`tenant` field).
- Sessions are bound to the tenant they were created on; elsewhere they get `401 session_tenant_mismatch` (ADR 0003). Cookies are host-only as well.
- Celery tasks receive a schema name, enter it with `tenant_scope()`, and every task starts and ends on the public schema even after a crash (`config/celery.py`).
- Roles, outlet access, PINs and the audit log are tenant tables, so one restaurant's staff set-up can't touch another's (ADR 0008).
- Proven by tests ISO-1, ISO-5 and ISO-6 (`tests/test_isolation.py`), run against two real tenants on every CI run.

**Tenant lifecycle** (`Client.status`): `PENDING → PROVISIONING → ACTIVE`, then possibly `SUSPENDED`, `CANCELLED`, `PENDING_DELETION`, `DELETED`. Schemas are created by the provisioning service (`apps/shared/tenancy/services.py`), not automatically on save (`auto_create_schema = False`). It runs four recorded steps (schema, seed roles and outlet, owner, activate), so a failed set-up resumes where it stopped ([Sprint 1 report](sprints/SPRINT_1.md#11-provisioning-service-command-celery-task)).

## 4. Backend structure

```
apps/backend/
  config/
    settings/base.py      everything shared; reads .env
    settings/dev.py       DEBUG on, API docs open
    settings/test.py      fast password hashing, Celery runs tasks inline
    settings/prod.py      HTTPS cookies, HSTS, WhiteNoise for static files
    urls_public.py        routes for the public hosts
    urls_tenant.py        routes for tenant hosts
    urls_common.py        API docs + the JSON 404 catch-all, used by both
    celery.py             Celery app
  apps/shared/            public-schema apps
    tenancy/              Client, Domain, ProvisioningEvent; provisioning service, task, command;
                          superadmin API (list, provision, retry, suspend, activate)
    identity/             User, TenantMembership, UserSession + session store, tenant-binding
                          middleware, login lockout, sign-in and password endpoints
    platform_audit/       SaaSAuditEvent (append-only)
  apps/tenant/            tenant-schema apps
    outlets/              Outlet, Area, RestaurantTable, KitchenStation; their endpoints; guards.py
                          (other apps register "can't deactivate while …" checks)
    restaurant/           RestaurantProfile, TaxConfiguration, TaxCategory, TaxRate, InvoiceSeries,
                          OutletSettings; numbering, go-live checklist, seed_desi_rasoi command
    menu/                 categories, items, variants, modifier groups, OutletMenuItem (86, price,
                          station), MenuState; pricing.py, pos.py (cached POS menu), csv_import.py
    orders/               Order, OrderItem (snapshots), OrderStatusEvent, OrderNumberSequence,
                          KitchenTicket + KitchenTicketLine; services.py (state machine, KOT per
                          station, cancel/void, hold, move table), guards.py (S5/S6), floor view
    idempotency/          IdempotencyRecord; @idempotent decorator; nightly purge task
    billing/              Invoice (full snapshot), InvoiceLine, InvoiceTax; services.py (preview,
                          issue under the order + series locks, print), discount limits (ADR 0016);
                          Payment + PaymentAllocation, CashierSession + CashMovement, CreditNote +
                          CreditNoteLine; cash.py (payments, reversal, drawers), corrections.py
                          (void, credit notes from remaining buckets), money_views.py (ADR 0017)
    inventory/            units, ingredients, recipes, StockBalance + StockMovement (append-only
                          ledger); posting.py (the only way stock changes), consumption.py (sales,
                          reversals), services.py, ledger.py (reconciliation), tasks.py (digest,
                          nightly check) (ADR 0018)
    access/               catalog.py (permission codes per role), Role, RolePermission, OutletAccess,
                          ManagerPin; access context, approvals (authorize, approve_with_pin), staff endpoints, sync_roles
    audit/                TenantAuditEvent (append-only), record_event, audit endpoint
  common/                 shared building blocks: money, errors, pagination, logging, health, tasks,
                          permissions (DRF classes), append_only, csrf, request_meta,
                          tenant_tasks (tenant_scope), timezone (UTC for the API); Sprint 2: versioning
                          (lock_versioned, 409), changes (snapshot/diff for audit), india (GSTIN, state
                          codes), business_date, numbering (financial year, invoice number format); Sprint 4:
                          tax_engine (compute_bill: discounts, GST, service charge, round-off)
  tests/                  pytest suite (orders_kit.py: the shared Sprint 3 menu, floor and API helpers)
  tools/concurrency_check.py  real parallel requests against a running stack (Sprint 3 gate; invoice races since 4.2; stock since 5)
  openapi.yaml            generated API description
```

**Layering rule** (PRD §6.3). Each feature app will follow it:

| Layer | File | Contains | Never contains |
| --- | --- | --- | --- |
| Models | `models.py` | Fields and database constraints | Business rules |
| Serializers | `serializers.py` | Input validation and output shape | Multi-step logic |
| Services | `services.py` | Every operation that changes data, inside `transaction.atomic()`, with row locks where needed | HTTP details |
| Selectors | `selectors.py` | Read queries with `select_related`/`prefetch_related` and aggregation | Writes |
| Permissions | `permissions.py` | Role, outlet and object checks | Data changes |
| Views | `views.py` | Call a service or selector, return the result | Business rules |
| Tasks | `tasks.py` | Celery jobs: set tenant context, call a service | Logic of their own |

**Patterns added in Sprint 2** (details in the [Sprint 2 report](sprints/SPRINT_2.md)):

| Pattern | Where | Why |
| --- | --- | --- |
| Optimistic locking | `common/versioning.py`: `lock_versioned(qs, public_id, version)` locks the row and compares `version`; `bump_and_save` | Two people editing the same item get `409 concurrent_update` instead of silently overwriting each other |
| Before/after audit | `common/changes.py`: `snapshot()` before, `diff()` after, passed to `record_event(**changed)` | Every settings and menu change shows exactly what changed |
| Defaults by data migration | `restaurant/migrations/0002_tenant_defaults.py` (tenant-wide), `ensure_outlet_setup(outlet)` (per outlet) | New and existing tenants get the same defaults by the same path ([ADR 0013](ADR/0013-setup-defaults-and-go-live.md)) |
| Guard registry | `apps/tenant/outlets/guards.py` | Lets Sprint 3 block "deactivate outlet" or "remove table" while orders are open, without the outlets app importing orders |
| Cached POS menu | `apps/tenant/menu/pos.py`: one JSON per outlet in Redis, key `posmenu:<schema>:<outlet>:<menu revision>:<business date>`, with an ETag | The POS polls often; any menu change bumps `MenuState.revision`, so the cache can't go stale ([ADR 0011](ADR/0011-menu-pricing-variants-stations.md) for prices) |
| Number allocation | `allocate_number()` locks the `InvoiceSeries` row inside the issuing transaction | Unique, gap-free invoice numbers per outlet and financial year ([ADR 0012](ADR/0012-invoice-numbering.md)) |

**Patterns added in Sprint 3** (details in the [Sprint 3 report](sprints/SPRINT_3.md)):

| Pattern | Where | Why |
| --- | --- | --- |
| Idempotent actions | `@idempotent()` on view methods (`apps/tenant/idempotency/decorators.py`); the client makes the key when the person starts the action | A retried "send to kitchen" or "void" never runs twice ([ADR 0014](ADR/0014-idempotency-keys.md)) |
| Approve, then lock | The view calls `authorize()` (PIN check, counted) before the service opens its transaction; the service locks the order and re-checks the status the view saw | A wrong PIN is counted even though the action fails; a decision made on one state can't apply to another |
| Derived status | `services.refresh_ready()` sets READY from the tickets in the same transaction as the ticket change | The kitchen screen and the order status can't disagree ([ADR 0015](ADR/0015-orders-and-kot.md)) |
| Lock order, then ticket | `set_ticket_status` locks the order row first, then the ticket | Two cooks on two tickets of one order can't deadlock; two taps on one ticket: the second gets 409 |
| Snapshots on lines | `OrderItem` copies name, variant, modifiers, price, tax category, HSN/SAC and station | A later menu change never alters an order already taken |
| Partial unique indexes | One open order per table; one order number per outlet and business date; one `(order_source, source_ref)` | The database, not just the code, stops two waiters opening one table |

**Patterns added in Sprint 5** (details in the [Sprint 5 report](sprints/SPRINT_5.md)):

| Pattern | Where | Why |
| --- | --- | --- |
| Append-only ledger plus a locked balance | `inventory/posting.py`: balances locked in ingredient order, one movement per line | Parallel sales are exact and can't deadlock; every balance can be re-derived ([ADR 0018](ADR/0018-inventory-ledger-and-consumption.md)) |
| Reverse from the ledger | `consumption.after_cancel` reverses what the line actually posted | A recipe edited after the sale changes nothing about it |
| Setting snapshot | `Order.consumption_trigger_snapshot` | Changing a setting never double-posts or skips an open order |

## 5. Frontend structure

```
apps/frontend/
  app/
    layout.tsx            root HTML, Inter font, global CSS
    globals.css           design tokens (Tailwind @theme)
    (auth)/               sign-in pages, no session: login, forgot-password, reset-password
    (tenant)/             tenant screens: SessionProvider + app shell around every page
      layout.tsx
      page.tsx            Overview (sales overview or a welcome, by permission)
      settings/           go-live checklist, profile, outlets, floor, tax, invoices (settings.manage)
      menu/               items, availability, categories, modifiers, import
      pos/                order taking (orders.create or billing.settle)
      orders/             orders queue: open, ready, on hold, finished (orders.view); Bill, Take payment (billing.settle)
      bills/              bills history: reprint, take payment, reverse, void, refund (billing.settle)
      cash/               cash drawer: open, pay in/out, count and close (cash_session.own / .manage)
      kitchen/            kitchen display, polls every 5 s (kitchen.view)
      inventory/          stock, ingredients, recipes, movements, receive, wastage, adjustments, counts (inventory.*)
  components/
    settings/             one component per settings screen; SettingsPage (permission gate), SettingsNav
    menu/                 MenuItems + ItemEditor, AvailabilityGrid, CategoriesEditor,
                          ModifierGroupsEditor, MenuImport, MenuPage, MenuNav
    pos/                  PosScreen (cart, send, hold), MenuGrid, ItemOptions (variants, modifiers),
                          TablePicker (floor)
    orders/               OrdersQueue + order panel, CancelOrderDialog (cancel / void / line, PIN),
                          ApprovalFields, useOutletChoice
    kitchen/              KitchenDisplay, KotSlip + PrintKotButton (58/80 mm print view)
    billing/              BillDialog (preview, discount, complimentary, PIN, issue, then payment),
                          BillSlip + PrintBillButton + BillPaperPicker (58/80 mm/A4 print view),
                          PaymentForm + PaymentDialog (split, change, opens the drawer), Corrections
                          (void, reverse, refund dialogs), CreditNoteSlip, BillsHistory, CashDrawer
    inventory/            StockScreen, Ingredients, Recipes, Movements, ReceiveGoods, StockOut (wastage
                          and adjustments), StockCounts, InventoryPage + InventoryNav
    auth/                 AuthFrame (restaurant-branded card), LoginForm, ForgotPasswordForm,
                          ResetPasswordForm, FormError
    session/              SessionProvider (useSession, useCan), RequirePermission, StatusScreen
    layout/               AppShell, TenantShell, Sidebar, Topbar, UserMenu, DateChip
    overview/             Overview, LowStock
    ui/                   Card, EmptyState, Button, TextField, Forbidden, ApiErrorState; Sprint 2:
                          Panel (<dialog>), SelectField, Toggle, Badge, Notice, SubNav, PageSection
  lib/
    data/useApiData.ts    load one resource in a client component (keeps old data while reloading)
    data/useSave.ts       run a save: busy flag, field errors, friendly 409 handling
    data/usePolling.ts    re-read a resource every N seconds; pauses when hidden; offline flag
    data/useOnline.ts     the browser's online/offline state (POS connection dot)
    orders/api.ts         typed order, floor and kitchen calls; orders/cart.ts the POS cart
                          (price preview, localStorage draft, pending idempotency keys);
                          orders/kitchen.ts next step and age colours of a ticket
    settings/api.ts       typed settings calls; menu/api.ts, menu/form.ts the same for the menu
    inventory/api.ts      typed inventory calls, quantity and cost formatting, receipt line maths
    india.ts              state codes for GSTIN and address forms
    api/client.ts         the only way to call the API
    api/errors.ts         ApiError
    api/schema.d.ts       generated from openapi.yaml; never edit by hand
    auth/api.ts           login, logout, me, tenant context, password reset calls
    auth/permissions.ts   permission-set helpers (canAny)
    auth/redirect.ts      safe ?next= handling
    money.ts              paise BigInt maths and ₹ formatting
    idempotency.ts        idempotency keys
    format/date.ts        dates and times in the outlet time zone
    branding.ts           tenant branding type, neutral default, mapping from the API
    nav.ts                sidebar items with the permission codes that show them
```

Next.js 16 runs with **Cache Components** on: pages are prerendered where possible, and anything that depends on the request or the current time must sit inside a `<Suspense>` boundary (see `Topbar` → `DateChip`, and the forms that read `?next=` or `?token=`). Who is signed in is loaded in the browser, not on the Next.js server ([ADR 0010](ADR/0010-frontend-session-in-browser.md)). Screens that edit one object (a menu item, an outlet) open it in a `Panel` dialog instead of a `/menu/[id]` route, so every page stays static and prerendered. Read `node_modules/next/dist/docs/` before using an unfamiliar Next.js API; version 16 differs from older guides.

## 6. Configuration and secrets

- Every setting comes from environment variables, loaded from `.env` by Docker Compose. `.env` is git-ignored; [`.env.example`](../.env.example) documents every variable.
- The frontend receives only public values (`NEXT_PUBLIC_*`). Secrets never reach the browser.
- The session cookie is HttpOnly (JavaScript can't read it) and host-only (never sent to another subdomain).
- Sprint 1 settings in `.env`: `SESSION_IDLE_TIMEOUT_SECONDS` (default 12 h) and `SESSION_ABSOLUTE_TIMEOUT_SECONDS` (default 7 days); `APP_SCHEME` and `APP_PORT` build the links in emails sent from background jobs (e.g. the owner's set-password email at provisioning). Password hashing is Argon2.
- Login lockout counters live in the Redis cache (losing them on a Redis restart only resets the count). Manager-PIN lockout lives in the database because it must survive restarts (ADR 0009).

## 7. Observability

- Backend logs are one JSON object per line with `ts`, `level`, `logger`, `message`, `request_id` and `tenant`, plus `method`, `path`, `status` and `duration_ms` for each request. View them with `docker compose logs -f backend`.
- The proxy logs every request as JSON.
- Every API response carries `X-Request-ID`, and every error body contains `request_id`. Searching the logs for it finds everything that request did.
- *Planned:* error tracking (Sentry, `SENTRY_DSN`), metrics and alerts (Sprint 6).
