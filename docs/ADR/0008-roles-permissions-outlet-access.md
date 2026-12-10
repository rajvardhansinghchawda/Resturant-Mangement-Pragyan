# ADR 0008: Roles, permission codes and outlet access live in the tenant schema

- Status: Accepted (implemented in Sprint 1, tasks 1.2 and 1.4)
- Date: 2026-12-08
- Build plan: §3 "Roles and permissions for Phase 1", Sprint 1.2, 1.4 · PRD §8.3, §8.4
- Changes ADR 0002 in one point: outlet access is stored in the tenant schema, not on the public `TenantMembership` row

## Context

The build plan asks for "permission codes as data, role seeding" and "outlet access". Three questions had to be answered:

1. Where do roles and their permission codes live: in code, in the public schema, or in each tenant's schema?
2. Where does "this user works at outlets X and Y" live? ADR 0002 sketched it on `TenantMembership` (public schema), but outlets are tenant tables, and the design forbids foreign keys across schemas.
3. Outlets were planned for Sprint 2 (with the restaurant profile), yet outlet scoping has to be enforced and tested now.

## Decision

**Who is a member, and with which role:** `identity.TenantMembership` in the **public** schema: `(user, tenant, role, status)`, unique per user and tenant. Sign-in needs this before any tenant schema is chosen, and revoking sessions works per user across tenants (ADR 0003). `role` is one of seven fixed codes: OWNER, ADMIN, MANAGER, CASHIER, KITCHEN, WAITER, INVENTORY.

**What a role may do:** the tenant app `access` (schema per tenant) holds `Role(code, name, is_system)` and `RolePermission(role, code)`. The source of truth for Phase 1 is one Python file, [`apps/tenant/access/catalog.py`](../../apps/backend/apps/tenant/access/catalog.py): the list of permission codes (`orders.create`, `billing.void`, `billing.void.request`, …) and the default code set per role, typed in from the build plan §3 table. Provisioning copies the catalogue into the new schema (`sync_default_roles`); `manage.py sync_roles [--slug]` re-copies it after the catalogue changes. A test re-types the §3 table independently and fails if the catalogue drifts from it.

**Which outlets a person works at:** `access.OutletAccess(user_id, outlet)` in the **tenant** schema. `user_id` is a plain integer (ADR 0002), `outlet` is a real FK inside the same schema. Owner and Admin always see every outlet and have no rows; every other role needs at least one row (the service refuses a scoped role with no outlet).

**A minimal `Outlet` model now:** `apps/tenant/outlets` with `public_id`, `code`, `name`, `is_active`. Provisioning creates outlet `MAIN`. Sprint 2 adds address, GSTIN, business-day cutoff and the rest to the same model.

**How a request is checked** (`common/permissions.py`, `apps/tenant/access/context.py`):

| Layer | Class / helper | Failure |
| --- | --- | --- |
| 1. Signed in, active member of **this** tenant | `IsTenantMember` | 401 (session flushed) |
| 2. Role holds the endpoint's permission code | `HasPermission` + `required_permission` on the view (string, or per action/method) | 403 `permission_denied`, `details.permission` |
| 3. Object belongs to an outlet the user works at | `OutletObjectPermission`, `check_outlet()`, `filter_by_outlets()` for lists | 403 `outlet_forbidden`; lists are filtered |
| 4. Object belongs to another tenant | nothing to do: it isn't in this schema | 404 |

The user's role, codes and outlets are read once per request (`get_access`) and cached on the request.

## Options considered

| Option | Why not |
| --- | --- |
| Hard-code role → permissions in Python and check against it directly | Not "codes as data"; Phase 2 custom roles would need a data migration of every check |
| Roles and permissions in the public schema | A tenant's custom roles (Phase 2) would sit next to every other tenant's; each check would need a public-schema join |
| Outlet list on `TenantMembership` (ADR 0002 sketch) | Either a cross-schema FK (forbidden) or a JSON list of IDs that the database can't check |
| Wait for Sprint 2 to build outlets | Outlet scoping (PRD §8.4 layer 3) and its tests are Sprint 1 work |

## Consequences

- Changing what a built-in role may do is: edit `catalog.py`, update the plan table in `tests/test_role_matrix.py` (on purpose: two places must agree), run `sync_roles`.
- Role or outlet changes apply on the **next request**: role changes also end the person's sessions on that tenant (T3), outlet changes don't need to (T8).
- Phase 2 custom roles become new `Role` rows with `is_system = False`; no code change to the checks.
- Every new endpoint must declare `required_permission` and be added to `ENDPOINTS` in `tests/test_role_matrix.py`; a guard test fails when a tenant route is missing from that list.
