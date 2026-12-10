# Sprint 1 report: Tenancy, sign-in and roles

| | |
| --- | --- |
| Sprint | 1, Tenancy, auth, roles (build plan §4 Sprint 1, §3, §5 · PRD Milestone 2, §7–§8) |
| Dates | 2026-12-08 to 2026-12-09 |
| Goal | Restaurants can be created; their staff can sign in on their own address and do exactly what their role allows, at the outlets they work at; every sensitive action is recorded |
| Gate | Two tenants (`desirasoi`, `testcafe`) run side by side; the isolation tests pass |
| Result | **Gate passed locally.** Both tenants run on the same stack; ISO-1, ISO-5, ISO-6 and the role matrix pass (276 backend tests, 95% coverage; 65 frontend tests). Not yet committed or run on GitHub CI; see [What is not done](#9-what-is-not-done) |

---

## 1. What Sprint 1 is for

Sprint 0 gave an empty, running system. Before any restaurant feature (menu, orders, bills) can be written, four questions must have firm answers, because every later endpoint depends on them:

1. **Which restaurant is this?** A new restaurant must be created reliably, with its own database schema, roles, first outlet and owner account.
2. **Who is this?** Staff sign in with email and password, on their restaurant's own address, and stay signed in safely.
3. **What may they do, and where?** Seven roles with fixed permission codes (build plan §3), limited to the outlets each person works at. Some actions need a manager's PIN.
4. **What happened?** Sign-ins, role changes and (later) voids, refunds and price changes are written to a log that nobody can edit.

There are no restaurant screens yet. What you can do now: create restaurants, sign in and out, reset a password, add staff with roles, and see a sidebar that shows only what your role may use.

---

## 2. The result in one picture

```
                       ┌──────────── PUBLIC schema ────────────┐
  admin.localhost ───► │ Client  Domain  User  TenantMembership │ ◄── provision_tenant (command / Celery / superadmin API)
  (superadmin API)     │ UserSession(user_id, tenant_schema)    │
                       │ ProvisioningEvent  SaaSAuditEvent      │
                       └────────────────────────────────────────┘
                              │ host decides the schema
           ┌──────────────────┴──────────────────┐
  desirasoi.localhost                     testcafe.localhost
  ┌──── schema desirasoi ─────┐           ┌──── schema testcafe ──────┐
  │ Outlet (MAIN, …)          │           │ Outlet (MAIN)             │
  │ Role, RolePermission      │           │ Role, RolePermission      │
  │ OutletAccess, ManagerPin  │           │ OutletAccess, ManagerPin  │
  │ TenantAuditEvent          │           │ TenantAuditEvent          │
  └───────────────────────────┘           └───────────────────────────┘
  A desirasoi session presented to testcafe → 401 session_tenant_mismatch
```

Every API request on a tenant host now passes four checks, in this order:

| # | Check | Failure |
| --- | --- | --- |
| 1 | The host maps to an ACTIVE tenant | unknown/provisioning → 404, suspended → 423 |
| 2 | The session was made on this tenant | 401 `session_tenant_mismatch` |
| 3 | The person has an active membership here, and the role holds the endpoint's permission code | 401 / 403 `permission_denied` |
| 4 | The object belongs to an outlet the person works at | 403 `outlet_forbidden`, or left out of lists |

The developer's guide to all of this is [AUTH_AND_PERMISSIONS.md](../AUTH_AND_PERMISSIONS.md).

---

## 3. What was built, task by task

### 1.1 Provisioning: service, command, Celery task

**What:** creating a restaurant ("tenant") from nothing, in [`apps/shared/tenancy/services.py`](../../apps/backend/apps/shared/tenancy/services.py).

**How it works:**

1. `request_provisioning()` checks the **slug**: 3–30 characters, lowercase letters, digits and `-`, starting with a letter. Reserved words (`admin`, `www`, `api`, `app`, `static`, `mail`, `menu`, `help`, `status`, `public`) and the `pg-` prefix are refused.
2. It creates the `Client` row with status `PROVISIONING` and the `Domain` `<slug>.<BASE_DOMAIN>` (`desirasoi.localhost` in development).
3. It records a `REQUESTED` event with the owner's details, then starts the work (now, or as a Celery job).
4. `run_provisioning()` runs four **steps**. Each step runs in its own transaction and writes a `ProvisioningEvent` row (SUCCEEDED or FAILED with the error):

| Step | Does |
| --- | --- |
| `SCHEMA` | Creates the PostgreSQL schema and runs all tenant migrations (or, on a retry, brings an existing schema up to date) |
| `SEED` | Copies the role catalogue into the schema; creates outlet `MAIN` |
| `OWNER` | Creates the owner's account, or links an existing one (T1); gives them the OWNER membership; emails a "set your password" link if they have no password yet |
| `ACTIVATE` | Status → `ACTIVE`. Only now does the host answer |

**If a step fails (T5):**
- The tenant stays `PROVISIONING`, and its host keeps answering 404.
- Running provisioning again skips the steps already marked SUCCEEDED and continues from the failed one.

**Two requests for the same slug (T6):** the second gets a clean `validation_error` on `slug`.

**Three ways to start it:**

| Way | Use |
| --- | --- |
| `python manage.py provision_tenant --slug … --name … --owner-email … [--owner-password …] [--outlet-name …] [--async]` | Development and support. Re-running it for a slug resumes a failed set-up; for an ACTIVE tenant it does nothing |
| Celery task `tenancy.provision_tenant` | What the API uses. Retries itself up to 3 times on database connection blips only |
| `POST /api/v1/superadmin/tenants/` (admin host, platform superadmin) | Answers 202 at once; the work happens in the worker. Other endpoints: list/search/filter, detail with the provisioning events, `retry`, `suspend` and `activate` (a reason is required) |

**Suspending a tenant (T4)** deletes all its sessions. From then on every API call on its host answers `423 tenant_suspended`, and the web app shows a clear notice.

Platform actions (provision requested, retried, activated, suspended, reactivated) are written to `SaaSAuditEvent`. That is an append-only log in the public schema.

**Database guards added:**
- One primary domain per tenant (a partial unique index).
- `Client.status` is indexed.
- `TENANT_REJECT_EXISTING_SCHEMA = True`: a new tenant can never silently adopt a schema left behind by an old one.

### 1.2 Users, memberships, outlet access, permission codes as data, role seeding

**What:**

| Model | Schema | Holds |
| --- | --- | --- |
| `TenantMembership` | public | `(user, tenant, role, status)`; unique per user and tenant; status INVITED / ACTIVE / SUSPENDED / REMOVED |
| `Role`, `RolePermission` | tenant | The tenant's roles and the permission codes each one has |
| `OutletAccess` | tenant | `(user_id, outlet)`: which outlets a person works at |
| `Outlet` | tenant | Minimal now (`code`, `name`, `is_active`); Sprint 2 adds the rest |

**Permission codes are data.** The build plan §3 table is typed in once, as code, in [`apps/tenant/access/catalog.py`](../../apps/backend/apps/tenant/access/catalog.py): 35 codes, with the default set for each of the seven roles. Provisioning copies it into the new schema, and `manage.py sync_roles` re-copies it into existing tenants after a change.

Codes ending in `.request` (`billing.void.request`, `orders.cancel_after_kot.request`, `billing.complimentary.request`) mean "may ask for it, with a manager's PIN". Owner and Admin have every code except the `.request` ones, since they never need to ask.

**Staff management API** (`users.manage`: Owner and Admin):

| Endpoint | Does |
| --- | --- |
| `GET /api/v1/members/` | List people, with role and outlets |
| `POST /api/v1/members/` | Add someone. A new email gets an account and a "set your password" email; an existing account (from another restaurant) is simply linked, with no second account |
| `GET/PATCH /api/v1/members/{id}/` | Change role and/or outlets |
| `POST /api/v1/members/{id}/deactivate` · `/reactivate` | Switch someone off or on |

**Rules enforced by the service:**

| Rule | Plan reference |
| --- | --- |
| Only an Owner may create, change or switch off an Owner; Admin is "everything except Owner" | §3 |
| The last active Owner can't be demoted or switched off | T9 |
| Manager, Cashier, Kitchen, Waiter and Inventory need at least one outlet; Owner and Admin always see all outlets (their outlet rows are removed) | §3 |
| A role change logs the person out on this restaurant: they sign in again with the new rights | T3 |
| Deactivation logs them out at once; they can't sign in until reactivated | T2 |
| Removing an outlet takes effect on their next request; no new sign-in needed | T8 |

Each change writes an audit event: `member.added`, `member.role_changed` (with before/after), `member.outlets_changed`, `member.deactivated`, `member.reactivated`.

Why roles live in the tenant schema and outlet access isn't on the membership row: [ADR 0008](../ADR/0008-roles-permissions-outlet-access.md).

### 1.3 Sign-in, sign-out, me, CSRF, password reset, tenant-bound sessions (AUTH-01…10, 12)

**Endpoints:** `auth/csrf`, `auth/login`, `auth/logout`, `auth/me`, `auth/password/reset`, `auth/password/reset/confirm`, `auth/password/change`, `auth/pin`, `tenant/context` (full table in [AUTH_AND_PERMISSIONS.md §2](../AUTH_AND_PERMISSIONS.md#2-signing-in)).

| Requirement | How it's met |
| --- | --- |
| Log in on your restaurant's own address only (AUTH-01, AUTH-04) | Login checks for an ACTIVE membership in the host's tenant. Platform superadmins sign in on `admin.localhost` only; nobody signs in on the bare `localhost` |
| Don't reveal which emails exist | Wrong password, unknown email, suspended membership, member of another restaurant: all answer `400 invalid_credentials` "Email or password is wrong." Password reset always answers 202 |
| Session cookie (AUTH-05/06) | HttpOnly, host-only, SameSite=Lax, stored in the database (`UserSession`) with `user_id` and `tenant_schema` columns ([ADR 0003](../ADR/0003-session-store.md)). On another tenant's host: `401 session_tenant_mismatch` |
| CSRF (AUTH-07) | Every write needs `X-CSRFToken`. Login and password reset are anonymous, so their views check CSRF themselves (DRF skips it for anonymous users) |
| Timeouts (AUTH-10) | Idle 12 h (activity extends it, at most one database write per 5 minutes); absolute 7 days from sign-in. Both in `.env` |
| Brute force (AUTH-09) | 5 failures in 15 minutes per email **and** per IP address → locked for 15 minutes (`429`, `Retry-After`), even with the right password. Audited (`auth.login_failed`, `auth.login_locked`) |
| Password reset (AUTH-03, T10) | Emailed link `/reset-password?uid=…&token=…`, valid 30 minutes and once only (Django's token changes with the password). Using it ends **all** the user's sessions everywhere. The request endpoint is also limited to 10 per hour per IP |
| Passwords (AUTH-02) | Argon2 hashing; at least 10 characters, not common, not all digits, not too like the email |
| Revocation (AUTH-08) | Log-out deletes the session. Deactivation or a role change deletes that person's sessions on this restaurant; a password reset deletes them everywhere (full table in [ADR 0003](../ADR/0003-session-store.md#as-built-sprint-1)) |
| Audit (AUTH-12) | Log-in, failed log-in, lockout, log-out, reset requested, reset done, password changed, and every role or outlet change are written to the tenant's audit log |
| Email case/spaces (T12) | Trimmed and lowercased before lookup |
| `me` | User, role and role name, the permission codes, outlets (or "all"), whether a PIN is set: everything the UI needs in one call |

Expired session rows are deleted daily by a Celery Beat job (`identity.clear_expired_sessions`, 22:00 UTC).

### 1.4 DRF permission classes

[`common/permissions.py`](../../apps/backend/common/permissions.py):

| Piece | Job |
| --- | --- |
| `IsTenantMember` | Signed in **and** an active member of this tenant. If the membership was switched off behind the scenes, the session is deleted and the answer is 401 |
| `HasPermission` | Reads `required_permission` from the view (one code, or one per HTTP method/action) and checks the role's codes. 403 `permission_denied` names the missing code in `details.permission` |
| `filter_by_outlets(qs, request)` | Lists: Owner/Admin see everything, others only rows of their outlets |
| `check_outlet(request, outlet_id)` / `OutletObjectPermission` | Single objects and writes: 403 `outlet_forbidden` |

The person's role, codes and outlets are loaded once per request (`get_access`) and cached on the request.

### 1.5 Manager PIN and the approval helper

- **Setting a PIN:** `PUT /api/v1/auth/pin` sets your own PIN (4–6 digits). You must re-enter your password. The PIN is stored hashed.
- **Approving:** [`authorize(request, code, outlet_id=…, approval=…)`](../../apps/backend/apps/tenant/access/approvals.py) is the one function every approvable action will call (voids in Sprint 4, refunds, cancellations after the KOT). It returns who did the action and who approved it, so both can be saved and audited.
- **Brute force (T11):** 5 wrong PINs within 10 minutes lock that PIN for 15 minutes, and the lock is audited.
- **Choosing an approver:** `GET /api/v1/approvals/approvers?permission=…&outlet=…` lists the people who can approve that action at that outlet and have a PIN set.

Why it is a single step rather than a separate approval token: [ADR 0009](../ADR/0009-manager-pin-approval.md).

### 1.6 Audit log

- **Tenant log:** `TenantAuditEvent` in each tenant schema. Each row records the action, actor and their role, approver, outlet, target, data (before/after), IP, user agent, request ID and time.
- **Platform log:** `SaaSAuditEvent` in the public schema, for platform actions.

**Append-only, twice over:**
1. The Django model refuses to update or delete a row, even through bulk `update()`/`delete()`.
2. A PostgreSQL trigger refuses `UPDATE`/`DELETE` on the table, so even raw SQL can't change history.

`record_event()` fills in actor, role, IP, user agent and request ID from the request. It also blanks any value whose key contains `password`, `pin`, `token`, `secret` or `otp`.

**Reading it:** `GET /api/v1/audit/events/` (`audit.view`: Owner, Admin, Manager).
- Newest first, cursor-paginated.
- Filters by action and target.
- Managers see only their own outlets' events.

### 1.7 Tests: ISO-1, ISO-5, ISO-6 and the role matrix

The test suite now provisions **two real tenants**, `desirasoi` and `testcafe`, once per run, through the real provisioning service. Each test then gets one user per role in each tenant (`env_a`, `env_b` in [`tests/conftest.py`](../../apps/backend/tests/conftest.py)). See [section 7](#7-what-the-tests-prove) for what each file proves.

**The role matrix** ([`tests/test_role_matrix.py`](../../apps/backend/tests/test_role_matrix.py)) does three things:
1. It re-types the build plan §3 table independently and checks the catalogue against it.
2. It calls **every protected endpoint as every one of the seven roles** (12 endpoints × 7 roles = 84 calls) and expects 403 exactly when the role lacks the code.
3. It fails if a new tenant endpoint isn't added to the matrix, so later sprints can't skip it.

### 1.8 Frontend: sign-in, tenant context, permission-aware navigation, 401/403

| Piece | File | What it does |
| --- | --- | --- |
| Sign-in pages | `app/(auth)/login`, `forgot-password`, `reset-password` | Headed with the restaurant's own name (from `/tenant/context`), so staff can see they're on the right restaurant. Show the API's message for every failure. "Forgot password" gives the same answer for every email. The reset page is also the "set your first password" page for invited staff, and explains an expired or used link |
| Session | `components/session/SessionProvider.tsx` | Loads `/tenant/context` and `/auth/me` once the page shell is on screen. Provides `useSession()` and `useCan(...)` |
| 401 | same | Any 401, at load or later (session ended by a role change, a deactivation or a password reset elsewhere), goes to `/login?next=<this page>`. After sign-in the user returns to that page. `next` must be a path on this site (`lib/auth/redirect.ts`) |
| 423 / 404 | same | "This restaurant's account is suspended" / "No restaurant at this address" |
| 403 | `components/ui/Forbidden.tsx`, `ApiErrorState.tsx`, `components/session/RequirePermission.tsx` | Says why access is missing (role, or outlet) and whom to ask; shows the request ID |
| Navigation | `lib/nav.ts`, `components/layout/Sidebar.tsx` | Each item lists the codes that make it visible (`anyOf`); a cashier never sees Kitchen, Inventory, Menu or Settings |
| User menu | `components/layout/UserMenu.tsx` | Name, email, role, outlets, **Log out** |
| Overview | `components/overview/Overview.tsx` | Owner, Admin and Manager see the sales overview (empty for now); other roles get a welcome naming their role and outlets |

Why the session is read in the browser and not on the Next.js server: [ADR 0010](../ADR/0010-frontend-session-in-browser.md).

---

## 4. Where this differs from the plan, and why

| Plan said | We did | Reason |
| --- | --- | --- |
| Outlets in Sprint 2 (task 2.1) | A minimal `Outlet` model now; Sprint 2 extends it | Outlet scoping (layer 3) and its tests belong to Sprint 1 |
| Outlet access on the membership (ADR 0002 sketch) | `OutletAccess` in the tenant schema | Outlets are tenant tables; a cross-schema link is forbidden (ADR 0008) |
| "Approval flow" (no mechanism given) | One-step approval inside the action's request | No extra round trip, nothing to replay (ADR 0009) |
| Superadmin is LATER (§1.4) | A small superadmin **API** (provision, list, retry, suspend, reactivate), no UI | Provisioning from a web request and suspension (T4) needed an entry point. A UI stays LATER |
| Branding from `RestaurantProfile` | `/tenant/context` returns the tenant's name and initial; subtitle/accent/logo are empty | `RestaurantProfile` is Sprint 2.1; the endpoint's shape is final, so the UI won't change |
| — | API timestamps always rendered in UTC (`...Z`) | The API contract says UTC, but Django's `TIME_ZONE` is Asia/Kolkata. A small middleware fixes this for `/api/` |
| — | Login lockout counters in Redis; PIN lockout in the database | A Redis restart only resets login counters (acceptable). A PIN lockout must survive, because a PIN is short |

---

## 5. Problems found during the sprint and how they were solved

| Problem | Cause | Fix |
| --- | --- | --- |
| First login returned 500 (`'AnonymousUser' has no attribute 'public_id'`) | DRF had already cached the anonymous user on the request before `login()` ran | The login view sets `request.user` after a successful login. Tested |
| Saving a session failed with "null value in column created_at" | Django's database session store rebuilds the row and forces an UPDATE, so `auto_now_add` fields are written as NULL | Field removed (migration `identity/0003`, added on top so existing databases keep their data); the absolute timeout uses a timestamp inside the session instead (ADR 0003) |
| Timestamps came back as `+05:30` | `TIME_ZONE = "Asia/Kolkata"` | `UtcApiMiddleware` activates UTC for `/api/` requests. A test checks the `Z` |
| Audit rows from login had no role | The audit helper filled the actor but not the role when the caller passed the actor | It now fills the role whenever the actor is the signed-in user |
| Tests lost their tenant schema mid-test | The "reset to public after every Celery task" signal also ran for tasks executed inline in tests | The reset skips tasks that run eagerly (inline); real worker tasks still reset |
| Lockout needed the remaining wait time | Django's Redis cache has no `ttl()` | The lock stores its end time as a value (`…:until`) |
| Password-reset and invite emails never arrived in tests | They're sent `on_commit`, and a test's transaction is never committed | A test fixture runs `on_commit` callbacks straight away |
| The role matrix failed for KITCHEN on "reactivate" | The test suspended the kitchen user, then made the call **as** that same user (logged out → 401) | The member endpoints act on a separate target person |
| OpenAPI generation failed with warnings | drf-spectacular calls `get_queryset()` without a signed-in user | Views return an empty queryset during schema generation (`swagger_fake_view`) |
| "Forgot password" would have crashed the web client | The 202 answer has no body and the client always parsed JSON | The client parses only non-empty bodies. Tested |
| The tenant layout couldn't pass a function to the session provider | Functions can't cross from a Server Component to a Client Component | Plain children plus a small client `TenantShell` |
| React Compiler lint: "Cannot access refs during render" | `logout` read a ref and ended up in the session object used during render | `logout` switches off the 401 redirect through the API client instead |
| Celery warned that the task `queue=` option is deprecated | Celery 6 removes it | `CELERY_TASK_ROUTES` sends the email task to the `notifications` queue |
| mypy found 29 issues in the new code | Mostly the untyped django-tenants manager and stub gaps | Typed variables and a few narrow `type: ignore`s with a reason. Strict mypy passes |

---

## 6. How to check it yourself

```sh
docker compose up -d --build --wait

# Two restaurants side by side (development passwords only)
docker compose exec backend python manage.py provision_tenant --slug desirasoi \
    --name "Desi Rasoi" --owner-email owner@desirasoi.test --owner-password dev-owner-pass-123
docker compose exec backend python manage.py provision_tenant --slug testcafe \
    --name "Test Cafe" --owner-email owner@testcafe.test --owner-password dev-owner-pass-123

SMOKE_PASSWORD=dev-owner-pass-123 sh scripts/smoke.sh
```

Expected smoke output (real output in [BUILD_STATUS.md](../BUILD_STATUS.md)):

```
ok    proxy health (200)
ok    backend ready (db + redis) (200)
ok    frontend app shell (200)
ok    unknown API path is a JSON 404 (404)
ok    unknown tenant host is a 404 (404)
ok    desirasoi owner logs in (200)
ok    desirasoi owner lists outlets (200)
ok    testcafe owner logs in (200)
ok    testcafe owner lists outlets (200)
ok    desirasoi session refused on testcafe (401 session_tenant_mismatch)
```

**In the browser:**

1. Open http://desirasoi.localhost/login. The page says "Desi Rasoi". Sign in as `owner@desirasoi.test`. You see the full sidebar and the user menu.
2. Open http://testcafe.localhost in the same browser. You land on the login page: the Desi Rasoi session doesn't count there.
3. Add a cashier as the owner (the commands are in [DEVELOPMENT.md](../DEVELOPMENT.md#try-it-with-different-roles)). Open the "set your password" email in Mailpit at http://localhost:8025 and follow its link. Sign in as the cashier: Kitchen, Inventory, Menu and Settings are gone from the sidebar.
4. Try a wrong password five times: the sixth attempt says to wait, even with the right password.

---

## 7. What the tests prove

**Backend: 276 tests** (was 66; real PostgreSQL and Redis; 95% line coverage):

| File | Tests | Proves |
| --- | --- | --- |
| `test_isolation.py` | 36 | **ISO-1**: another tenant's outlet or member, by its real ID, is 404 on this host, can't be changed, and never appears in lists; guessed UUIDs are 404. **ISO-5**: A's session on B's host → 401 `session_tenant_mismatch`; a user with no membership in B can't sign in there; a member of both has two separate sessions. **ISO-6**: no restaurant user of any role reaches `/api/v1/superadmin/*`, on any host |
| `test_role_matrix.py` | 88 | The catalogue equals the plan §3 table; provisioned tenants store it; `sync_roles` repairs drift; every endpoint × every role answers 403 exactly when the role lacks the code; no tenant route escapes the matrix |
| `test_provisioning.py` | 29 | Slug rules and reserved words; a full set-up gives a working tenant (schema, roles, outlet, owner, audit); a failed step is resumed, not repeated (T5); duplicate slug is a clean error (T6); existing owner account linked (T1); a tenant still provisioning is 404; the command is re-runnable; superadmin API provisions, suspends (sessions ended, 423) and refuses non-superadmins |
| `test_auth.py` | 19 | Login binds the session to the tenant; every failure looks the same; deactivated members can't sign in; lockout after 5 failures (AUTH-09); CSRF required on login; logout deletes the session; absolute and idle timeouts; reset flow ends all sessions; reset link single-use (T10) and expires after 30 minutes; unknown or foreign email sends nothing; weak passwords refused; password change keeps only this session; Argon2; no sign-in on the bare host; superadmin can't sign in on a tenant host |
| `test_members.py` | 14 | Outlet scoping for lists and objects; outlet removal applies on the next request (T8); approver list respects outlet and PIN; adding staff sends the invite; an existing user is linked; scoped roles need an outlet; deactivation logs out at once (T2); role change logs out and new rights apply (T3); the last Owner is protected (T9); Admin can't touch Owners |
| `test_approvals.py` | 8 | Holder needs no approval; requester + PIN is approved and both IDs returned; missing PIN → `approval_required`; Kitchen can't even ask; approver must hold the code for that outlet; 5 wrong PINs lock for 15 minutes and are audited, then it works again (T11); the 10-minute window restarts; PIN hashed and validated |
| `test_audit.py` | 12 | Redaction; the ORM refuses changes and deletes; the database trigger refuses raw `UPDATE`/`DELETE` on both logs; the endpoint is read-only, newest first, cursor-paginated, UTC; managers see only their outlets' events; login, role change and logout are recorded |
| `test_sessions.py` | 4 | Revocation by user and by tenant; the expired-session cleanup task; `tenant_scope` switches and always returns to public, even after an exception (ISO-7 groundwork); unknown or suspended tenants are refused |
| Sprint 0 files | 66 | Unchanged and still passing |

**Frontend: 65 tests** (was 32):

| File | Proves |
| --- | --- |
| `SessionProvider.test.tsx` | Loads user and tenant, exposes permissions; signed-out → `/login`; a 401 on a later call → `/login`; 423 shows the suspended notice; 404 says "no restaurant at this address"; error → "Try again" works; logout calls the API and goes to `/login` |
| `LoginForm.test.tsx` | Signs in and returns to `?next=`; ignores a `next` pointing at another site; shows the API's message and clears the password; fetches the CSRF cookie first when missing |
| `ResetPasswordForm.test.tsx` | Sets the password from the link; catches a typo before calling the API; shows the API's password rules by the field; explains an expired/used link; refuses a link with no uid/token |
| `redirect.test.ts` | `safeNext` accepts same-site paths only (rejects `//`, `/\`, `https:`, `javascript:`) |
| `nav.test.ts`, `AppShell.test.tsx` | A kitchen user sees only Overview, Kitchen, Inventory, Menu; a cashier never sees Kitchen/Inventory/Menu/Settings; empty groups vanish; every item but Overview names a permission; user menu shows the person and logs out |
| `client.test.ts` | Adds: an empty 202 answer is fine |

---

## 8. Rules established for all future work

In addition to the Sprint 0 rules:

1. **Every tenant endpoint** has `permission_classes = [IsTenantMember, HasPermission]` and a `required_permission`, and is listed in `ENDPOINTS` in `test_role_matrix.py` (the guard test enforces this).
2. **Lists of outlet data** go through `filter_by_outlets`; single objects and writes through `OutletObjectPermission` / `check_outlet`.
3. **Approvable actions** call `authorize()` and store both the actor and the approver.
4. **Every action in build plan §6.10** calls `record_event()`. The audit log is never updated or deleted.
5. **Celery tasks** take a schema name and IDs, never objects, and work inside `tenant_scope()`.
6. **Changing what a role may do** means editing `catalog.py` **and** the plan table in the test, then running `sync_roles`.
7. **Frontend:** hide what the role can't use (`useCan`, nav `anyOf`), but always handle 403 too; never treat hiding as security.

---

## 9. What is not done

| Item | Status | What's needed |
| --- | --- | --- |
| **Sprint 1 on GitHub CI** | All checks pass locally; nothing committed or pushed yet. The CI compose job now also provisions both tenants and runs the two-tenant smoke checks | Commit, push, confirm all three jobs pass, record the run in BUILD_STATUS.md |
| Click-through in a real browser | Pages are checked by component tests, a production build, HTTP checks of every page through the proxy, and the exact API sequence the pages make (curl) | A person, or a Playwright suite, should click through login → reset → logout once |
| Screens for managing staff and setting a PIN | API done and tested; no screens yet | Staff screen with Settings (Sprint 2); PIN screen with the first approvable action (Sprint 3–4) |
| Superadmin UI | API only, on `admin.localhost` | LATER (build plan §1.4) |
| Restaurant branding (subtitle, accent, logo) | Endpoint returns name and initial; other fields empty | `RestaurantProfile`, Sprint 2.1 |
| Real email delivery | Mailpit in development | Email provider with production settings, Sprint 6 |

**Next sprint:** Sprint 2, restaurant set-up and menu (build plan §4): restaurant profile, outlets in full, areas and tables, kitchen stations, tax configuration, invoice series and the menu.
