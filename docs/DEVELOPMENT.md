# Development guide

How to set up a machine, run the system, run the checks, add code, and fix the usual problems.

## What you need

- **Docker Desktop** (Compose v2). Enough to run the whole stack.
- **Node.js 22.12+ and pnpm 10** for working on the frontend natively (lint, tests, type check, `pnpm dev`). Node 24 is what CI and Docker use.
- **uv** only if you want to run backend commands outside Docker. Inside Docker needs nothing extra.
- Git. The repo forces LF line endings (`.gitattributes`); keep it that way.

## First run

```sh
git clone https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git
cd Resturant-Mangement-Pragyan
cp .env.example .env
```

Edit `.env` and replace every `change-me`:

- `DJANGO_SECRET_KEY`: a long random string, e.g. `python -c "import secrets; print(secrets.token_urlsafe(50))"` or `openssl rand -base64 48`.
- `POSTGRES_PASSWORD`, and **the same password** inside `DATABASE_URL`.
- `S3_SECRET_KEY`: any random string.

Then:

```sh
docker compose up -d --build --wait     # first build takes a few minutes
sh scripts/smoke.sh                     # five "ok" lines means everything works
```

Open http://localhost (app) and http://localhost/api/v1/docs/ (API docs). Port 80 busy? Set `PROXY_HTTP_PORT=8080` in `.env`, run `docker compose up -d`, then use http://localhost:8080 and `BASE=http://localhost:8080 sh scripts/smoke.sh`.

## Restaurants and accounts in development

A fresh stack has no restaurants, so every `<name>.localhost` answers 404. Create the two used throughout the docs and tests:

```sh
docker compose exec backend python manage.py provision_tenant --slug desirasoi \
    --name "Desi Rasoi" --owner-email owner@desirasoi.test --owner-password dev-owner-pass-123
docker compose exec backend python manage.py provision_tenant --slug testcafe \
    --name "Test Cafe" --owner-email owner@testcafe.test --owner-password dev-owner-pass-123
docker compose exec backend python manage.py seed_desi_rasoi   # profile, floor, tax, menu, ingredients, recipes, stock
SMOKE_PASSWORD=dev-owner-pass-123 sh scripts/smoke.sh      # eighteen "ok" lines
```

`seed_desi_rasoi` sets up the Desi Rasoi demo:
- the outlet "Vijaynagar" with invoice prefix `DRV`;
- two areas with 12 tables;
- Tandoor and Beverages stations;
- the 9 PRD menu items with modifiers;
- 21 ingredients, a recipe for every item, opening stock and reorder levels.

Run it as often as you like; a second run changes nothing. The legal name, GSTIN, FSSAI and phone are **placeholders**, so the go-live checklist at http://desirasoi.localhost/settings stays red on purpose. Replace them in Settings → Business profile.

Then sign in at http://desirasoi.localhost/login. `--owner-password` is for development only. Without it the owner gets a "set your password" email; open it in Mailpit at http://localhost:8025. Add `--outlet-name "Vijaynagar"` to name the first outlet. Running the command again for the same slug resumes a set-up that failed half-way.

**Platform superadmin** (for the `/api/v1/superadmin/…` API on `admin.localhost`):

```sh
docker compose exec backend python manage.py shell -c \
  "from apps.shared.identity.models import User; User.objects.create_superuser('you@example.com', 'a-long-dev-password')"
```

### Try it with different roles

Staff are added through the API (there is no staff screen yet). As the owner, with `curl`:

```sh
H=desirasoi.localhost; B=http://localhost/api/v1
curl -s -c jar -H "Host: $H" $B/auth/csrf > /dev/null
T=$(awk '$6=="csrftoken"{print $7}' jar)
curl -s -b jar -c jar -H "Host: $H" -H "X-CSRFToken: $T" -H "Content-Type: application/json" \
  -d '{"email":"owner@desirasoi.test","password":"dev-owner-pass-123"}' $B/auth/login > /dev/null
T=$(awk '$6=="csrftoken"{print $7}' jar)                      # login issues a new CSRF token
curl -s -b jar -H "Host: $H" $B/outlets/                       # copy the MAIN outlet's public_id
curl -s -b jar -H "Host: $H" -H "X-CSRFToken: $T" -H "Content-Type: application/json" \
  -d '{"email":"cashier@desirasoi.test","full_name":"Asha Cashier","role":"CASHIER","outlet_ids":["<public_id>"]}' \
  $B/members/
```

The same session works for every other endpoint. Writes to editable objects send the `version` you read. For example, to mark Masala Dosa sold out and then change its price:

```sh
curl -s -b jar -H "Host: $H" "$B/menu/items/?search=MD"           # note public_id and version
curl -s -b jar -H "Host: $H" -H "X-CSRFToken: $T" -H "Content-Type: application/json" -X PATCH \
  -d '{"outlet":"<outlet public_id>","is_available":false}' $B/menu/items/<item public_id>/availability
curl -s -b jar -H "Host: $H" -H "X-CSRFToken: $T" -H "Content-Type: application/json" -X PATCH \
  -d '{"version":<version>,"base_price":"160.00"}' $B/menu/items/<item public_id>/
curl -s -b jar -H "Host: $H" "$B/audit/events/?action=menu.price_changed"   # before/after, who, when
```

The new person gets a "set your password" email in Mailpit. Its link opens `/reset-password` on their restaurant's address. Roles are OWNER, ADMIN, MANAGER, CASHIER, KITCHEN, WAITER and INVENTORY. Every role except OWNER and ADMIN needs `outlet_ids`. What each role may do is in the build plan §3 and in [AUTH_AND_PERMISSIONS.md](AUTH_AND_PERMISSIONS.md).

**Take an order (Sprint 3).** In the browser, sign in as the owner (or a cashier or waiter) and open **POS**:
1. Pick a table, tap items, and tap **Send to kitchen**.
2. Open **Kitchen** in a second window or on a second device, and tap **Start**, **Ready** and **Bump**. The order follows in **Orders**: Placed → Preparing → Ready, then **Mark served** in its panel.

With `curl` (same session as above; every write that reaches the kitchen needs an `Idempotency-Key`):

```sh
O=$(uuidgen)                                                     # the POS makes the order id
curl -s -b jar -H "Host: $H" -H "X-CSRFToken: $T" -H "Content-Type: application/json" \
  -d "{\"public_id\":\"$O\",\"outlet\":\"<outlet public_id>\",\"order_type\":\"TAKEAWAY\"}" $B/orders/
curl -s -b jar -H "Host: $H" -H "X-CSRFToken: $T" -H "Content-Type: application/json" \
  -d '{"version":1,"add":[{"menu_item":"<item public_id>","quantity":"2"}]}' $B/orders/$O/items/
curl -s -b jar -H "Host: $H" -H "X-CSRFToken: $T" -H "Content-Type: application/json" \
  -H "Idempotency-Key: $(uuidgen)" -d '{"version":2}' $B/orders/$O/place     # order_no + KOTs
curl -s -b jar -H "Host: $H" "$B/kitchen/tickets/?order=$O"                  # what the kitchen sees
```

**Two devices at once (the Sprint 3 gate).** `tools/concurrency_check.py` fires real parallel requests at the running stack. It places 20 orders together, places one order 5 times with one key, taps Ready twice on one ticket, and opens one table twice. It then cancels everything it made. Later sprints added bills, payments and, in Sprint 5, 100 sales of one item placed at once, which must move stock exactly (`--consumptions 0` skips it):

```sh
docker compose exec -T backend python tools/concurrency_check.py --serve 3 --password dev-owner-pass-123
```

`manage.py check_stock_ledger` (all tenants, or `--slug`) compares every stock balance with the sum of its movements and fails if any differ.

Keep `--serve 3`. The development backend runs one gunicorn worker to save memory, and one worker handles requests one at a time, so the races would never happen. `--serve 3` starts a second gunicorn inside the container (3 workers × 4 threads, port 8001), tests that, and stops it.

## Daily work

**Backend.** `apps/backend/` is mounted into the containers and gunicorn reloads when files change, so edit and refresh. Run backend tools inside the container:

```sh
docker compose exec backend <command>
```

**Frontend.** The `frontend` container is a production build, so changes need a rebuild: `docker compose up -d --build frontend`. For hot reload instead:

```sh
cd apps/frontend && pnpm install && pnpm dev     # serves on :3000
# in .env: FRONTEND_UPSTREAM=host.docker.internal:3000, then:
docker compose up -d proxy
```

Now http://localhost serves your live dev server and `/api` still goes to the backend container. (Not possible on machines where Windows Application Control blocks Next's native compiler; see Troubleshooting.)

**Useful commands**

```sh
docker compose ps                          # status and health of every service
docker compose logs -f backend worker      # follow logs (JSON lines)
docker compose exec backend python manage.py shell
docker compose exec db psql -U app restaurant
docker compose down                        # stop (data kept)
docker compose down -v                     # stop and DELETE database + storage data
```

## Run the checks

These are exactly what CI runs. Run them before pushing.

```sh
# Backend
docker compose exec backend ruff check .
docker compose exec backend ruff format --check .        # `ruff format .` fixes formatting
docker compose exec backend mypy .
docker compose exec backend python manage.py check
docker compose exec backend python manage.py makemigrations --check --dry-run
docker compose exec backend pytest                       # add --cov=common --cov=apps for coverage
docker compose exec -T backend python tools/concurrency_check.py --serve 3 --password <owner password>   # needs the seed

# Frontend (from apps/frontend)
pnpm lint
pnpm typecheck
pnpm test
pnpm build                                               # or: docker compose build frontend

# Whole stack
sh scripts/smoke.sh
# End to end in Chrome (from apps/frontend; needs the stack, the Desi Rasoi seed and Google Chrome)
E2E_PASSWORD=<owner password> pnpm e2e                  # order -> KOT -> bill -> split pay -> print
```

The e2e test uses the installed Google Chrome (`channel: "chrome"`), so `playwright install` is not needed. Set `E2E_CHANNEL=msedge` for Edge, or `E2E_BASE` for another host. It is not in CI yet: CI has no running stack. Each run leaves one paid takeaway order, and opens the owner's cash drawer if none is open.

Backend tests use the real PostgreSQL and Redis from the stack, so it must be running. pytest always uses `config.settings.test`, even though `.env` says `dev`.

## API schema and frontend types

After changing any endpoint, serializer or response:

```sh
docker compose exec backend python manage.py spectacular --urlconf config.urls_tenant \
    --file openapi.yaml --validate --fail-on-warn
cd apps/frontend && pnpm gen:api
```

Commit `apps/backend/openapi.yaml` and `apps/frontend/lib/api/schema.d.ts` together with the change. CI fails if they're out of date.

## Adding code

### A new backend app

1. Decide where its tables live:
   - **Tenant data** (anything about one restaurant: menu, orders, stock) → `apps/tenant/<name>/`, add `"apps.tenant.<name>"` to `TENANT_APPS`.
   - **Platform data** (tenants, accounts, subscriptions) → `apps/shared/<name>/`, add it to `SHARED_APPS`.
2. Create `__init__.py` and `apps.py` (set `name = "apps.tenant.<name>"` and a short `label`), then models.
3. `docker compose exec backend python manage.py makemigrations <label>`
4. Apply: `migrate_schemas --shared` for shared apps, `migrate_schemas` for tenant apps (or restart the stack; the `migrate` service runs both).
5. Only create an app when a sprint needs it. No empty placeholder apps.

Tenant models must not have foreign keys to `identity.User` or any other public model. Store `user_id` as a plain value (ADR 0002).

### A new endpoint (checklist)

- [ ] Business logic in `services.py` inside `transaction.atomic()`; lock rows with `select_for_update()` when changing state
- [ ] Reads in `selectors.py`
- [ ] Serializer for input validation and output shape; money fields as `DecimalField` (sent as strings automatically)
- [ ] Thin view with `permission_classes = [IsTenantMember, HasPermission]` and a `required_permission` code (see [AUTH_AND_PERMISSIONS.md](AUTH_AND_PERMISSIONS.md#3-protecting-an-endpoint))
- [ ] Outlet data: lists through `filter_by_outlets`, single objects through `OutletObjectPermission`, writes through `check_outlet`
- [ ] Actions needing a manager call `authorize()` and store actor + approver
- [ ] Expected failures raise `ApiError(ErrorCode.…, "message")`, never return ad-hoc error dicts
- [ ] Lists use the default pagination (or `LedgerCursorPagination` for ledgers)
- [ ] Writes that create money or stock records require an idempotency key (from Sprint 3)
- [ ] `get_queryset` returns `Model.objects.none()` when `getattr(self, "swagger_fake_view", False)` (schema generation has no signed-in user)
- [ ] Tests: happy path, each error code, other-tenant access → 404, and the endpoint added to `ENDPOINTS` in `tests/test_role_matrix.py` (a guard test fails otherwise)
- [ ] Regenerate `openapi.yaml` and `schema.d.ts`
- [ ] Audit event (`record_event`) for anything in build plan §6.10, with before/after from `snapshot()`/`diff()` (`common/changes.py`)
- [ ] Editable objects: a `version` field; updates use `lock_versioned()` and `bump_and_save()` (`common/versioning.py`)
- [ ] Response serializer fully read-only, separate input serializer (keeps the generated types exact)
- [ ] Anything that changes the menu calls `bump_menu_revision()`; anything that creates an outlet calls `ensure_outlet_setup()`
- [ ] A rule that must wait for a later module ("not while orders are open") registers a guard in `apps/tenant/outlets/guards.py`

### Frontend code

- Call the API only through `apiFetch` in `lib/api/client.ts`. Pass an `idempotencyKey` for important writes, created when the user starts the action.
- Pages inside `app/(tenant)/` can use `useSession()` and `useCan("code")`. Use them to hide what the role can't use, and still show `<ApiErrorState>` for a 403. Give new nav items an `anyOf` list of permission codes in `lib/nav.ts`.
- 401s are handled for you: the SessionProvider sends the user to `/login?next=…`.
- Use the generated types from `lib/api/schema.d.ts`.
- Money: `parseMoney` / `formatINR` / `addMoney` / `lineAmount` from `lib/money.ts`. Never `Number()` or `parseFloat()` on money.
- Use design-token classes (`bg-green`, `text-muted`, `rounded-card`, `shadow-card`) rather than raw colours.
- Anything that reads the current time or request data in a component needs a `<Suspense>` boundary (Next.js Cache Components).
- Every data view needs loading, empty and error states.
- Load data with `useApiData(path)` and save with `useSave().run(fn, {success, onConflict})` (`lib/data/`). Pass the object's `version` on every update and reload on conflict.
- Keep pages static: edit single objects in a `Panel` dialog rather than adding a dynamic `[id]` route.

## Git and CI

- Default branch `main`. CI (`.github/workflows/ci.yml`) runs on pushes to `main` and on pull requests: backend checks, frontend checks, then the full stack in Compose with the smoke test.
- Never commit `.env`, `node_modules/` or generated build output; `.gitignore` covers these.
- After a sprint gate, record the real command output in [BUILD_STATUS.md](BUILD_STATUS.md). Every change from the PRD gets an ADR in [ADR/](ADR/).

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `An Application Control policy has blocked this file` when running Python or `next build` / `next dev` on Windows | A Windows security policy blocks native DLLs. Run the backend and frontend build in Docker (`docker compose exec backend …`, `docker compose build frontend`). Frontend lint, typecheck and tests still work natively |
| `docker compose up` fails: `set POSTGRES_PASSWORD in .env` (or `S3_*`) | `.env` is missing or still has blanks; copy `.env.example` and fill it in |
| Backend unhealthy; logs show `password authentication failed` | The password in `DATABASE_URL` differs from `POSTGRES_PASSWORD`. Fix `.env`. If you changed the password after the first start, the old one is stored in the volume: `docker compose down -v` (deletes data) and start again |
| Port 80 already in use | Set `PROXY_HTTP_PORT=8080` in `.env` |
| `http://something.localhost` returns `{"error": {"code": "not_found", …}}`, or the app says "No restaurant at this address" | There's no ACTIVE tenant with that address. Provision it (see [above](#restaurants-and-accounts-in-development)); a tenant whose provisioning failed also answers 404 until `provision_tenant --slug …` is run again |
| Login answers `403` with `details.reason: "csrf"` | No CSRF cookie yet. Call `GET /api/v1/auth/csrf` first (the web app does this itself), and send the cookie's value as `X-CSRFToken` |
| Login answers `429` even with the right password | 5 failures in 15 minutes lock that email and that IP for 15 minutes. Wait, or in development clear the cache: `docker compose exec redis redis-cli -n 1 FLUSHDB` |
| Signed-in user suddenly gets sent to the login page | Expected after their role was changed, they were deactivated, their password was reset, or 7 days passed since sign-in |
| A new permission code doesn't apply to an existing tenant | Roles are copied into each tenant at provisioning. Run `docker compose exec backend python manage.py sync_roles` |
| `http://localhost` (no restaurant) can't sign anyone in | By design: staff sign in on their restaurant's address, platform superadmins on `admin.localhost` |
| `409 concurrent_update` when saving | Someone (or another tab) saved the object after you loaded it. Reload, re-apply, save; the screens do this for you |
| `seed_desi_rasoi` says the tenant doesn't exist | Provision `desirasoi` first (above), then run the seed |
| Go-live checklist stays red after seeding | Expected: placeholders, tax verification and a manager PIN are left for a person to do |
| The POS menu didn't change after editing the database by hand | The menu is cached per revision. Edits through the API or services bump the revision; after a manual SQL change, clear the cache: `docker compose exec redis redis-cli -n 1 FLUSHDB` (development only) |
| `pnpm typecheck` keeps failing after you fixed the error | Stale cache: delete `apps/frontend/tsconfig.tsbuildinfo` |
| Frontend change doesn't show at http://localhost | The container is a production build: `docker compose up -d --build frontend`, or use hot reload (above) |
| CI fails at "OpenAPI schema is current" or "API types match" | Regenerate both files (see above) and commit them |
| A Celery task sent from `python -c` never runs | Plain Python doesn't load the project's Celery app. Use `python manage.py shell -c "…"` or call it from Django code |
| Shell script fails in a container with `\r: not found` | The file has Windows (CRLF) line endings. Keep `.gitattributes`, commit or stash your work, then re-checkout that file: `git checkout -- path/to/script.sh` |
