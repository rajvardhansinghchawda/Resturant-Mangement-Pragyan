# Build status

Every gate result below was actually run; the output is quoted, not summarised from memory.
Newest sprint first.

---

## Sprint 0 — Foundation · gate PASSED locally · 2026-12-08

**Gate:** `docker compose up` from a clean checkout passes every health check; lint, typecheck and test commands run in CI.

### Tasks

| # | Task | Status | Where |
| --- | --- | --- | --- |
| 0.1 | Monorepo skeleton, `.env.example`, README | Done | `README.md`, `.env.example`, `.gitignore`, `.gitattributes`, `.editorconfig` |
| 0.2 | Docker Compose: proxy, backend, frontend, db, redis, worker, beat, object storage, mailpit; health checks | Done | `docker-compose.yml`, `infra/proxy/Caddyfile`. One-shot `migrate` service runs `migrate_schemas --shared`, `migrate_schemas`, `create_public_tenant` before backend/worker/beat start. Object storage is SeaweedFS, not MinIO (ADR 0007) |
| 0.3 | Django + DRF + django-tenants settings, `create_public_tenant` | Done | `apps/backend/config/`, `apps/shared/tenancy` (Client, Domain), `apps/shared/identity` (User, created now because the user model can't change after the first migration) |
| 0.4 | Next.js (App Router, strict TS, Tailwind), design tokens, app shell | Done | `apps/frontend/`. Tokens from PRD §5.5 in `app/globals.css`. Shell: sidebar, top bar, mobile drawer, overview empty state. Branding comes from a neutral default until `/tenant/context` exists (Sprint 1) |
| 0.5 | `common/`: money, error format, pagination, request-ID logging | Done | `common/money.py`, `errors.py`, `pagination.py`, `logging.py`, `health.py`; frontend `lib/money.ts` (BigInt paise), `lib/api/client.ts` |
| 0.6 | drf-spectacular + openapi-typescript in CI | Done | `apps/backend/openapi.yaml` → `apps/frontend/lib/api/schema.d.ts`; CI fails if either is stale |
| 0.7 | CI: lint → type check → tests (Postgres + Redis services) | Written, **not yet run on GitHub** | `.github/workflows/ci.yml`: backend, frontend and a Compose smoke job (`scripts/smoke.sh`). The repo has no remote yet |
| 0.8 | ADRs | Done | `docs/ADR/0001`–`0007`: stack versions, identity model, session store, business date, tax-inclusive rounding, middleware order, dev object storage |

### Results

**Clean bring-up** (`docker compose down -v`, then `docker compose up -d --build --wait --wait-timeout 300`): all healthy in 60 s.

```
SERVICE    STATUS
backend    Up 17 seconds (healthy)
beat       Up 17 seconds (healthy)
db         Up 30 seconds (healthy)
frontend   Up 30 seconds (healthy)
mailpit    Up 30 seconds (healthy)
migrate    Exited (0) 17 seconds ago
proxy      Up 11 seconds (healthy)
redis      Up 30 seconds (healthy)
storage    Up 30 seconds (healthy)
worker     Up 17 seconds (healthy)
```

**Smoke test through the proxy** (`sh scripts/smoke.sh`):

```
ok    proxy health (200)
ok    backend ready (db + redis) (200)
ok    frontend app shell (200)
ok    unknown API path is a JSON 404 (404)
ok    unknown tenant host is a 404 (404)
```

**Backend** (in the backend container):

```
ruff check .                                   All checks passed!
ruff format --check .                          40 files already formatted
manage.py check                                System check identified no issues (0 silenced).
manage.py makemigrations --check --dry-run     No changes detected
spectacular ... --validate --fail-on-warn      openapi.yaml: unchanged
pytest --cov=common --cov=apps                 66 passed in 6.09s · coverage TOTAL 93%
```

**Frontend:**

```
pnpm gen:api      schema.d.ts: unchanged
pnpm lint         exit 0
pnpm typecheck    exit 0   (next typegen && tsc --noEmit, strict + noUncheckedIndexedAccess)
pnpm test         Test Files 4 passed (4) · Tests 32 passed (32)
next build        (in Docker) Compiled successfully; / prerendered as static
```

**Manual checks:**

- Celery round trip: `ping.delay()` from `manage.py shell` → worker log `Task common.ping[…] succeeded … 'pong'`.
- Object storage refuses anonymous S3 requests: `GET http://storage:8333/` → `403 AccessDenied`.
- Unknown tenant host (`desirasoi.localhost` before provisioning) → `404 {"error": {"code": "not_found", …, "request_id": …}}`, same body as any other 404.
- Proxy responses carry `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, and no `Server` header.

### Known limitations and notes

- **CI hasn't run on GitHub yet.** The workflow is written and every command in it was run locally, but the action versions (`checkout@v7`, `setup-node@v7`, `pnpm/action-setup@v6`, `setup-uv@v10`) and the Compose job are unproven until the first push.
- **Backend type checking** (mypy + django-stubs) isn't set up; ruff covers lint only. The "type check" step in CI is the frontend's `tsc`. Revisit when services land in Sprint 1.
- **On this development machine**, a Windows Application Control policy blocks native Python extension DLLs and Next's SWC binary, so the backend (and `next build`/`next dev`) run only in Docker here. Frontend lint, typecheck, tests and `gen:api` run natively. This is a machine restriction, not a project one.
- Celery tasks are not tenant-aware yet. The tenant-aware base task (schema from a validated payload, PRD §16.3) arrives with the first tenant task (provisioning, Sprint 1).
- Sessions use Django's stock DB model in the public schema as a placeholder; Sprint 1 switches to the tenant-bound model in ADR 0003.
- The storage bucket isn't created yet (Sprint 2, menu images).
- Production pieces not built: TLS proxy config, the `runtime` image in a prod Compose override, Sentry, backups. Pilot hardening is Sprint 6.

### Next

Sprint 1: tenancy, auth and roles. Provisioning service and command, TenantMembership and outlet access, permission codes as data, login/logout/reset with tenant-bound sessions, DRF permission classes, manager PIN, TenantAuditEvent, isolation tests ISO-1/5/6, frontend login and permission-aware navigation.
