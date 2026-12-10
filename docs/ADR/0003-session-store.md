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

## As built (Sprint 1)

| Piece | Where |
| --- | --- |
| `UserSession(session_key, session_data, expire_date, user_id, tenant_schema)` | `apps/shared/identity/models.py` (public schema) |
| `SessionStore` fills `user_id` and `tenant_schema` on every save | `apps/shared/identity/session_store.py`; `SESSION_ENGINE = "apps.shared.identity.session_store"` |
| Tenant binding, absolute timeout, activity refresh, 423 for suspended tenants | `TenantSessionMiddleware`, `apps/shared/identity/middleware.py`, right after `AuthenticationMiddleware` |
| Revocation | `revoke_sessions(user_id, tenant_schema=None, keep_session_key=None)`, `revoke_tenant_sessions(schema)` in `apps/shared/identity/sessions.py` |
| Cleanup | Celery Beat task `identity.clear_expired_sessions`, daily 22:00 UTC (03:30 IST) |

Timeouts (PRD AUTH-10), set in `.env`:

- **Idle**: `SESSION_IDLE_TIMEOUT_SECONDS`, default 12 h. This is `SESSION_COOKIE_AGE`. Activity pushes the expiry forward, but at most once every 5 minutes, so a busy POS doesn't write the session row on every click.
- **Absolute**: `SESSION_ABSOLUTE_TIMEOUT_SECONDS`, default 7 days from log-in, whatever the activity. After it, the next request gets 401 "Your session has expired. Please log in again."

What ends sessions, and which ones (PRD AUTH-08):

| Event | Sessions ended |
| --- | --- |
| Log out | This one |
| Membership deactivated, or role changed (T2, T3) | That user's, on that tenant |
| Password reset (T10) | That user's, everywhere |
| Password changed | That user's everywhere, except the one that made the change |
| Tenant suspended | Everyone's, on that tenant |

Lesson learned: `AbstractBaseSession` subclasses must not add an `auto_now_add` field. The DB store rebuilds the row on every save and forces an update, so the field is written as NULL. The first draft had `created_at`. Migration `identity/0003` removed it, and the absolute timeout uses a timestamp kept inside the session data (`_auth_at`) instead.
