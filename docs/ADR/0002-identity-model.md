# ADR 0002: Global user + tenant membership

- Status: Accepted (membership built in Sprint 1; outlet access moved by ADR 0008)
- Date: 2026-12-08
- Build plan: Sprint 0.8, §5 · PRD §7.3 (ADR-003 there)

## Context

One person can work for several restaurants (an owner with two businesses, a manager who moves). Credentials should exist once. Tenant data lives in separate PostgreSQL schemas, and cross-schema foreign keys would break isolation and schema-level backup/restore.

## Decision

- **One `identity.User` table in the public schema** (`AUTH_USER_MODEL = "identity.User"`), created in Sprint 0 because Django can't switch user models after the first migration.
- Email is the login. It is trimmed and lowercased on save and on lookup, with a unique constraint on the field **and** on `lower(email)` as a second guard for bulk writes (edge case T12).
- `public_id` UUID for API exposure. Integer PKs never leave the server.
- **No `PermissionsMixin`/Django groups.** Phase 1 permissions are our own codes stored as data and checked by DRF permission classes (build plan §3). `is_platform_superadmin` marks platform staff; `is_staff` is a read-only alias for it, used only by DRF's `IsAdminUser` (API docs in production).
- Tenant access comes from `TenantMembership(user, tenant, role, status)` in the public schema (built in Sprint 1). **Outlet access is not on this row**: it lives in the tenant schema as `access.OutletAccess`, because outlets are tenant tables and a list of their IDs in the public schema couldn't be checked by the database. See [ADR 0008](0008-roles-permissions-outlet-access.md).
- Tenant schemas refer to users **by `user_id` value only**, never by FK. Writes that store a user ID validate it against an active membership.
- `django.contrib.admin` is **not** installed. Its `LogEntry` has an FK to the user model, which would create a cross-schema FK in every tenant schema. The Superadmin UI is LATER (build plan §1.4).

## Consequences

- Authenticating is not authorising: every tenant request must check an active membership for `request.tenant` (Sprint 1, `IsTenantMember`).
- User lookups from tenant code go through an identity service, never raw cross-schema joins.
- Deactivating a membership must revoke that tenant's sessions immediately. See ADR 0003.
