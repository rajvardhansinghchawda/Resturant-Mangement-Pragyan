# ADR 0003: Session store and tenant binding

- Status: Accepted (implemented in Sprint 1, task 1.3)
- Date: 2026-12-08
- Build plan: Sprint 0.8, §5 rules and edge cases T1–T3, T10 · PRD §7.3, §8

## Context

The frontend calls `/api/*` on its own subdomain with an HttpOnly session cookie. Requirements:

1. A session is valid only on the tenant it was created on (`401 session_tenant_mismatch` otherwise).
2. Deactivating a membership, changing a role or resetting a password must kill that user's sessions **for that tenant** (or all tenants) at once.
3. Redis is disposable (PRD §6), so restarting it must not log every cashier out mid-service.

## Options

| Option | Problem |
| --- | --- |
| Redis/cache sessions | Lost when Redis restarts. Revoking by user means scanning keys |
| Default DB sessions in each tenant schema | Revoking across tenants means visiting every schema; session data is opaque, so "all sessions of user X" needs decoding every row |
| **DB sessions in the public schema with `user_id` + `tenant_schema` columns** | None significant |

## Decision

- A custom session model in the public schema extending `AbstractBaseSession`, with indexed `user_id` and `tenant_schema` columns, plus a `SessionStore` subclass that fills them (Django's documented "extending database-backed session engines" pattern).
- At login, the session stores the tenant schema. Middleware compares it with `request.tenant.schema_name` on every request and returns `401 session_tenant_mismatch` on a difference.
- Revocation is one query: `delete where user_id = X [and tenant_schema = Y]`.
- Cookies stay **host-only** (no `SESSION_COOKIE_DOMAIN`), so a desirasoi.localhost cookie is never sent to testcafe.localhost (T1). The tenant binding is a second, independent check.
- Sprint 0 uses Django's stock DB session model (public schema) as a placeholder. Sprint 1 swaps the engine before any real session exists.

## Consequences

- One extra indexed lookup per request (the session row, which stock DB sessions read anyway).
- Expired sessions need cleanup: `clearsessions` on a Celery Beat schedule (Sprint 1).
