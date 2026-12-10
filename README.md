# Restaurant OS

Multi-tenant restaurant management SaaS: POS billing, kitchen tickets (KOT), recipe-based inventory and reports. Each restaurant is a tenant with its own PostgreSQL schema, reached on its own subdomain.

**New here? Start with [docs/README.md](docs/README.md)**: it lists every document in reading order.

| Document | What's in it |
| --- | --- |
| [Sprint 0](docs/sprints/SPRINT_0.md) · [Sprint 1](docs/sprints/SPRINT_1.md) · [Sprint 2](docs/sprints/SPRINT_2.md) · [Sprint 3](docs/sprints/SPRINT_3.md) reports | What has been built so far, why, and how to check it (foundation; restaurants, sign-in, roles; restaurant set-up and menu; orders and the kitchen) |
| [Sign-in, permissions, approvals and audit](docs/AUTH_AND_PERMISSIONS.md) | How access control works and how to protect a new endpoint |
| [Architecture](docs/ARCHITECTURE.md) | Services, request flow, tenant isolation, where code goes |
| [Development guide](docs/DEVELOPMENT.md) | Setup, daily commands, checks, adding code, troubleshooting |
| [API contract](docs/API_CONTRACT.md) | Errors, money, pagination, versions and 409s, request IDs, every endpoint so far |
| [Decisions (ADRs)](docs/ADR/) · [Build status](docs/BUILD_STATUS.md) | Why things are the way they are · real test results per sprint |
| [PRD](PRD%20—%20Multi-Tenant%20Restaurant%20Management%20SaaS%20(1).md) · [Phase 1 build plan](Restaurant_OS_Phase1_Core_POS_Build_Plan.md) · [Competitor analysis](Competitor%20Analysis%20—%20Restaurant%20OS.md) | Product specification and the sprint plan |

## Stack

Django 5.2 LTS + DRF + django-tenants · PostgreSQL 18 · Redis 8 · Celery · Next.js 16 (App Router, strict TypeScript, Tailwind 4) · Caddy · Docker Compose. Versions and reasons: [ADR 0001](docs/ADR/0001-stack-versions.md).

```
Browser ── http://<tenant>.localhost ──► Caddy (proxy)
                                          ├── /api/*  → Django (backend)  ─┬─► PostgreSQL (db)
                                          └── /*      → Next.js (frontend) ├─► Redis (redis)
                                                                           └─► SeaweedFS S3 (storage)
              Celery worker + beat use the backend image; Mailpit catches email.
```

## Run it

Requires Docker Desktop (Compose v2). Nothing else needs to be installed to run the stack.

```sh
cp .env.example .env          # then replace every "change-me" (keep the two DB passwords equal)
docker compose up -d --build --wait
```

`--wait` returns once every health check is green. Then:

| URL | What |
| --- | --- |
| http://localhost | App shell (Next.js) |
| http://localhost/api/v1/health/ready | Backend readiness (DB + Redis) |
| http://localhost/api/v1/docs/ | API docs (open in dev only) |
| http://localhost:8025 | Mailpit (captured email) |

Browsers resolve `*.localhost` to 127.0.0.1 without any hosts-file change. A restaurant host answers once that restaurant is provisioned; until then it correctly returns a JSON 404. Create the two development restaurants and sign in at http://desirasoi.localhost/login:

```sh
docker compose exec backend python manage.py provision_tenant --slug desirasoi \
    --name "Desi Rasoi" --owner-email owner@desirasoi.test --owner-password dev-owner-pass-123
docker compose exec backend python manage.py provision_tenant --slug testcafe \
    --name "Test Cafe" --owner-email owner@testcafe.test --owner-password dev-owner-pass-123
docker compose exec backend python manage.py seed_desi_rasoi   # the Desi Rasoi demo: outlet, tables, tax, menu
SMOKE_PASSWORD=dev-owner-pass-123 sh scripts/smoke.sh     # two tenants, the seed, an order to the kitchen
```

As the owner you then have **Settings** (go-live checklist, profile, outlets, floor and kitchen, tax, invoice numbering), **Menu** (items, today's availability, categories, modifiers, CSV import), **POS** (take an order, send it to the kitchen), **Orders** (open, ready, on hold, finished) and **Kitchen** (the kitchen display; open it on a second screen). The seed fills the legal details with placeholders on purpose, so the go-live checklist stays red until real ones are entered. Bills and payments arrive in Sprint 4.

Adding staff with other roles: [DEVELOPMENT.md](docs/DEVELOPMENT.md#try-it-with-different-roles).

If port 80 is taken, set `PROXY_HTTP_PORT=8080` in `.env`.

## Everyday commands

```sh
# Backend (run inside the container; the source is bind-mounted, gunicorn reloads on change)
docker compose exec backend pytest
docker compose exec backend ruff check . && docker compose exec backend ruff format --check .
docker compose exec backend mypy .
docker compose exec backend python manage.py makemigrations
docker compose exec backend python manage.py migrate_schemas --shared   # public schema
docker compose exec backend python manage.py migrate_schemas            # all tenant schemas
docker compose exec backend python manage.py create_public_tenant       # idempotent
docker compose exec backend python manage.py provision_tenant --slug … --name … --owner-email …   # new restaurant (re-run resumes)
docker compose exec backend python manage.py sync_roles                 # re-copy role permissions into every tenant
docker compose exec backend python manage.py seed_desi_rasoi            # set up the Desi Rasoi demo (re-runnable)

# Regenerate the OpenAPI schema, then the frontend types (CI fails if either is stale)
docker compose exec backend python manage.py spectacular --urlconf config.urls_tenant --file openapi.yaml --validate --fail-on-warn
cd apps/frontend && pnpm gen:api

# Frontend
cd apps/frontend
pnpm install
pnpm lint && pnpm typecheck && pnpm test
pnpm build

# Whole stack
sh scripts/smoke.sh                 # smoke test through the proxy (also run in CI)
docker compose logs -f backend
docker compose down                 # add -v to wipe the database and storage volumes
```

**Frontend hot reload.** The Compose frontend is a production build. For hot reload, run `pnpm dev` in `apps/frontend` and set `FRONTEND_UPSTREAM=host.docker.internal:3000` in `.env`, then `docker compose up -d proxy`. The proxy keeps serving `/api` from the backend container. This needs Next's native SWC binary; on machines whose Windows Application Control policy blocks it, use the Compose build instead.

## Layout

```
apps/backend/     Django project
  config/         settings (base/dev/test/prod), urls_public.py, urls_tenant.py, celery.py
  apps/shared/    public-schema apps: tenancy (tenants, provisioning, superadmin API),
                  identity (users, memberships, sessions, sign-in), platform_audit
  apps/tenant/    tenant-schema apps: outlets (outlets, areas, tables, kitchen stations),
                  access (roles, permissions, outlet access, manager PIN, staff API),
                  audit (append-only log), restaurant (profile, tax, invoice series, outlet
                  settings, go-live, seed_desi_rasoi), menu (items, variants, modifiers, 86,
                  POS menu, CSV import)
  common/         errors, money, pagination, logging + request IDs, health, permissions,
                  tenant_tasks, append_only, versioning, changes, india (GSTIN), business_date,
                  numbering
  tests/          pytest (real Postgres + Redis)
  openapi.yaml    generated API schema (source for frontend types)
apps/frontend/    Next.js app
  app/(auth)/     login, forgot-password, reset-password
  app/(tenant)/   tenant routes: SessionProvider + app shell; settings/**, menu/**
  components/     auth/, session/ (SessionProvider, useCan), layout/ (AppShell, Sidebar, Topbar, UserMenu),
                  settings/, menu/, ui/
  lib/            api/ (client, errors, generated schema), auth/, data/ (useApiData, useSave),
                  settings/, menu/, nav.ts, money.ts, idempotency.ts, format/
infra/proxy/      Caddyfile
docs/ADR/         architecture decision records
scripts/          smoke.sh
```

## Rules that apply to every change

- Business logic lives in `services.py` inside `transaction.atomic()`; reads in `selectors.py`; views stay thin.
- Money is `Decimal` on the server and integer paise (`BigInt`) on the client, never floats. Over the API it's a string: `"280.00"`.
- Every error uses one shape: `{"error": {"code", "message", "details", "request_id"}}` ([common/errors.py](apps/backend/common/errors.py)).
- Every list endpoint is paginated; a test walks all routes to enforce it.
- The tenant comes only from the hostname. Other tenants' IDs return 404, never 403.
- Every tenant endpoint declares its permission code (`IsTenantMember`, `HasPermission`) and is listed in the role-matrix test; outlet data is filtered to the user's outlets.
- Sensitive actions write to the append-only audit log (`record_event`). Editable records carry a `version`; a stale save gets `409 concurrent_update`, never a silent overwrite.
- Every gate result goes into [docs/BUILD_STATUS.md](docs/BUILD_STATUS.md) with the real output. Don't record a result that wasn't run.
