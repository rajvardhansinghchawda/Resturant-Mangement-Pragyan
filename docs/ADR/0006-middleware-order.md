# ADR 0006: Health and request-ID middleware run before tenant resolution

- Status: Accepted
- Date: 2026-12-08
- PRD §7.1 says `TenantMainMiddleware` goes first in `MIDDLEWARE`.

## Context

- Container health probes call the backend on `127.0.0.1`/`localhost`, possibly before the public tenant and its domains exist (the `migrate` service creates them). Behind tenant resolution, an unknown host gets a 404, so a healthy backend would look dead.
- Every response, including the 404 for an unknown tenant host, must carry a request ID for support and logs.

## Decision

`MIDDLEWARE` starts with:

1. `common.health.HealthCheckMiddleware`: answers only `GET/HEAD /api/v1/health/live` and `/api/v1/health/ready` (PostgreSQL `SELECT 1` + Redis `PING`). Returns up/down, never data.
2. `common.logging.RequestIdMiddleware`: accepts a well-formed `X-Request-ID` or generates one, puts it on the response and in every log line.
3. `django_tenants.middleware.main.TenantMainMiddleware`: then everything else.

Neither of the first two reads or writes tenant data, and both run before any schema is selected. Unknown hosts get the JSON 404 from `DEFAULT_NOT_FOUND_TENANT_VIEW`, which is identical to any other 404 so it doesn't reveal whether a tenant exists (edge case T7). There is no fallback to a default tenant.

## Consequences

- Health endpoints answer on any host, including tenant hosts. They expose only "ok/fail" per dependency.
- A new middleware that touches the DB must go **after** `TenantMainMiddleware`.
