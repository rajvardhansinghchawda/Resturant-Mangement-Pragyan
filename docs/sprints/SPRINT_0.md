# Sprint 0 report: Foundation

| | |
| --- | --- |
| Sprint | 0, Foundation (build plan §4, PRD Milestones 0–1) |
| Dates | 2026-12-08 |
| Goal | A runnable, tested skeleton of the whole system that every later sprint builds on. No restaurant features yet. |
| Gate | `docker compose up` from a clean checkout passes every health check; lint, type check and tests run in CI |
| Result | **Everything built and verified locally. On GitHub the frontend CI job passed; the backend job failed to start (wrong action tag, now fixed but not yet pushed).** One push away from a fully closed gate; see [What is not done](#9-what-is-not-done) |

---

## 1. What Sprint 0 is for

Phase 1 of Restaurant OS is a point-of-sale system: orders, kitchen tickets, GST bills, payments, stock and reports. Before any of that can be written, the project needs:

- a place for the code to live, with a fixed layout;
- every service it depends on (database, cache, job queue, file storage, email) running the same way on every machine;
- the multi-tenant database set up, because it can't be added later;
- shared building blocks that every feature uses (money maths, error messages, pagination, logging);
- automatic checks that catch mistakes before they reach a restaurant.

Sprint 0 delivers exactly that. When you open the app now you see an empty dashboard inside the app shell. That's expected: features start in Sprint 1.

---

## 2. The result in one picture

```
Browser ── http://localhost  or  http://<restaurant>.localhost
   │
   ▼
proxy (Caddy) ──── /api/*  ──►  backend (Django)  ──►  db (PostgreSQL 18)
   │                               │      │
   │                               │      └──────────►  redis (Redis 8)
   └──── everything else ──►  frontend (Next.js)
                                   │
            worker + beat (Celery) ┘  use the backend code; take jobs from Redis
            storage (SeaweedFS, S3-compatible)  ── files (menu images, exports) later
            mailpit ── catches outgoing email in development (UI on :8025)
            migrate ── runs once at start-up: database migrations + public tenant
```

All ten services start with one command and report healthy within about a minute. See [ARCHITECTURE.md](../ARCHITECTURE.md) for the details.

---

## 3. What was built, task by task

### 0.1 Repository skeleton, `.env.example`, README

**What:** One repository ("monorepo") holding the backend, frontend, infrastructure and docs.

```
apps/backend/     Django API
apps/frontend/    Next.js web app
infra/proxy/      Caddy configuration
docs/             these documents, ADRs, build status
scripts/          smoke test
.github/          CI workflow
```

**Why:** One repo means one version of the truth. A change to the API and the matching change to the frontend go in together.

**Configuration:** All settings and secrets come from a `.env` file that is never committed. [`.env.example`](../../.env.example) lists every variable with a safe example and a comment. The repo also has `.gitattributes` (forces LF line endings, because Windows CRLF breaks shell scripts inside Linux containers), `.editorconfig` and `.gitignore`.

### 0.2 Docker Compose with health checks

**What:** [`docker-compose.yml`](../../docker-compose.yml) defines ten services: `proxy`, `backend`, `frontend`, `db`, `redis`, `worker`, `beat`, `storage`, `mailpit`, and a one-shot `migrate`.

**Why:** Every developer and the CI server run the identical stack, so "works on my machine" problems don't happen. The same layout is the starting point for a single-server production deployment.

**How it starts, in order:**

1. `db` and `redis` start and wait until they answer (`pg_isready`, `redis-cli ping`).
2. `migrate` runs the database migrations for the public schema and all tenant schemas, then runs `create_public_tenant`, and exits with code 0.
3. Only then do `backend`, `worker` and `beat` start. This order guarantees they never see a half-migrated database.
4. `proxy` starts last, once `backend` and `frontend` are healthy.

**Health checks** (Docker restarts or flags a service that fails these):

| Service | Check |
| --- | --- |
| proxy | `GET /healthz` returns `ok` |
| backend | `GET /api/v1/health/ready` checks PostgreSQL and Redis |
| frontend | `GET /` returns 200 |
| db | `pg_isready` |
| redis | `redis-cli ping` |
| worker | `celery inspect ping` gets a `pong` |
| beat | its process is still alive |
| storage | SeaweedFS `/cluster/healthz` |
| mailpit | `/livez` |

**Security choices:** only the proxy (port 80) and the Mailpit UI (port 8025) are reachable from the host. The database, Redis and storage are reachable only inside Docker's private network.

**Deviation:** the plan says MinIO for file storage, but MinIO stopped publishing its Docker images in 2025. We use SeaweedFS, which speaks the same S3 protocol ([ADR 0007](../ADR/0007-dev-object-storage.md)).

### 0.3 Django, DRF and django-tenants

**What:** The backend project in [`apps/backend/`](../../apps/backend/), configured for schema-per-tenant multi-tenancy.

**How multi-tenancy works:**

- Each restaurant gets its own PostgreSQL **schema**: a separate set of tables inside the same database. Desi Rasoi's orders live in schema `desirasoi`; another restaurant's live in its own schema. One restaurant's query physically can't touch another's tables.
- The **public schema** holds what is shared: the list of tenants (`Client`), their web addresses (`Domain`) and user accounts (`User`).
- On every request, `django-tenants` reads the **hostname** (`desirasoi.localhost`), looks it up in the `Domain` table and switches the database connection to that tenant's schema. The frontend can't choose a tenant by sending an ID; only the hostname counts.
- An unknown hostname gets a `404` that looks exactly like any other `404`, so outsiders can't probe which restaurants exist. It never falls back to a default tenant.

**What exists now:**

| Piece | File | Notes |
| --- | --- | --- |
| Settings | [`config/settings/`](../../apps/backend/config/settings/) | `base.py` (shared), `dev.py`, `test.py`, `prod.py` |
| Tenant + domain models | [`apps/shared/tenancy/models.py`](../../apps/backend/apps/shared/tenancy/models.py) | `Client` with a lifecycle `status` (PENDING → PROVISIONING → ACTIVE → …) and `slug`; `Domain` |
| `create_public_tenant` command | [`…/commands/create_public_tenant.py`](../../apps/backend/apps/shared/tenancy/management/commands/create_public_tenant.py) | Creates the public tenant and the `localhost`, `www.localhost` and `admin.localhost` domains. Safe to run any number of times |
| User model | [`apps/shared/identity/models.py`](../../apps/backend/apps/shared/identity/models.py) | One global user table, log-in by email |
| URL routes | `config/urls_public.py`, `config/urls_tenant.py` | Public hosts and tenant hosts get different route lists |

**Why the user model already exists:** the plan schedules users for Sprint 1, but Django can't switch to a custom user model after the first migration has run. So it was created now, with only the fields that won't change: email (trimmed, lowercased, unique regardless of case), name, active flag, platform-admin flag. Memberships, roles and log-in come in Sprint 1 ([ADR 0002](../ADR/0002-identity-model.md)).

**Why Django's admin site is not installed:** its log table has a foreign key to the user table. In a tenant schema that would be a link across schemas, which the design forbids.

### 0.4 Next.js app, design tokens, app shell

**What:** The web app in [`apps/frontend/`](../../apps/frontend/): Next.js 16 with the App Router, TypeScript in strict mode, and Tailwind CSS 4.

**Design tokens:** colours, corner radii, shadow and font from the Desi Rasoi demo (as recorded in PRD §5.5) are defined once in [`app/globals.css`](../../apps/frontend/app/globals.css), e.g. `ink #172b2b`, `green #155e4b`, `sidebar #123d32`, radii 16/10/9 px, Inter font, 14 px base size. Components use them by name (`bg-sidebar`, `text-muted`, `rounded-card`), so a colour changes in one place.

**App shell** ([`components/layout/`](../../apps/frontend/components/layout/)):

- `Sidebar`: restaurant initial and name, and navigation grouped into *Workspace* and *Insights*. Modules not built yet (Orders, POS, Kitchen, …) show greyed out with a "Soon" tag instead of linking to empty pages.
- `Topbar`: breadcrumb ("Workspace / Overview"), page title, today's date in the outlet's time zone.
- `AppShell`: puts them together and handles mobile. Below 760 px the sidebar becomes a slide-in drawer with a menu button; below 1050 px it narrows.
- The overview page shows an empty state ("No sales yet today") rather than fake numbers.

**Branding rule:** the restaurant name, initial and accent colour must come from the tenant's settings, never from code (PRD §5.5). Until the tenant-settings endpoint exists (Sprint 1), the shell shows a neutral "Restaurant OS". A test checks that "Desi Rasoi" and "Interactive demo" never appear as hard-coded text.

### 0.5 Shared building blocks (`common/`)

These small modules are used by every future feature, so they were built and tested first.

| Module | What it does | Why it matters |
| --- | --- | --- |
| [`common/money.py`](../../apps/backend/common/money.py) | `Decimal`-only maths with half-up rounding; **rejects floats outright**; `format_inr` gives Indian grouping (`₹1,23,456.00`); `round_to_step` for bill round-off; `MoneyField`/`QuantityField`/`RateField` so every model uses the same precision (12,2 / 14,3 / 7,4) | Floats get money wrong (`0.1 + 0.2 = 0.30000000000000004`). A GST bill must be exact to the paisa |
| [`lib/money.ts`](../../apps/frontend/lib/money.ts) (frontend) | The same rules in the browser, using whole paise as `BigInt` | The cart preview must match the server's total exactly |
| [`common/errors.py`](../../apps/backend/common/errors.py) | One error format for the whole API: `{"error": {"code", "message", "details", "request_id"}}`; a list of all error codes with their HTTP status; translation of every Django/DRF error into that format | The frontend handles every failure the same way, and support can trace any error by its `request_id` |
| [`common/pagination.py`](../../apps/backend/common/pagination.py) | Page-number lists (25 per page, max 100) and cursor lists for ledgers (50, max 200) | No list endpoint can return a million rows and slow a busy POS. A test walks every route to enforce this |
| [`common/logging.py`](../../apps/backend/common/logging.py) | Gives every request an ID (or accepts a valid `X-Request-ID`), returns it in the response, and adds it plus the tenant schema to every JSON log line | A complaint like "my bill failed at 9:14" can be traced in the logs |
| [`common/health.py`](../../apps/backend/common/health.py) | `/api/v1/health/live` and `/api/v1/health/ready` | Docker, the proxy and monitoring know whether the backend can serve |
| [`lib/api/client.ts`](../../apps/frontend/lib/api/client.ts) (frontend) | The only way the frontend calls the API: adds the CSRF token and idempotency key, turns errors into an `ApiError`, and retries on network trouble, **but only when a retry can't create a duplicate** (reads, or writes that carry an idempotency key) | Restaurant Wi-Fi is flaky. A retried "take payment" must never charge twice |
| [`lib/idempotency.ts`](../../apps/frontend/lib/idempotency.ts), [`lib/format/date.ts`](../../apps/frontend/lib/format/date.ts) | Idempotency key helper; dates as `08 Dec 2026` and times as `07:05 pm` in the outlet time zone | Consistent display; correct date after midnight |

### 0.6 API schema and generated frontend types

**What:** The backend describes its API in an OpenAPI file, [`apps/backend/openapi.yaml`](../../apps/backend/openapi.yaml), generated by drf-spectacular. The frontend turns that file into TypeScript types, [`lib/api/schema.d.ts`](../../apps/frontend/lib/api/schema.d.ts), with openapi-typescript.

**Why:** If a backend developer renames a field, the frontend fails to compile instead of failing in front of a cashier. CI regenerates both files and fails if either differs from what is committed, so they can never drift apart.

Interactive API docs are at http://localhost/api/v1/docs/ (open in development, staff-only in production). There are no endpoints yet; the shared `ErrorResponse` type is already in the schema.

### 0.7 Continuous integration

**What:** [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) runs on every push to `main` and every pull request:

| Job | Steps |
| --- | --- |
| backend | install (locked) → lint (ruff) → format check → **type check (mypy)** → Django system check → migrations up to date → tests with coverage against real PostgreSQL + Redis → OpenAPI file up to date |
| frontend | install (locked) → API types up to date → lint (ESLint) → type check (tsc) → tests (Vitest) → production build |
| compose | after both pass: build and start the whole stack, wait for all health checks, run [`scripts/smoke.sh`](../../scripts/smoke.sh), print logs if anything fails |

The workflow file is checked with `actionlint` (no problems). On its first GitHub run the **frontend job passed** end to end. The backend job couldn't start because of a non-existent action tag (fixed, see section 5) and the compose job was skipped; see section 9.

### 0.8 Architecture Decision Records

Seven ADRs in [`docs/ADR/`](../ADR/). The plan asked for the first five; the last two record choices made during the sprint.

| ADR | Decision in one line |
| --- | --- |
| [0001 Stack versions](../ADR/0001-stack-versions.md) | Exact versions of everything, and why Django 5.2 LTS rather than 6.x |
| [0002 Identity model](../ADR/0002-identity-model.md) | One global user table + per-tenant memberships; tenant data refers to users by ID only |
| [0003 Session store](../ADR/0003-session-store.md) | Log-in sessions stored in the database with user and tenant columns, so they can be revoked instantly and never cross tenants |
| [0004 Business date](../ADR/0004-business-date.md) | Orders after midnight belong to the previous trading day until a 04:00 cutoff |
| [0005 Tax-inclusive rounding](../ADR/0005-tax-inclusive-rounding.md) | For tax-inclusive prices, extract tax first so the bill equals the menu price exactly (needs accountant sign-off) |
| [0006 Middleware order](../ADR/0006-middleware-order.md) | Health checks and request IDs run before the tenant lookup |
| [0007 Dev object storage](../ADR/0007-dev-object-storage.md) | SeaweedFS replaces MinIO, which no longer publishes images |

---

## 4. Where this differs from the plan, and why

| Plan said | We did | Reason |
| --- | --- | --- |
| MinIO for storage | SeaweedFS | MinIO images are no longer published (ADR 0007) |
| `requirements/base.txt`, `dev.txt`, `prod.txt` | `pyproject.toml` + `uv.lock` (uv) | One fully locked file does the same job; faster installs (ADR 0001) |
| "Latest" Django | Django 5.2 LTS | drf-spectacular doesn't support 6.1 yet; 6.0's security support ends about April 2027 (ADR 0001) |
| User model in Sprint 1 | Created in Sprint 0 | Django can't switch user models after the first migration |
| `TenantMainMiddleware` first | Health and request-ID middleware first | Probes must work before tenants exist; unknown-host 404s need a request ID (ADR 0006) |
| Django admin in the app list | Not installed | It would create a cross-schema foreign key (ADR 0002) |
| Design tokens "from the Desi Rasoi demo" | Taken from the PRD §5.5 token table | The demo HTML file wasn't available; the PRD records its exact values |

---

## 5. Problems found during the sprint and how they were solved

Recorded so nobody has to rediscover them.

| Problem | Cause | Fix |
| --- | --- | --- |
| Python and `next build` crash on the main development PC with "An Application Control policy has blocked this file" | A Windows security policy blocks native DLLs (Python's `_ctypes`, Next's SWC compiler) | Run the backend and the frontend build in Docker. Frontend lint, type check and tests still run natively. A machine restriction, not a project one |
| An unauthenticated API call returned 403 | DRF sends 403 for session auth by default | The error handler maps "not authenticated" to **401** `not_authenticated`, as the plan requires |
| A missing `/api/...` URL returned an HTML page in development | Django shows its debug page when `DEBUG=True` and ignores the custom 404 handler | A final catch-all route returns the JSON 404 for any unknown `/api/` path, in every mode. Tested |
| Tests ran with development settings | `pytest-django` lets the `DJANGO_SETTINGS_MODULE` environment variable (set in `.env`) override the config file | `--ds=config.settings.test` in `pyproject.toml`; the command line beats the environment |
| `Retry-After` was one second too long | DRF already rounds the wait up; we added 1 again | Use DRF's value as is. Tested |
| The API-schema endpoint returned its errors as YAML | Its default output format is OpenAPI YAML | Expected behaviour; the test asks for the JSON variant |
| TypeScript rejected `BigInt` literals | Generated config targeted ES2017 | Target ES2022 |
| Frontend tests found duplicate elements | Testing Library can't clean up between tests when Vitest globals are off | Explicit `afterEach(cleanup)` in `vitest.setup.ts` |
| Type check kept failing after the fix | Stale incremental cache (`tsconfig.tsbuildinfo`) | Delete it; it's git-ignored |
| A Celery test task "sent" but never ran | It was sent from plain `python -c`, which doesn't load the project's Celery app, so it went to Celery's default broker | Send tasks from Django code or `manage.py shell` |
| CI backend job failed at "Set up job" on GitHub | `astral-sh/setup-uv@v10` doesn't exist; that action publishes only full version tags | Pinned `astral-sh/setup-uv@v10.4.2`; re-checked with actionlint |
| mypy found 15 issues when added | Missing annotations; stubs don't know attributes added by django-tenants and DRF at runtime | Annotated, used `getattr` where stubs are incomplete, two narrow `type: ignore`s with comments |

---

## 6. How to check it yourself

```sh
cp .env.example .env              # replace every "change-me"
docker compose up -d --build --wait
sh scripts/smoke.sh
```

Expected smoke output:

```
ok    proxy health (200)
ok    backend ready (db + redis) (200)
ok    frontend app shell (200)
ok    unknown API path is a JSON 404 (404)
ok    unknown tenant host is a 404 (404)
```

Then open http://localhost to see the app shell, and http://localhost/api/v1/docs/ for the API docs. Running every test and check is covered in [DEVELOPMENT.md](../DEVELOPMENT.md#run-the-checks).

---

## 7. What the tests prove

**Backend: 66 tests** (pytest, real PostgreSQL and Redis, 93% line coverage):

| File | Proves |
| --- | --- |
| `test_money.py` | Floats and booleans are rejected; half-up rounding (2.345 → 2.35, not banker's 2.34); bill round-off matches the plan's tax vectors V1, V7 and edge case B11; Indian grouping up to ₹9,99,99,99,999.99 |
| `test_errors.py` | Every error code maps to the right HTTP status; validation errors list fields; 401 not 403 for log-in; internal details (like a password in an exception) never leak into a 500 response; `Retry-After` on 429 |
| `test_health.py` | Health answers on any host, including unknown tenants; readiness reports `fail` and 503 when Redis is down |
| `test_tenancy_routing.py` | `create_public_tenant` is idempotent; an unknown tenant host gets a 404 identical to any other 404; JSON 404 even in debug mode; request IDs are echoed when valid and replaced when not |
| `test_identity.py` | Emails are trimmed and lowercased; log-in lookup ignores case; duplicates differing only in case are refused, even through bulk updates |
| `test_pagination.py` | Every list route has a paginator (and the checker itself can spot one that doesn't); page sizes are clamped to the maximum |
| `test_celery.py` | A task runs through Celery |

**Frontend: 32 tests** (Vitest):

| File | Proves |
| --- | --- |
| `money.test.ts` | Exact paise arithmetic (`0.10 + 0.20 = 0.30`), half-up rounding matching the server, fractional quantities (0.500 kg), Indian formatting |
| `date.test.ts` | 00:40 IST shows as the IST date, not the UTC date; `hh:mm am/pm` format |
| `client.test.ts` | CSRF and idempotency headers; errors normalised; 401 handler; retries only when safe, with the **same** idempotency key; never retries a write without a key; gives up after 3 retries; timeouts reported separately |
| `AppShell.test.tsx` | Branding comes from props, not hard-coded; current page marked; unbuilt modules not linked; mobile drawer opens and closes |

The latest real output of all of these is in [BUILD_STATUS.md](../BUILD_STATUS.md).

---

## 8. Rules established for all future work

Every later sprint must follow these. They are enforced by tests or CI where possible.

1. **The tenant comes only from the hostname.** Another tenant's IDs return 404, never 403.
2. **Business logic lives in `services.py`**, inside `transaction.atomic()`. Reads go in `selectors.py`. Views and serializers stay thin.
3. **Money is never a float.** Use `Decimal` on the server and paise `BigInt` on the client; send it as a string (`"280.00"`).
4. **Every error uses the one error format**, via `ApiError(code, message)`.
5. **Every list is paginated** (enforced by `test_pagination.py`).
6. **The API schema and frontend types are regenerated** with every API change (enforced by CI).
7. **Nothing is reported as passed unless it was run.** Real output goes into BUILD_STATUS.md.

---

## 9. What is not done

| Item | Status | What's needed |
| --- | --- | --- |
| **CI fully green on GitHub** (part of the gate) | First run ([47903985267](https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan/actions/runs/47903985267)): frontend passed, backend failed to start (action tag), compose skipped. Fix is in the working tree | Commit and push; confirm all three jobs pass; record the run in BUILD_STATUS.md |
| Tenant-aware Celery tasks | Planned for Sprint 1 | Arrives with the first tenant task (provisioning) |
| Tenant-bound sessions | Stock Django sessions as a placeholder | Sprint 1, per ADR 0003 |
| Storage bucket | Service runs; no bucket yet | Sprint 2 (menu images) |
| Production configuration | Not started | TLS proxy config, production Compose file, error tracking, backups: Sprint 6 (pilot hardening) |

**Next sprint:** Sprint 1, tenancy, log-in and roles. See the build plan §4.
