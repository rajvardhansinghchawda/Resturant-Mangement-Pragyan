# Sign-in, permissions, approvals and audit: how they work and how to use them

For developers adding features in Sprint 2 onwards. It explains the access-control machinery built in Sprint 1 and shows the code to write for a new endpoint. The reasons behind each choice are in ADRs [0002](ADR/0002-identity-model.md), [0003](ADR/0003-session-store.md), [0008](ADR/0008-roles-permissions-outlet-access.md), [0009](ADR/0009-manager-pin-approval.md) and [0010](ADR/0010-frontend-session-in-browser.md).

## 1. The model in one page

```
PUBLIC schema (shared)                       TENANT schema (one per restaurant, e.g. "desirasoi")
─────────────────────                        ───────────────────────────────────────────────
Client (tenant)  ── Domain (host name)        Outlet            (MAIN, CITY, …)
User (email, password)                        Role ── RolePermission (code)   ← copied from catalog.py
TenantMembership (user, tenant, role, status) OutletAccess (user_id, outlet)  ← which outlets a person works at
UserSession (user_id, tenant_schema)          ManagerPin (user_id, pin_hash, lockout)
SaaSAuditEvent (platform actions)             TenantAuditEvent (append-only log)
ProvisioningEvent (set-up steps)
```

- **A person** is one `User`, whatever the number of restaurants they work for.
- **Working at a restaurant** = an ACTIVE `TenantMembership` with one of seven roles: OWNER, ADMIN, MANAGER, CASHIER, KITCHEN, WAITER, INVENTORY.
- **What a role may do** = a set of permission codes (`orders.create`, `billing.void`, …), stored in the tenant's schema and seeded from [`apps/tenant/access/catalog.py`](../apps/backend/apps/tenant/access/catalog.py), which is the build plan §3 table as code.
- **Where they may do it** = Owner and Admin: every outlet. Everyone else: the outlets in their `OutletAccess` rows.
- Tenant tables never point at public tables with a foreign key. They store the user's integer ID (`user_id`, `actor_user_id`) and look people up through `apps/shared/identity/selectors.py`.

## 2. Signing in

| Endpoint | Who | Notes |
| --- | --- | --- |
| `GET  /api/v1/auth/csrf` | anyone | Sets the `csrftoken` cookie. Call it before the first POST |
| `POST /api/v1/auth/login` | anyone | `{email, password}` → the same body as `/auth/me`. Needs `X-CSRFToken` |
| `POST /api/v1/auth/logout` | signed in | 204 |
| `GET  /api/v1/auth/me` | signed in | User, role, role name, permission codes, outlets, whether a PIN is set |
| `POST /api/v1/auth/password/reset` | anyone | `{email}` → always 202; emails a link only to a member of **this** tenant |
| `POST /api/v1/auth/password/reset/confirm` | anyone | `{uid, token, new_password}` → 204; link works once, for 30 minutes |
| `POST /api/v1/auth/password/change` | signed in | `{current_password, new_password}` → 204 |
| `PUT  /api/v1/auth/pin` | member | `{current_password, pin}`: set your own manager PIN (4–6 digits) |
| `GET  /api/v1/tenant/context` | anyone | Restaurant name and branding for this host (the login page uses it) |

Rules that apply to all of them:

- **The host decides the tenant.** You can sign in on `desirasoi.localhost` only if you have an active membership in Desi Rasoi. Platform superadmins sign in on `admin.localhost` only. On the bare `localhost` nobody can sign in (404).
- **Every failed sign-in looks the same**: `400 invalid_credentials`, "Email or password is wrong.". This covers a wrong password, an unknown email, a suspended membership, and a member of another tenant. Nobody can find out which emails exist.
- **Lockout**: 5 failures within 15 minutes, counted per email and per IP address, block that email or address for 15 minutes (`429 throttled`, `Retry-After`). The block applies even with the right password. Each failure and each lock is written to the audit log.
- **Email** is trimmed and lowercased (T12).
- **Passwords** are hashed with Argon2. They need at least 10 characters and must not be common or all digits (Django's validators).
- **Sessions**: an HttpOnly, host-only cookie, stored in the database and bound to the tenant (ADR 0003). Presenting it on another tenant's host gives `401 session_tenant_mismatch`. Idle timeout 12 h, absolute 7 days.

**A suspended tenant** answers every API call on its host with `423 tenant_suspended`, and all its sessions are deleted. A tenant that is still being provisioned, or is cancelled, answers 404, as if it didn't exist.

## 3. Protecting an endpoint

Every tenant endpoint uses the two permission classes and names one permission code:

```python
from common.permissions import HasPermission, IsTenantMember, filter_by_outlets

class OrderListView(generics.ListCreateAPIView):
    permission_classes = [IsTenantMember, HasPermission]
    required_permission = {"GET": "orders.view", "POST": "orders.create"}   # or a single string

    def get_queryset(self):
        return filter_by_outlets(Order.objects.all(), self.request)          # outlet scoping for lists
```

| What happens | Answer |
| --- | --- |
| Not signed in, or session ended | `401 not_authenticated` |
| Signed in, but no active membership here (e.g. just deactivated) | `401`, and the session is deleted |
| Role lacks the code | `403 permission_denied`, `details.permission` names the code |
| Object belongs to an outlet the user doesn't work at | `403 outlet_forbidden` (single object) / left out (lists) |
| Object belongs to another tenant | `404`: it isn't in this schema at all |

For one object, add `OutletObjectPermission` to `permission_classes`. DRF runs it in `get_object()`, and it reads `obj.outlet_id`. For a write that names an outlet in its body, call `check_outlet(request, outlet.pk)` in the view or service before changing anything.

**Any one of several codes (Sprint 3).** `required_permission` may be a tuple: the user needs at least one of the codes, and a refusal names the first. Example: a KOT can be printed by whoever sends orders or by the kitchen (`("orders.send_kot", "kitchen.view")`). When the code depends on the request body, as `POST orders/{id}/transition` does, leave `required_permission` off and call `require_permission(request, code)` in the view once the body is validated. In the role matrix, write the tuple as the expected permission. Put actions that end in `approval_required` for `.request` roles in `APPROVAL`, and actions that need an `Idempotency-Key` in `IDEMPOTENT`.

Inside services, `get_access(request)` returns an `AccessContext` with `user_id`, `role`, `permissions`, `all_outlets`, `outlet_ids`, `has(code)` and `can_access_outlet(id)`. It is computed once per request.

**Don't forget the test.** Add the endpoint to `ENDPOINTS` in [`tests/test_role_matrix.py`](../apps/backend/tests/test_role_matrix.py). The test then calls it as all seven roles and checks that exactly the roles without the code get 403. A guard test fails if a tenant URL is in neither `ENDPOINTS` nor the short list of public routes.

## 4. Adding or changing a permission code

1. Add the code to `PERMISSIONS` in `catalog.py`, with a one-line description, and add it to the roles that get it in `DEFAULT_ROLES`. A check at import time refuses a role that names an unknown code, and a `.request` code without its matching approval code.
2. Add the same row to `PLAN_TABLE` in `tests/test_role_matrix.py`. This is on purpose: the test is a second, independent copy of the plan, so a slip in either place fails CI.
3. Existing tenants: `docker compose exec backend python manage.py sync_roles` (all tenants) or `sync_roles --slug desirasoi`. New tenants get it at provisioning.
4. In the frontend, use the code with `useCan("the.code")` or add it to a nav item's `anyOf`.

## 5. Actions that need a manager's approval

Voids, cancellations after the KOT, complimentaries and discounts above the limit can be done either by someone who holds the permission, or by the requester with a manager PIN typed on the same device (build plan §3, ADR 0009). In the action's service:

```python
from apps.tenant.access.approvals import authorize

def void_invoice(request, invoice, *, reason, approval=None):
    result = authorize(request, "billing.void", outlet_id=invoice.outlet_id, approval=approval)
    # result.actor_user_id = the cashier; result.approver_user_id = the manager, or None
    ...
    record_event("billing.void", request=request, approver_user_id=result.approver_user_id,
                 outlet_id=invoice.outlet_id, target_type="invoice", target_id=invoice.public_id,
                 data={"reason": reason})
```

`approval` is the `{"approver_id": "<user public_id>", "pin": "1234"}` object sent in the same request. Outcomes the UI must handle:

| Response | Meaning | UI |
| --- | --- | --- |
| `403 approval_required`, no `details.reason` | The user may only ask | Open the PIN dialog. Fill the approver list from `GET /api/v1/approvals/approvers?permission=billing.void&outlet=<id>` |
| `403 approval_required`, `reason: invalid_pin`, `attempts_left` | Wrong PIN | "Wrong PIN, N tries left" |
| `403 approval_required`, `reason: no_pin` / `approver_not_allowed` | That person can't approve this here | Pick someone else |
| `403 permission_denied` | This role can't even ask (e.g. Kitchen asking for a void) | Hide the action |
| `429 throttled` | That approver's PIN is locked for 15 minutes | Show the wait time |

## 6. Writing to the audit log

`record_event(action, *, request, …)` from [`apps/tenant/audit/services.py`](../apps/backend/apps/tenant/audit/services.py) appends one row to the tenant's `TenantAuditEvent` table.

- **Filled in for you from the request:** actor, actor's role, IP address, user agent and request ID.
- **Pass yourself:** `outlet_id`, `target_type` / `target_id`, `approver_user_id`, and either `before` / `after` (for changes) or `data`.
- **Redaction:** any key containing `password`, `pin`, `token`, `secret` or `otp` is replaced with `[redacted]`, at any depth.
- **Action names:** define them as constants in [`apps/tenant/audit/actions.py`](../apps/backend/apps/tenant/audit/actions.py) as `<area>.<what_happened>`, for example `member.role_changed`.

The log can't be edited or deleted:

- The model and its QuerySet refuse `save()` on an existing row, `delete()` and `update()`.
- A PostgreSQL trigger also refuses `UPDATE` and `DELETE`, so raw SQL can't do it either.

Platform-level actions (tenant provisioned, suspended, reactivated) go to `SaaSAuditEvent` in the public schema through `record_platform_event`.

Readers: `GET /api/v1/audit/events/` (needs `audit.view`).
- Newest first, cursor-paginated.
- Filters: `?action=`, `?target_type=`, `?target_id=`.
- Owner and Admin see everything. A Manager sees events of their own outlets only.

The build plan §6.10 lists what must be audited. Sprint 1 covers these events:
- sign-in: log-in, failed log-in, lock, log-out;
- passwords: reset requested, reset, changed;
- members: added, role changed, outlets changed, deactivated, reactivated;
- PIN: set, locked;
- roles re-synced;
- tenant provisioned.

Sprint 2 adds:
- **settings**: profile updated, tax verified / verification cleared (with the reason), tax configuration / category / rate created and updated, invoice series created and prefix changed, outlet settings updated;
- **outlets**: outlet created / updated / deactivated / reactivated; area, table and station created and updated. A deactivated station records `items_moved_to_default`;
- **menu**: category, item and modifier group created and updated; `menu.price_changed` (one event per changed price: base, outlet override or a variant); `menu.availability_changed` (86); outlet item updated (override, station); `menu.imported`.

Each carries before/after values for the fields that changed. Price and availability events carry the outlet, so managers see them in their audit list.

## 7. Background tasks that touch a tenant

A Celery task gets the schema **name** as an argument and enters it with `tenant_scope`:

```python
from common.tenant_tasks import tenant_scope

@shared_task
def send_low_stock_digest(schema_name: str, outlet_id: int) -> None:
    with tenant_scope(schema_name):          # refuses unknown or non-ACTIVE tenants
        ...
```

Every task starts and ends on the public schema (signal handlers in `config/celery.py`), even if the previous task crashed inside a tenant (ISO-7). Never pass model instances to a task, only IDs, and look them up inside the scope, so an ID from tenant A can't be read in tenant B.

## 8. In the frontend

- `useSession()` returns `{ me, branding, tenantSlug, permissions, refresh, logout }`.
- `useCan("billing.void")` returns true if the user holds any of the codes given. It decides display only.
- `<RequirePermission anyOf={["reports.view"]}>…</RequirePermission>` shows the 403 state to everyone else.
- `<ApiErrorState error={e} />` shows the right message for a failed load:
  - 403 `permission_denied` → "Your role doesn't include this";
  - 403 `outlet_forbidden` → "This belongs to an outlet you're not assigned to";
  - anything else → the API's message, with the request ID.
- Nav items carry `anyOf: [...codes]`. The sidebar drops what the user can't use.
- A 401 from any call sends the user to `/login?next=<page>`.

## 9. Who can change set-up and the menu (Sprint 2)

| Code | Roles (build plan §3) | Lets them |
| --- | --- | --- |
| *(any active member)* | all | Read the profile, tax configurations and categories; read outlets, areas, tables, stations and outlet settings **of their own outlets** |
| `settings.manage` | Owner, Admin | Everything under Settings: profile, outlets, areas, tables, stations, outlet settings, tax, invoice numbering, the go-live checklist, "tax verified" |
| `menu.view` | all seven roles | Read categories, items, modifier groups; the POS menu for an outlet they work at |
| `menu.edit` | Owner, Admin | Create and change categories, items (prices, variants, modifiers), per-outlet price and station; CSV import |
| `menu.availability` | Owner, Admin, Manager, Kitchen | Mark items sold out (86) and back, **at their own outlets** (`403 outlet_forbidden` elsewhere) |

- Managers can't change prices or the menu: they can only switch items on and off.
- The sidebar shows **Menu** to anyone holding `menu.edit` or `menu.availability`. Inside it, Categories, Modifier groups and Import are shown only with `menu.edit`.
- **Settings** is shown only with `settings.manage`.

Every one of these endpoints is in `SPRINT2_ENDPOINTS` in `tests/test_role_matrix.py` and is called as all seven roles on every test run.

## 10. Orders and the kitchen (Sprint 3)

| Code | Roles (build plan §3) | Lets them |
| --- | --- | --- |
| `orders.view` | Owner, Admin, Manager, Cashier, Waiter | Read orders and the floor (table states) **of their outlets** |
| `orders.create` | the same | Open orders, add or change unsent lines, guests and notes, hold and resume, move table |
| `orders.send_kot` | the same | Place an order and send new items to the kitchen; print a KOT |
| `orders.mark_served` | the same | Mark a ready dine-in order served (and ready, at outlets without a kitchen screen) |
| `orders.cancel_before_kot` | the same | Remove unsent lines; cancel a placed order within `cashier_cancel_window_min` of placing |
| `orders.cancel_after_kot` | Owner, Admin, Manager | Cancel at any time before cooking, void after, cancel sent lines; approve those with their PIN |
| `orders.cancel_after_kot.request` | Cashier, Waiter | Ask for the above with a manager's PIN |
| `kitchen.view` | Owner, Admin, Manager, Kitchen, Waiter | See the kitchen display; print a KOT |
| `kitchen.update_status` | Owner, Admin, Manager, Kitchen | Move tickets (start, ready, bump); accept or start an order |

How a cancellation is decided (`services.cancel_approval_code`, ADR 0015 §6):

```
holder of orders.cancel_after_kot ─────────────────────────────────► cancel/void now
DRAFT    creator (orders.create) ──────────────────────────────────► cancel now
         anyone else ──────────────────────────────────────────────► 403 permission_denied
PLACED / ACCEPTED, within the cancel window, orders.cancel_before_kot ─► cancel now
PLACED / ACCEPTED otherwise ───────────────────────────────────────► manager's PIN (approval_required)
PREPARING / READY / SERVED ────────────────────────────────────────► 409: void instead (PIN unless manager)
```

The view runs `authorize()` before the service's transaction, as for every PIN action. A wrong PIN is counted towards the lockout. The cancel, void and item-cancel actions are audited as `order.cancelled`, `order.voided` and `order.item_cancelled`, with `approver_user_id` set when a PIN was used. Moving a table is audited as `order.table_moved`, and a KOT reprint as `kot.reprinted`.

In the frontend:
- **POS** appears with `orders.create` or `billing.settle` (billing joins the screen in Sprint 4).
- **Orders** appears with `orders.view`.
- **Kitchen** appears with `kitchen.view`. Cashiers have no `kitchen.view`, so they print KOTs from the POS and the Orders panel, not from the kitchen screen.

The `CancelOrderDialog` asks for a PIN up front when the user can't approve the action themselves, or when the server answers `approval_required`.

## 11. Bills and discounts (Sprint 4.2)

Previewing, issuing, listing and printing bills need `billing.settle` (Owner, Admin, Manager, Cashier by default), at an outlet the user works at.

**Discounts** ([ADR 0016](ADR/0016-billing-issue.md) §3). Everyone billing has an order-discount limit, as a percentage of the bill after line discounts:

| Role | Limit without a PIN |
| --- | --- |
| Owner, Admin | none |
| Manager | `manager_discount_limit_pct` in the outlet settings (default 30) |
| Everyone else | `cashier_discount_limit_pct` (default 10) |

Above the limit, a manager approves with their PIN on the same device. The catalog has no `billing.discount.above_limit.request`, so `authorize()` would answer `permission_denied`. The view uses `approve_with_pin()` from `apps/tenant/access/approvals.py` instead:

```python
approver = approve_with_pin(request, "billing.discount.above_limit", outlet_id=order.outlet_id,
                            approval=data.get("approval"), message="…", discount_pct=…, limit_pct=…)
```

- With no approval it raises `403 approval_required`, carrying `details.permission`, `discount_pct` and `limit_pct`. The bill dialog then opens the PIN fields.
- With an approval it runs the same approver checks, PIN check and lockout as `authorize()`, and returns the approver's access.
- The approver must hold `billing.discount.above_limit` at the outlet, **and** their own limit must cover the discount. Otherwise the answer is `approval_required` with `reason: approver_limit`.
- The preview tells the POS in advance: `needs_approval` and `discount_limit_pct`.
- Every discount needs a reason. It is audited as `billing.discount_applied` with the percentage, amount, reason and `approver_user_id`. An issue is audited as `billing.invoice_issued`, and a second or later print as `billing.invoice_reprinted`.

In the frontend, **Bill** appears on an order in the Orders panel for holders of `billing.settle`, once the order has been placed. Once an order is billed, the panel hides item edits, cancel and void, which the server refuses (O11) until the bill is voided.

## 12. Payments, refunds and the cash drawer (Sprint 4.3-4.5)

[ADR 0017](ADR/0017-payments-corrections-cash-drawer.md) has the rules. Who may do what by default:

| Action | Owner, Admin, Manager | Cashier | Code checked |
| --- | --- | --- | --- |
| Take payment | yes | yes | `billing.settle`, plus an open drawer of your own at the outlet |
| Reverse today's payment, void a bill, issue a credit note | yes | with a manager's PIN | `billing.void` / `billing.void.request` through `authorize()` |
| Complimentary bill | yes | with a manager's PIN | `billing.complimentary` / `.request` through `authorize()` |
| Open, pay in/out, close your own drawer | yes | yes | `cash_session.own` |
| See and close other people's drawers | yes | no | `cash_session.manage` |
| Close a drawer that is more than `cash_variance_approval` (₹100) off | yes, with a note | with a note and a manager's PIN | `cash_session.manage` via `approve_with_pin()` |

- The reverse, void and credit-note views use `required_permission = ("billing.void", "billing.void.request")`, so a cashier gets past the permission check. `authorize()` then asks for the PIN (`403 approval_required`).
- A drawer is personal. Someone without `cash_session.manage` gets `403 permission_denied` ("someone else's cash drawer") on another person's drawer, and the list shows only their own.
- Audited as:
  - `billing.payment_recorded`, `billing.payment_reversed`;
  - `billing.invoice_voided`;
  - `billing.credit_note_issued`, `billing.credit_note_reprinted`;
  - `billing.invoice_complimentary`;
  - `cash.session_opened`, `cash.session_closed` (with variance and approver), `cash.movement`.

In the frontend:
- **Bills** (`/bills`, `billing.settle`) lists bills and offers Take payment, Reprint, Reverse, Void and Refund.
- **Cash drawer** (`/cash`, `cash_session.own` or `.manage`) opens, records and closes drawers; managers also see the others.
- The void, refund and reversal dialogs show the PIN fields up front for users without `billing.void`. The drawer close shows them once the count is past the limit, for users without `cash_session.manage`.

## 13. Inventory (Sprint 5)

[ADR 0018](ADR/0018-inventory-ledger-and-consumption.md) has the rules. Who may do what by default (build plan §3):

| Action | Roles | Code checked |
| --- | --- | --- |
| See stock, ledger, ingredients, recipes | Owner, Admin, Manager, Kitchen, Inventory | `inventory.view` |
| Add and edit ingredients, units, levels, recipes | Owner, Admin, Inventory | `inventory.manage` |
| Receive goods, enter opening stock | Owner, Admin, Manager, Inventory | `inventory.receive` |
| Record wastage | Owner, Admin, Kitchen, Inventory; Manager (as approver) | `inventory.wastage.record` or `.approve` |
| Adjust stock, run a count | Owner, Admin, Inventory; Manager (as approver) | `inventory.adjust` or `.approve` |
| Approve wastage / an adjustment above the limit (₹500) | Owner, Admin, Manager | `inventory.wastage.approve` / `inventory.adjust.approve` via `approve_with_pin()` |
| Sell below zero at a BLOCK outlet | Owner, Admin, Manager, or anyone with their PIN | `inventory.adjust.approve` |
| Get the daily low-stock email | members of the outlet with the code | `reports.inventory` |

- No new permission codes were added.
- Stock is per outlet. Lists are filtered to your outlets; naming another outlet is `403 outlet_forbidden` (ISO-8). Ingredients and recipes are shared by the whole restaurant.
- Audited as `inventory.ingredient_created` / `_updated`, `levels_updated`, `unit_created`, `recipe_created` / `_updated`, `modifier_recipe_updated`, `opening_stock_posted`, `goods_received`, `wastage_recorded`, `stock_adjusted`, `count_started` / `_posted` / `_cancelled`, and `negative_stock_override`.
