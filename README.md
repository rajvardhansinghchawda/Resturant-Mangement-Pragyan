# Restaurant OS

Multi-tenant restaurant management SaaS: POS billing, kitchen tickets (KOT), recipe-based inventory and reports. Each restaurant is a tenant with its own PostgreSQL schema, reached on its own subdomain.

- Build plan: Phase 1 core POS (kept with the PRD, outside this repo for now)
- Decisions: [docs/ADR/](docs/ADR/)
- Progress and real test results: [docs/BUILD_STATUS.md](docs/BUILD_STATUS.md)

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

Tenant hosts such as `http://desirasoi.localhost` work once tenants are provisioned (Sprint 1). Browsers resolve `*.localhost` to 127.0.0.1 without any hosts-file change. Until then an unknown tenant host correctly returns a JSON 404.

If port 80 is taken, set `PROXY_HTTP_PORT=8080` in `.env`.

## Everyday commands

```sh
# Backend (run inside the container; the source is bind-mounted, gunicorn reloads on change)
docker compose exec backend pytest
docker compose exec backend ruff check . && docker compose exec backend ruff format --check .
docker compose exec backend python manage.py makemigrations
docker compose exec backend python manage.py migrate_schemas --shared   # public schema
docker compose exec backend python manage.py migrate_schemas            # all tenant schemas
docker compose exec backend python manage.py create_public_tenant       # idempotent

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
  apps/shared/    public-schema apps: tenancy (Client, Domain), identity (User)
  apps/tenant/    tenant-schema apps (added sprint by sprint)
  common/         errors, money, pagination, logging + request IDs, health
  tests/          pytest (real Postgres + Redis)
  openapi.yaml    generated API schema (source for frontend types)
apps/frontend/    Next.js app
  app/(tenant)/   tenant routes inside the app shell
  components/     layout/ (AppShell, Sidebar, Topbar), ui/
  lib/            api/ (client, errors, generated schema), money.ts, idempotency.ts, format/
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
- Every gate result goes into [docs/BUILD_STATUS.md](docs/BUILD_STATUS.md) with the real output. Don't record a result that wasn't run.
