# Project Memory

## Project Overview

Restaurant OS (`restaurant-saas`) is a multi-tenant restaurant management SaaS covering POS billing, kitchen order tickets (KOT), recipe-based inventory, and reporting. Each restaurant is isolated as a tenant with its own PostgreSQL schema accessed via its own subdomain.

## Current Architecture

- **Backend**: Django 5.2 LTS + Django REST Framework + `django-tenants`, Celery (worker + beat), PostgreSQL 18, Redis 8, SeaweedFS (S3-compatible dev object storage), Mailpit (dev email capture).
- **Frontend**: Next.js 16 (App Router, strict TypeScript, Tailwind CSS 4), Vitest, `openapi-typescript` generated API types (`apps/frontend/lib/api/schema.d.ts`).
- **Reverse Proxy & Infra**: Caddy (`infra/proxy/Caddyfile`), Docker Compose (`docker-compose.yml`), GitHub Actions CI (`.github/workflows/ci.yml`).
- **Docs & Planning**:
  - Architecture Decision Records in `docs/ADR/` (`0001`–`0013`).
  - Sprint reports in `docs/sprints/` (`SPRINT_0.md`, `SPRINT_1.md`, `SPRINT_2.md`).
  - Access-control guide `docs/AUTH_AND_PERMISSIONS.md`.
  - Build/test tracking in `docs/BUILD_STATUS.md`.
  - Product/planning docs at the repo root (`Competitor Analysis — Restaurant OS.md`, `PRD — Multi-Tenant Restaurant Management SaaS (1).md`, `Restaurant_OS_Phase1_Core_POS_Build_Plan.md`).

## Important Decisions

- Business logic belongs in `services.py` inside `transaction.atomic()`, reads in `selectors.py`, keeping views thin.
- Monetary values use `Decimal` on the backend and integer paise (`BigInt`) on the frontend (serialized as strings over the API).
- Uniform error payload shape (`common/errors.py`) and paginated list endpoints.
- Tenant resolution strictly from hostname; cross-tenant IDs return 404.
- Detailed ADRs are maintained in `docs/ADR/0001` through `0013`.
- Sprint 1:
  - Roles, permission codes (`apps/tenant/access/catalog.py`), outlet access and manager PINs live in each tenant schema (ADR 0008). `TenantMembership` (user, tenant, role, status) lives in the public schema.
  - Manager approval is one step, inside the action's own request, via `authorize()` (ADR 0009).
  - The frontend reads the session in the browser through `SessionProvider` (ADR 0010).
  - Every tenant endpoint uses `IsTenantMember` + `HasPermission` and must be listed in `tests/test_role_matrix.py`.
  - The audit log is append-only (Django guard plus a Postgres trigger).
- Sprint 2:
  - Menu price: the variant price wins; outlet overrides only for items without variants; stations are chosen per outlet on `OutletMenuItem` (ADR 0011).
  - Invoice numbers: `InvoiceSeries` row locked in the issuing transaction; FY from issue time; prefix locked after the first number; offline number blocks designed, not built (ADR 0012).
  - Tenant-wide defaults come from a data migration; per-outlet ones from `ensure_outlet_setup()`; the seed uses placeholders and the go-live checklist stays red until they are replaced (ADR 0013).
  - Editable objects carry `version`; stale saves get `409 concurrent_update`.

## Current State

- Sprint 0 (Foundation) is marked complete locally in `docs/BUILD_STATUS.md`.
- Sprint 1 (tenancy, auth, roles) is implemented and its gate passed locally on 2026-12-09:
  - Backend: 276 tests, 95% coverage; ruff, strict mypy, migrations and OpenAPI checks clean.
  - Frontend: 65 tests; lint, typecheck and the production build pass.
  - Two-tenant smoke test passes.
- Sprint 2 (restaurant set-up and menu) is implemented and its gate passed locally on 2026-12-09:
  - Backend: 676 tests, 94% coverage, 66 API operations.
  - Frontend: 77 tests; lint, typecheck and the production build pass.
  - The smoke test has 13 checks; `seed_desi_rasoi` is re-runnable.
- Sprints 1 and 2 are **uncommitted** in the working tree.
- Repository inside `restaurant-saas/` is pushed to GitHub remote `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git` on branch `main` (commits `935ee72`, `e1a5126`).
- Local Docker Compose stack (`restaurant-os`) runs all ten services healthy.
- Dev database has tenants `desirasoi` and `testcafe`:
  - Owners `owner@<slug>.test`, dev password `dev-owner-pass-123`.
  - Desi Rasoi also has dev cashier `cashier@desirasoi.test` / `asha-cashier-pass-42`, created while verifying the invite flow.

## Known Issues

- GitHub Actions CI has not run on GitHub since the `setup-uv` tag fix; Sprint 1 has not run on CI at all.
- On the local Windows development machine, a Windows Application Control policy blocks native Python extension DLLs and Next.js's SWC binary. Backend commands and `next build`/`next dev` therefore run inside Docker (noted in `docs/BUILD_STATUS.md`).
- Host `python` is blocked too and hangs when piped stdin; use the backend container (`docker compose exec -T backend python …`).
- **Open decision:** GST Rule 46 allows 16 characters in an invoice number; the PRD format `DRV/2026-27/000123` has 18. Must be settled before Sprint 4 issues numbers (ADR 0012).
- On 2026-12-09 `pnpm build` ran natively on this machine; the Application Control block on Next's compiler did not apply.
- Sprint 1 screens have not been clicked through in a real browser (verified by component tests, the build, HTTP checks and curl API flows).

## Pending Work

- Commit and push Sprints 1 and 2 (when the user asks); confirm all three CI jobs pass; record the run in `docs/BUILD_STATUS.md`.
- Sprint 3: orders and KOT. It also registers the real S5/S6 guards (open orders, occupied tables).
- Get Desi Rasoi's real legal details (GSTIN, legal name, FSSAI, phone, registration type) and the accountant's check of the tax templates.
- Screens still missing: staff management and setting a PIN (APIs exist); image uploads (URLs only); the superadmin UI is LATER.

## Interaction History

### 2026-12-08 01:11

**User Request**
> Initialize git inside `d:\firebox\Resturant System Pragyan\restaurant-saas`, add the remote `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`, commit on `main`, and push.

**Exploration**
- Inspected `d:\firebox\Resturant System Pragyan` and `d:\firebox\Resturant System Pragyan\restaurant-saas`.
- Confirmed `restaurant-saas/.git` already existed on branch `main` with no commits and no configured remotes.
- Verified `git ls-remote https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git` returned empty (new remote repository).
- Inspected `restaurant-saas/.gitignore`, `restaurant-saas/.env.example`, `restaurant-saas/README.md`, and `restaurant-saas/docs/BUILD_STATUS.md`.
- Verified `.env`, `node_modules/`, `.venv/`, and `__pycache__/` are ignored by `.gitignore` and excluded from `git add --dry-run .`.

**Work Done**
- Created `memory.md` inside `restaurant-saas/` to maintain project memory in the repository.
- Ensured git repository initialization inside `restaurant-saas/`, staged 107 files (excluding `.env`, `node_modules/`, etc.), committed on `main`, added remote `origin` (`https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`), and pushed to `origin/main`.

**Files Changed**
- `memory.md`
  - Created project memory file documenting architecture, current state, and this repository initialization/push task.

**Verification**
- Verified `git add --dry-run .` excludes `.env` and `node_modules/`.
- Verified `git -C "restaurant-saas" status` reports `On branch main`, `Your branch is up to date with 'origin/main'`, `nothing to commit, working tree clean`.
- Verified `git -C "restaurant-saas" ls-remote origin` reports `935ee72ab409b38f98abc41996a409abdafb1e81` at `refs/heads/main`.

**Response**
- Confirmed that `restaurant-saas` was initialized/committed on `main`, linked to `origin` (`https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`), and pushed to GitHub.

**Git**
- Branch: main
- Commit: 935ee72ab409b38f98abc41996a409abdafb1e81 (`chore: initial commit for restaurant-saas`)
- Push: successful (`main -> main` on `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`)
- Status: clean at commit time; `memory.md` updated locally with final commit/push metadata afterwards.

**Notes**
- Note that the parent directory `d:\firebox\Resturant System Pragyan` also had an empty `.git` directory with no commits; per user instruction, all git initialization, remote setup, commit, and push were performed inside `d:\firebox\Resturant System Pragyan\restaurant-saas`.

### 2026-12-08 01:46

**User Request**
> Check if the frontend is running (`frontent chal raha hai kya dekho?`).

**Exploration**
- Read `memory.md` and `docker-compose.yml`.
- Checked `git -C "restaurant-saas" status`, which showed branch `main` up to date with `origin/main` plus uncommitted local Sprint 1 backend and documentation changes in the working tree.
- Checked `docker compose -f "restaurant-saas/docker-compose.yml" ps -a`: `restaurant-os-frontend-1` was `Up 44 minutes (healthy)` on `3000/tcp` and `restaurant-os-proxy-1` was `Up 48 minutes (healthy)` exposing `0.0.0.0:80->80/tcp` (all other stack services also healthy, `migrate` exited 0).
- Invoked the `browser` subagent to inspect `http://localhost`, which could not connect to Chrome because Chrome remote debugging (`DevToolsActivePort`) is not enabled on this machine.
- Inspected `docker compose -f "restaurant-saas/docker-compose.yml" logs --tail=25 frontend proxy`: `frontend-1` reported `Next.js 16.5.1` ready on `http://localhost:3000`, and `proxy-1` logs showed HTTP `200` responses served on `http://localhost/` (e.g., `/?_rsc=...`, `/favicon.ico`, JS chunks) alongside `200`/`401`/`500` API requests on `desirasoi.localhost` and `testcafe.localhost`.

**Work Done**
- Verified running status of the Docker Compose frontend and proxy containers and updated `memory.md`.

**Files Changed**
- `memory.md`
  - Updated `Current State` and appended the `2026-12-08 01:46` frontend status check interaction entry.

**Verification**
- `docker compose -f "restaurant-saas/docker-compose.yml" ps -a`: `frontend` and `proxy` (plus backend/db/redis/storage/worker/beat/mailpit) reported healthy.
- `docker compose -f "restaurant-saas/docker-compose.yml" logs --tail=25 frontend proxy`: confirmed Next.js 16.5.1 running and Caddy serving HTTP 200 responses for `http://localhost/`.
- Visual browser inspection via Chrome DevTools was blocked because `DevToolsActivePort` was not active in Chrome.

**Response**
- Reported that the frontend is running and healthy in Docker via `http://localhost` (Caddy proxy -> Next.js 16.5.1), noted the `DevToolsActivePort` limitation for automated Chrome inspection, and left uncommitted Sprint 1 backend files untouched.

**Git**
- Branch: main
- Commit: pending
- Push: pending
- Status: uncommitted local Sprint 1 WIP files remain in working tree; only `memory.md` staged/committed for this task.

**Notes**
- Do not stage unrelated local Sprint 1 backend WIP changes when committing `memory.md`.

### 2026-12-08 – 2026-12-09 (Sprint 1)

**User Request**
> "start with sprint 1 / mention what you do in docs so any one who read can have understand and have proper knowledge" (build plan Sprint 1, tasks 1.1–1.8).

**Exploration**
- Read the build plan Sprint 1 section, §3 roles table, §5 edge cases T1–T12, and PRD AUTH-01…12 and ISO-1…9.
- Read the Sprint 0 code and docs to follow their conventions.
- Read the bundled Next.js 16 docs (auth with Cache Components, `useSearchParams`, `useRouter`) before writing frontend code.

**Work Done**
- Backend, task by task:
  - 1.1 Provisioning service, command, Celery task and superadmin API.
  - 1.2 Memberships, outlet access, the permission catalogue and role seeding, plus the staff API.
  - 1.3 Sign-in, password and session endpoints with tenant-bound DB sessions and login lockout.
  - 1.4 DRF permission classes.
  - 1.5 Manager PIN and `authorize()`.
  - 1.6 Append-only tenant and platform audit logs.
  - 1.7 Tests: ISO-1/5/6, the role matrix and more.
- Frontend (1.8):
  - Login, forgot-password and reset-password pages.
  - `SessionProvider` with `useSession` / `useCan`.
  - Permission-aware sidebar and user menu with logout.
  - 401 → `/login?next=`, 423 suspended screen, 403 states.
- CI and smoke: CI provisions two tenants; `scripts/smoke.sh` checks the two-tenant gate when `SMOKE_PASSWORD` is set.
- Docs:
  - `docs/sprints/SPRINT_1.md` and `docs/AUTH_AND_PERMISSIONS.md`.
  - ADRs 0008–0010; ADR 0002 and ADR 0003 updated.
  - ARCHITECTURE, API_CONTRACT, DEVELOPMENT, docs/README, root README, BUILD_STATUS.

**Verification**
- Backend in container: ruff, format, mypy (95 files), `check`, `makemigrations --check`, spectacular (no warnings, schema unchanged); pytest 276 passed, 95% coverage.
- Frontend natively: gen:api unchanged, lint 0, typecheck 0, Vitest 65 passed; `docker compose build frontend` succeeded (5 static routes).
- Smoke test with `SMOKE_PASSWORD`: 10/10 ok, including `401 session_tenant_mismatch` across tenants.
- Invite flow through the real worker and Mailpit verified with curl.

**Git**
- Branch: main. Nothing committed or pushed (user did not ask).

**Notes**
- `transaction.on_commit` callbacks are run immediately in tests by an autouse fixture in `tests/conftest.py`.
- Deleting the dev DB volume was refused as destructive. Schema fixes are always new migrations, never a reset.

### 2026-12-09 21:56

**User Request**
> Read and thoroughly analyze `restaurant-saas/docs` (`note: no commit`).

**Exploration**
- Read all 18 markdown files inside `restaurant-saas/docs/`:
  - Core guides: `README.md`, `ARCHITECTURE.md`, `API_CONTRACT.md`, `AUTH_AND_PERMISSIONS.md`, `DEVELOPMENT.md`, `BUILD_STATUS.md`.
  - Sprint reports: `sprints/SPRINT_0.md`, `sprints/SPRINT_1.md`.
  - ADRs: `ADR/0001-stack-versions.md` through `ADR/0010-frontend-session-in-browser.md`.
- Checked `git -C "restaurant-saas" status -s` and `git -C "restaurant-saas" log -n 3 --oneline`: confirmed `main` is at `e1a5126` with uncommitted Sprint 1 working-tree changes.

**Work Done**
- Synthesized architecture, multi-tenancy isolation, auth/RBAC/PIN/audit flows, API/money/timezone contracts, ADR decisions, Sprint 0–1 status, open gaps, and Sprint 2 readiness for the user.

**Files Changed**
- `memory.md`
  - Recorded this documentation analysis interaction in `Interaction History`.

**Verification**
- Read-only documentation analysis; no code or config modified and no test commands run.

**Response**
- Delivered a structured, comprehensive analysis of all 18 files in `restaurant-saas/docs/` covering architecture, ADRs, security/auth model, API & financial rules, Sprint 0/1 progress, known gaps/risks, and next steps.

**Git**
- Branch: main (head `e1a5126`)
- Commit: none (user explicitly requested `note: no commit`)
- Push: none
- Status: Sprint 1 WIP + `memory.md` remain uncommitted in `restaurant-saas/`

**Notes**
- Key pre-Sprint-2/4 items highlighted from docs: push & verify GitHub CI (including `setup-uv@v10.4.2` fix + Sprint 1), resolve ADR 0005 accountant sign-off (decision D6) before Sprint 4 billing, and perform real-browser click-through testing.

### 2026-12-09 22:01

**User Request**
> Explain what an ADR is (`ADR kya hai ?`), while `docs/ADR/0003-session-store.md` is open.

**Exploration**
- Referenced already-read `docs/README.md`, `docs/DEVELOPMENT.md`, and `docs/ADR/0001`–`0010` (specifically `docs/ADR/0003-session-store.md`).

**Work Done**
- Explained the general concept of Architecture Decision Records (ADRs), their standard sections (`Context`, `Options`, `Decision`, `Consequences`), and how `restaurant-saas/docs/ADR/` uses them (`0001`–`0010`), using `ADR 0003` (session store & tenant binding) as a concrete example.
- Updated `memory.md`.

**Files Changed**
- `memory.md`
  - Added the `2026-12-09 22:01` interaction entry.

**Verification**
- Pure conceptual/documentation Q&A; no code changed and no tests run.

**Response**
- Provided a clear Hinglish explanation of ADRs, their structure, project rules around ADRs (`DEVELOPMENT.md`), and a walkthrough of `ADR 0003` plus the full list `0001`–`0010`.

**Git**
- Branch: main
- Commit: f8bfe7ced120685ed39c44f7f98c2cb4281b2e95 (`docs: update project memory after ADR Q&A`)
- Push: successful (`main -> main` on `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`)
- Status: `memory.md` committed/pushed; `memory.md` updated locally with final commit metadata; uncommitted Sprint 1 WIP remains unstaged.

**Notes**
- Uncommitted Sprint 1 working-tree files remain intentionally unstaged.

### 2026-12-09 22:06

**User Request**
> Explain all ADRs with clear examples (`muje sari example kar do achhe se`).

**Exploration**
- Reviewed all 10 ADRs (`docs/ADR/0001-stack-versions.md` through `docs/ADR/0010-frontend-session-in-browser.md`) previously read in this session.

**Work Done**
- Prepared a complete, example-driven Hinglish walkthrough of every ADR (`0001`–`0010`), highlighting the problem, chosen decision, rejected alternatives, and concrete real-world scenarios (such as ₹99.00 GST extraction, 00:40 AM business date cutoff, health check before tenant lookup, and 1-step manager PIN approval).
- Updated `memory.md`.

**Files Changed**
- `memory.md`
  - Added the `2026-12-09 22:06` interaction entry.

**Verification**
- Documentation explanation only; no application code modified and no tests executed.

**Response**
- Explained all 10 ADRs (`0001`–`0010`) with concrete examples in Hinglish.

**Git**
- Branch: main
- Commit: 1882fe29d3b4d02e8f398bea873d60105a49443a (`docs: update project memory after all-ADR examples`)
- Push: successful (`main -> main` on `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`)
- Status: `memory.md` committed/pushed; `memory.md` updated locally with final commit metadata; uncommitted Sprint 1 WIP remains unstaged.

**Notes**
- Uncommitted Sprint 1 working-tree files remain intentionally unstaged.

### 2026-12-09 22:10

**User Request**
> Explain `restaurant-saas/docs/sprints` (`ye samja do`).

**Exploration**
- Reviewed `docs/sprints/SPRINT_0.md` and `docs/sprints/SPRINT_1.md` previously read in this session.

**Work Done**
- Prepared a structured Hinglish walkthrough of both `SPRINT_0.md` (Foundation) and `SPRINT_1.md` (Tenancy, sign-in & roles), covering goals, tasks (`0.1`–`0.8` and `1.1`–`1.8`), deviations from the build plan, problems solved, test/gate proof, locked rules for Sprint 2+, and pending items.
- Updated `memory.md`.

**Files Changed**
- `memory.md`
  - Added the `2026-12-09 22:10` interaction entry.

**Verification**
- Pure documentation explanation; no code modified and no tests run.

**Response**
- Explained `SPRINT_0.md` and `SPRINT_1.md` thoroughly in Hinglish with key details and open items.

**Git**
- Branch: main
- Commit: ee13073404f49a476398228da26f87f15376d88b (`docs: update project memory after sprints explanation`)
- Push: successful (`main -> main` on `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`)
- Status: `memory.md` committed/pushed; `memory.md` updated locally with final commit metadata; uncommitted Sprint 1 WIP remains unstaged.

**Notes**
- Uncommitted Sprint 1 working-tree files remain intentionally unstaged.

### 2026-12-09 22:22

**User Request**
> Explain everything built in Sprint 1 and how to manually test it (`muje sprint 1 me kya kya bana hai vo batao meko uske manully test bhi karna hai kyuki`).

**Exploration**
- Checked `docker compose -f "restaurant-saas/docker-compose.yml" ps -a`: all 10 containers (`backend`, `beat`, `db`, `frontend`, `mailpit`, `proxy`, `redis`, `storage`, `worker`, plus `migrate` exited 0) are running and healthy.
- Read `restaurant-saas/scripts/smoke.sh` to verify exact headers (`Host`, `Referer`, `X-CSRFToken`), cookies (`csrftoken`, `sessionid`), and endpoints used in manual verification.
- Referenced `docs/sprints/SPRINT_1.md`, `docs/DEVELOPMENT.md`, `docs/API_CONTRACT.md`, `docs/AUTH_AND_PERMISSIONS.md`, and `memory.md` dev accounts.

**Work Done**
- Prepared a complete inventory of Sprint 1 deliverables (Browser UI vs API-only vs CLI/Worker) and a step-by-step manual testing guide for browser, Swagger/`curl.exe` (Windows PowerShell), Mailpit, and Docker CLI.
- Updated `memory.md`.

**Files Changed**
- `memory.md`
  - Added the `2026-12-09 22:22` interaction entry.

**Verification**
- Verified live Docker Compose service health (`ps -a`) and `scripts/smoke.sh` contents; no application code modified.

**Response**
- Listed everything built in Sprint 1 and gave step-by-step manual test instructions using the currently running Docker stack and existing dev accounts (`desirasoi`, `testcafe`).

**Git**
- Branch: main
- Commit: 639eafc122918a8038cb754dab539c0945d18fd3 (`docs: update project memory after Sprint 1 manual test guide`)
- Push: successful (`main -> main` on `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`)
- Status: `memory.md` committed/pushed; `memory.md` updated locally with final commit metadata; uncommitted Sprint 1 WIP remains unstaged.

**Notes**
- Uncommitted Sprint 1 working-tree files remain intentionally unstaged.

### 2026-12-09 22:26

**User Request**
> Provide login credentials (`login credenatil dena`).

**Exploration**
- Queried live dev database via `docker compose exec -T backend python manage.py shell` for `User` and `TenantMembership` rows: confirmed 3 active users (`owner@desirasoi.test` OWNER on `desirasoi`, `cashier@desirasoi.test` CASHIER on `desirasoi`, `owner@testcafe.test` OWNER on `testcafe`) and 0 platform superadmins.
- Referenced `memory.md` `Current State` and `docs/DEVELOPMENT.md` for the dev URLs and documented dev passwords.

**Work Done**
- Verified active accounts in the local database and prepared the exact login URLs, emails, roles, and documented dev passwords, plus the command to create a platform superadmin if needed.
- Updated `memory.md`.

**Files Changed**
- `memory.md`
  - Added the `2026-12-09 22:26` interaction entry.

**Verification**
- Read-only Django shell query confirmed all 3 memberships are `ACTIVE` and `is_active=True`.

**Response**
- Provided the 3 active dev tenant login credentials (`desirasoi` Owner, `desirasoi` Cashier, `testcafe` Owner) and noted that no platform superadmin exists yet.

**Git**
- Branch: main
- Commit: 8e5d3ce727af42fd4d23cd98330e94a6bc4832aa (`docs: update project memory after dev credentials lookup`)
- Push: successful (`main -> main` on `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`)
- Status: `memory.md` committed/pushed; `memory.md` updated locally with final commit metadata; uncommitted Sprint 1 WIP remains unstaged.

**Notes**
- Dev-only test credentials; no production secrets involved. Uncommitted Sprint 1 WIP remains unstaged.

### 2026-12-09 22:32

**User Request**
> Clarify whether Sprint 1 only built login and these individual pages (`sprint one me bas abhi login or sab ye indiviual pages hi bane hai kya ?`).

**Exploration**
- Listed all page files under `apps/frontend/app/` (`(auth)/login`, `(auth)/forgot-password`, `(auth)/reset-password`, `(tenant)/page.tsx`).
- Read `apps/frontend/lib/nav.ts` to confirm `Overview` is `available: true` while `Orders`, `POS & Billing`, `Kitchen`, `Inventory`, `Menu`, `Reports`, and `Settings` are `available: false` placeholders ("Soon").

**Work Done**
- Clarified the exact split between Sprint 1 frontend (4 live routes + session/permission shell) and backend (provisioning, multi-tenant auth/sessions, RBAC, outlet scoping, manager PIN approvals, append-only audit logs, superadmin/members APIs), plus what comes in Sprint 2+.
- Updated `memory.md`.

**Files Changed**
- `memory.md`
  - Added the `2026-12-09 22:32` interaction entry.

**Verification**
- Checked `apps/frontend/app/` directory listing and `apps/frontend/lib/nav.ts` directly; no code modified or tests run.

**Response**
- Confirmed that on the frontend only 4 pages exist right now (`/login`, `/forgot-password`, `/reset-password`, `/`), while most of Sprint 1's work is the backend security/tenancy/auth foundation, and listed what arrives in Sprint 2+.

**Git**
- Branch: main
- Commit: adfacc2e2cae8e2444bef8858b66a0ff58642b33 (`docs: update project memory after Sprint 1 UI scope Q&A`)
- Push: successful (`main -> main` on `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`)
- Status: `memory.md` committed/pushed; `memory.md` updated locally with final commit metadata; uncommitted Sprint 1 WIP remains unstaged.

**Notes**
- Uncommitted Sprint 1 WIP remains intentionally unstaged.

### 2026-12-09 22:44

**User Request**
> Ask where all the sprints are written across the repository (`spints sare konsi file kaha likhe gai`).

**Exploration**
- Searched markdown files in `restaurant-saas/` for `Sprint`, `Milestone`, and `Phase` headings.
- Read lines 173–285 of `Restaurant_OS_Phase1_Core_POS_Build_Plan.md` (`## 4. Sprint plan`, Sprints 0–6).
- Confirmed exact locations across `Restaurant_OS_Phase1_Core_POS_Build_Plan.md`, `PRD — Multi-Tenant Restaurant Management SaaS (1).md`, `docs/sprints/`, `docs/BUILD_STATUS.md`, and `memory.md`.

**Work Done**
- Mapped every file and line range where planned sprints (`0`–`6`), PRD milestones (`0`–`7`), completed sprint reports (`SPRINT_0.md`, `SPRINT_1.md`), and gate logs (`BUILD_STATUS.md`) live.
- Updated `memory.md`.

**Files Changed**
- `memory.md`
  - Added the `2026-12-09 22:44` interaction entry.

**Verification**
- Verified exact line numbers directly via `Select-String` and `read_file`; no code modified or tests run.

**Response**
- Listed every file and line range where all sprints (0–6) and milestones are documented, with a quick summary of what each sprint covers.

**Git**
- Branch: main
- Commit: b2a07cb04f486ad5eb4780521ce42182eea64bd6 (`docs: update project memory after sprints location map`)
- Push: successful (`main -> main` on `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`)
- Status: `memory.md` committed/pushed; `memory.md` updated locally with final commit metadata; uncommitted Sprint 1 WIP remains unstaged.

**Notes**
- Uncommitted Sprint 1 working-tree files remain intentionally unstaged.

### 2026-12-09 22:55

**User Request**
> Commit and push the remaining Sprint 0 changes (`tab tak tume sprint 0 ke changes jo the vo commit and push kar do`).

**Exploration**
- Inspected `git -C "restaurant-saas" show --name-only 935ee72` and `git -C "restaurant-saas" diff` for `.github/workflows/ci.yml`, `apps/backend/pyproject.toml`, and `docs/BUILD_STATUS.md`.
- Confirmed that Sprint 0's main codebase was already committed and pushed in `935ee72`, while the post-`935ee72` Sprint 0 follow-up edits (`setup-uv@v10.4.2` + `mypy` in `.github/workflows/ci.yml`, `mypy` in `pyproject.toml`/`uv.lock`, `docs/BUILD_STATUS.md`, etc.) are now interleaved in the same working-tree files with Sprint 1 changes (`provision_tenant` CI step, `argon2-cffi`, Sprint 1 status/docs). Only `docs/sprints/SPRINT_0.md` is purely Sprint 0.

**Work Done**
- Held off from committing/pushing mixed Sprint 0/Sprint 1 code/CI files to avoid breaking GitHub CI or partially splitting working-tree hunks without confirmation; explained the exact file overlap and offered clean options (commit Sprint 0+1 together after manual testing, or explicitly isolate Sprint 0 hunks).
- Updated `memory.md`.

**Files Changed**
- `memory.md`
  - Added the `2026-12-09 22:55` interaction entry.

**Verification**
- Inspected `git diff` and `git show 935ee72` directly; no code files modified or staged.

**Response**
- Explained that Sprint 0 core is already on GitHub (`935ee72`), showed which remaining Sprint 0 files are mixed with Sprint 1 changes (`ci.yml`, `pyproject.toml`, `BUILD_STATUS.md`, etc.), and asked whether to push everything together after Sprint 1 manual testing or isolate Sprint 0 hunks.

**Git**
- Branch: main
- Commit: b47f9955b1e9e3380fb04da6fa0286190f1e591f (`docs: update project memory with Sprint 0 commit overlap check`)
- Push: successful (`main -> main` on `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`)
- Status: `memory.md` committed/pushed; `memory.md` updated locally with final commit metadata; uncommitted Sprint 0 follow-up + Sprint 1 WIP remains unstaged.

**Notes**
- Do not push `.github/workflows/ci.yml` without either isolating out the Sprint 1 `provision_tenant` step or committing Sprint 1 together.

### 2026-12-09 22:58

**User Request**
> Commit and push Sprint 1 changes (`spirnt 1 ke bhi kar do push`).

**Exploration**
- Audited `git -C "restaurant-saas" status -uall --short`, file modification timestamps, and `git diff apps/backend/config/settings/base.py`.
- Discovered active, in-progress Sprint 2 edits written between `22:48` and `22:57` on `2026-12-09` inside `apps/backend/`:
  - New/modified Sprint 2 apps & helpers: `apps/tenant/restaurant/`, `apps/tenant/menu/` (including `pos.py`, `csv_import.py`), `apps/tenant/outlets/` (`0002_outlet_details_areas_tables_stations.py`, `models.py`, `guards.py`, `services.py`), `apps/tenant/audit/actions.py`, `common/business_date.py`, `common/changes.py`, `common/india.py`, `common/numbering.py`, `common/validation.py`, `common/versioning.py`.
  - `apps/backend/config/settings/base.py` already adds `"apps.tenant.restaurant"` and `"apps.tenant.menu"` to `TENANT_APPS`.
- Ran validation checks before committing:
  - Frontend (`apps/frontend`): `pnpm lint` passed, `pnpm typecheck` passed, `pnpm test` passed (`9` files, `65` tests).
  - Backend (in Docker): `ruff format --check .` failed (`3 files would be reformatted` in Sprint 2 WIP) and `mypy .` reported errors in `apps/tenant/outlets/services.py` (cancelled task after observing failures).

**Work Done**
- Blocked committing/pushing Sprint 1 right now per rule §13 ("Do not commit broken work") because Sprint 1 shared files (`base.py`, `outlets/`, `audit/actions.py`) already contain live, failing Sprint 2 WIP edits.
- Updated `memory.md`.

**Files Changed**
- `memory.md`
  - Added the `2026-12-09 22:58` interaction entry.

**Verification**
- Frontend: `pnpm lint`, `pnpm typecheck`, `pnpm test` (`65 passed`) — passed.
- Backend: `ruff format --check .` failed (`3 files would be reformatted`), `mypy .` reported errors in `apps/tenant/outlets/services.py`; remaining backend checks cancelled once Sprint 2 WIP failure was confirmed.

**Response**
- Reported that Sprint 1 commit/push was stopped safely because active Sprint 2 WIP (`restaurant`, `menu`, `outlets` migration `0002`) is currently mixed into `base.py`/`outlets/`/`audit/` and failing `ruff format` + `mypy`, and asked how the user wants to proceed once Sprint 2 WIP is finished/stabilized.

**Git**
- Branch: main
- Commit: 8a01d56404d798e8773e5cf7282d8a599e2b60e6 (`docs: update project memory with Sprint 2 WIP commit block`)
- Push: successful (`main -> main` on `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`)
- Status: `memory.md` committed/pushed; `memory.md` updated locally with final commit metadata; Sprint 0 follow-up + Sprint 1 + Sprint 2 WIP remain uncommitted.

**Notes**
- Wait for the concurrent Sprint 2 work to finish and pass all backend/frontend CI checks before committing, or stash/revert Sprint 2 WIP cleanly first if Sprint 1 must be committed separately.

### 2026-12-09 23:05

**User Request**
> Explain Sprint 2 (`sprint 2 samj jayo meko`).

**Exploration**
- Read `Restaurant_OS_Phase1_Core_POS_Build_Plan.md` lines `379`–`470` (`## 7. Module: Restaurant setup` and `## 8. Module: Menu`) and `978`–`1001` (`## 16. Default settings`), alongside Sprint 2 tasks `2.1`–`2.8` (`207`–`220`).
- Cross-referenced `SPRINT_1.md` §9 and `ADR 0007` for items deferred into Sprint 2 (staff screen, `RestaurantProfile` branding, SeaweedFS bucket setup).

**Work Done**
- Prepared a comprehensive Hinglish breakdown of Sprint 2: tasks `2.1`–`2.8`, Restaurant Setup models & GST/invoice rules (`S1`–`S10`), Menu pricing/86/CSV rules (`M1`–`M13`), default outlet settings, frontend screens, and the Sprint 2 gate.
- Updated `memory.md`.

**Files Changed**
- `memory.md`
  - Added the `2026-12-09 23:05` interaction entry.

**Verification**
- Read-only documentation walkthrough from `Restaurant_OS_Phase1_Core_POS_Build_Plan.md`; no code modified or tests run.

**Response**
- Explained Sprint 2's full scope, data models, business rules, edge cases, UI screens, and gate criteria in Hinglish.

**Git**
- Branch: main
- Commit: e3f3d86718ac50628776b049b4c7b0ca2b4d5f88 (`docs: update project memory after Sprint 2 explanation`)
- Push: successful (`main -> main` on `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`)
- Status: `memory.md` committed/pushed; `memory.md` updated locally with final commit metadata; Sprint 0 follow-up + Sprint 1 + Sprint 2 WIP remain uncommitted.

**Notes**
- Uncommitted Sprint 0 follow-up + Sprint 1 + Sprint 2 WIP remain intentionally unstaged.

### 2026-12-09 23:09

**User Request**
> Explain how a platform owner creates/onboards a new restaurant (`muje ye batao ki agar me website owener hu or koi resturant ko dena hai muje mera palform to uska resturenat kese create karu ga ??`).

**Exploration**
- Read `apps/backend/apps/shared/tenancy/urls.py`, `apps/backend/apps/shared/tenancy/views.py`, `apps/backend/apps/shared/tenancy/management/commands/provision_tenant.py`, and `apps/backend/config/urls_public.py`.
- Confirmed that Superadmin UI is still `LATER` (build plan §1.4), while both `manage.py provision_tenant` and the `admin.<BASE_DOMAIN>` Superadmin API (`/api/v1/superadmin/tenants/`, `retry`, `suspend`, `activate`) are implemented.

**Work Done**
- Documented the exact CLI and Superadmin API onboarding steps for a platform owner, including background provisioning steps (`SCHEMA`, `SEED`, `OWNER`, `ACTIVATE`), owner password-set email flow, and lifecycle controls.
- Updated `memory.md`.

**Files Changed**
- `memory.md`
  - Added the `2026-12-09 23:09` interaction entry.

**Verification**
- Read tenancy views, URLs, public URLs, and `provision_tenant` command directly; no code modified or tests run.

**Response**
- Explained both available ways for the platform owner to create a restaurant (`provision_tenant` CLI and `admin.localhost` Superadmin API) and what happens automatically for the restaurant owner.

**Git**
- Branch: main
- Commit: 5c7fa3d9fd689d75ad16e0155b1bb8393f20405e (`docs: update project memory after tenant onboarding Q&A`)
- Push: successful (`main -> main` on `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`)
- Status: `memory.md` committed/pushed; `memory.md` updated locally with final commit metadata; Sprint 0 follow-up + Sprint 1 + Sprint 2 WIP remain uncommitted.

**Notes**
- Uncommitted Sprint 0 follow-up + Sprint 1 + Sprint 2 WIP remain intentionally unstaged.

### 2026-12-09 23:39 (Sprint 2)

**User Request**
> Start Sprint 2 (`start sprint 2`), documented so anyone reading can understand it, as in Sprint 1.

**Work Done**
- Built build plan Sprint 2 tasks 2.1–2.8, with the plan's defaults: the 9 PRD demo items, placeholder legal details that block go-live, and tax templates labelled "verify with your accountant".
- New apps:
  - `apps/tenant/restaurant/`: profile, tax configuration, categories and rates, invoice series, outlet settings, go-live checklist, `seed_desi_rasoi`.
  - `apps/tenant/menu/`: categories, items, variants, modifiers, `OutletMenuItem` (86, price override, station), cached POS menu with ETag, CSV import.
- `apps/tenant/outlets/` gained areas, tables, kitchen stations and a guard registry.
- New `common/` helpers: `versioning`, `changes`, `india`, `business_date`, `numbering`.
- Frontend:
  - Settings screens: go-live, profile, outlets, floor, tax, invoices.
  - Menu screens: items, availability, categories, modifiers, import.
  - `lib/data/` hooks; new UI pieces; the nav entries enabled.
- Found and fixed while documenting: clearing outlet price overrides when variants were added wrote no audit event (now `menu.price_changed`); the go-live "Fix" link for PINs pointed nowhere (removed); a missing branding test (added).
- Found and recorded, not changed: the PRD invoice-number format exceeds GST's 16-character limit (ADR 0012, open decision).
- CI seeds Desi Rasoi twice; `scripts/smoke.sh` has 3 new checks.

**Files Changed**
- Backend:
  - `apps/tenant/{restaurant,menu}/**` (new);
  - `apps/tenant/outlets/**`;
  - `common/{versioning,changes,india,business_date,numbering,validation}.py`;
  - audit actions; settings and URLs; tenant context branding;
  - tests: `test_restaurant_setup.py`, `test_menu.py`, `test_setup_rules.py`, `test_role_matrix.py`, `conftest.py`;
  - `openapi.yaml`.
- Frontend:
  - `app/(tenant)/{settings,menu}/**`;
  - `components/{settings,menu,ui}/**`;
  - `lib/{data,settings,menu}/**`, `lib/india.ts`, `lib/nav.ts`, `lib/api/{client.ts,schema.d.ts}`;
  - 4 new test files.
- Docs:
  - `docs/sprints/SPRINT_2.md`;
  - `docs/ADR/0011`–`0013`;
  - `docs/BUILD_STATUS.md`, `ARCHITECTURE.md`, `API_CONTRACT.md`, `DEVELOPMENT.md`, `AUTH_AND_PERMISSIONS.md`, `docs/README.md`, root `README.md`.
- Infra: `.github/workflows/ci.yml`, `scripts/smoke.sh`.

**Verification**
- Backend: ruff, ruff format and mypy are clean (125 files). Django check and `makemigrations --check` are clean. `openapi.yaml` is unchanged (66 operations). pytest: 676 passed, 94% coverage.
- Frontend: lint, typecheck and `gen:api` are clean; 77 tests pass; `pnpm build` prerenders all 18 routes as static. The rebuilt container serves every new page (200).
- Live stack: the seed is re-runnable and all 13 smoke checks pass. A price edit is audited with before/after; a stale save got 409. The demo price was restored afterwards.

**Git**
- Not committed (the user has not asked). Sprints 1 and 2 remain uncommitted in the working tree.

### 2026-12-09 23:41

**User Request**
> Provide owner login credentials for `http://desirasoi.localhost/login` (`http://desirasoi.localhost/login owener ke id password denz`).

**Exploration**
- Read updated `memory.md` (`Current State` lines 52–54 and `2026-12-09 23:39` Sprint 2 completion entry).
- Confirmed `desirasoi` owner account remains `owner@desirasoi.test` with documented dev password `dev-owner-pass-123`.

**Work Done**
- Provided the `desirasoi` owner login URL, email, and documented dev password.
- Updated `memory.md`.

**Files Changed**
- `memory.md`
  - Added the `2026-12-09 23:41` interaction entry.

**Verification**
- Checked `memory.md` (`Current State`); no code modified or tests run.

**Response**
- Gave `owner@desirasoi.test` / `dev-owner-pass-123` for `http://desirasoi.localhost/login` (plus a quick note that Settings and Menu screens from Sprint 2 are now also live).

**Git**
- Branch: main
- Commit: 40c25a2e6f47cf42893588b12758268c4ce76450 (`docs: update project memory after Desi Rasoi owner credentials lookup`)
- Push: successful (`main -> main` on `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`)
- Status: `memory.md` committed/pushed; `memory.md` updated locally with final commit metadata; Sprint 1 and Sprint 2 changes remain uncommitted.

**Notes**
- Dev-only test credentials; Sprint 1 and Sprint 2 changes remain uncommitted in the working tree.

### 2026-12-09 23:47

**User Request**
> Diagnose and fix why after logging out, `/login` requires a hard refresh before the Sign in button becomes active (`logout ke bad login me refresh karna pad raha hai kyu fix karo use bina refresh ke sigin in button active nhi hora hai`).

**Exploration**
- Inspected `apps/frontend/components/auth/LoginForm.tsx`, `SessionProvider.tsx`, `UserMenu.tsx`, `Button.tsx`, `next.config.ts`, backend logs (`login` 200 -> `logout` 204 -> `tenant/context` 200), and bundled Next.js 16 docs (`cacheComponents.md`, `preserving-ui-state.md`).
- Root cause: `next.config.ts` enables `cacheComponents: true`, so Next.js 16 hides visited routes inside React `<Activity>` instead of unmounting them on `router.replace()`. `LoginForm.onSubmit` only cleared `busy` in `catch` (never on success/hide), so returning to `/login` after logout restored `LoginForm` with `busy === true`, keeping `<Button busy={busy}>` disabled until a full page refresh.
- Found the same `<Activity>` hazard in `SessionProvider` (stale `state = "ready"` / `leaving.current = true` across logout/401 -> re-login) and `UserMenu` (`open` staying `true` after clicking Log out).

**Work Done**
- `apps/frontend/components/auth/LoginForm.tsx`: added empty-deps `useLayoutEffect` cleanup (`setBusy(false)`, `setPassword("")`, `setError(null)`), cleared password on success, and moved `setBusy(false)` into `finally`.
- `apps/frontend/components/session/SessionProvider.tsx`: added empty-deps `useLayoutEffect` cleanup to reset `leaving.current = false` and `state` to `"loading"` when hidden by `<Activity>`, plus resetting `state` in `logout` before `router.replace("/login")`.
- `apps/frontend/components/layout/UserMenu.tsx`: added `useLayoutEffect` cleanup to close the dropdown on hide and closed it on Log out click.
- Added React `<Activity mode="visible" -> "hidden" -> "visible">` regression tests in `LoginForm.test.tsx` and `SessionProvider.test.tsx`.

**Files Changed**
- `apps/frontend/components/auth/LoginForm.tsx`
- `apps/frontend/components/auth/LoginForm.test.tsx`
- `apps/frontend/components/session/SessionProvider.tsx`
- `apps/frontend/components/session/SessionProvider.test.tsx`
- `apps/frontend/components/layout/UserMenu.tsx`
- `memory.md`

**Verification**
- Frontend native checks (`apps/frontend`): `pnpm lint` passed (`0` warnings), `pnpm typecheck` passed (`next typegen && tsc --noEmit`), `pnpm test` passed (`13` test files, `79` tests passed), `pnpm build` passed (`next build`, 18 static routes).
- Docker container rebuild (`docker compose up -d --build --wait frontend` and `docker compose build frontend`) failed because Docker Desktop Linux engine (`pipe/dockerDesktopLinuxEngine`) returned `500 Internal Server Error`; container still needs rebuild once Docker Desktop is restarted.

**Response**
- Explained the Next.js 16 `cacheComponents` + React `<Activity>` root cause, listed the fixes and passing frontend checks/build, and flagged that Docker Desktop returned 500 so the `frontend` container must be rebuilt after restarting Docker Desktop.

**Git**
- Branch: main
- Commit: 2896926396bb59b811b774ef55603e90ad17f34e (`docs: update project memory after Activity logout/login fix`)
- Push: successful (`main -> main` on `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`)
- Status: `memory.md` committed/pushed; `memory.md` updated locally with final commit metadata; frontend fix + Sprint 1/2 changes remain uncommitted.

**Notes**
- Rebuild the `frontend` container once Docker Desktop is back up (`docker compose up -d --build --wait frontend`) so the live browser serves the updated build.

### 2026-12-10 00:47

**User Request**
> Stop and restart all Docker services, and optimize Docker memory usage (`ye kam karo docker ki services band ke ke fir se start karo sari or ye eti memory ko lera hai toda optimise karo yaar`).

**Exploration**
- Inspected `docker-compose.yml`, `apps/backend/Dockerfile`, `docker stats --no-stream`, and checked `%USERPROFILE%\.wslconfig` (not present, allowing WSL2/Docker Desktop VM up to `7.457 GiB`).
- Measured baseline container memory: `worker` `166.7 MiB` (`--concurrency=2`), `db` `42.76 MiB`, `beat` `91.7 MiB`, `storage` `140.7 MiB`, `frontend` `42.69 MiB`, `proxy` `11.03 MiB`, `redis` `10.3 MiB`, `mailpit` `7.035 MiB`, `backend` `237.4 MiB`.
- Observed active concurrent Sprint 3 WIP in `apps/frontend/lib/orders/` (`api.ts` failing `next build` TypeScript check because `schema.d.ts` has not been regenerated yet) and `mypy .` running inside `backend-1`.

**Work Done**
- Optimized `docker-compose.yml`:
  - `backend`: `--workers 1 --reload`, `mem_limit: 768m` (keeps headroom for in-container `pytest`/`mypy`).
  - `worker`: `--concurrency=1 --without-mingle --without-gossip`, `mem_limit: 384m` (`166.7 MiB` -> `99.2 MiB`).
  - `db`: `postgres -c shared_buffers=64MB -c work_mem=4MB -c max_connections=50`, `mem_limit: 256m` (`42.76 MiB` -> `21.64 MiB`).
  - `beat`: `mem_limit: 192m`; `frontend` & `storage`: `mem_limit: 256m`; `proxy`, `redis`, `mailpit`: `mem_limit: 64m`.
- Stopped all services (`docker compose down`, volumes preserved) and restarted the full stack (`docker compose up -d --wait`).

**Files Changed**
- `docker-compose.yml`
  - Added single-worker dev settings for `backend`/`worker`, Postgres memory flags, and `mem_limit` caps across all 9 services.
- `memory.md`
  - Added the `2026-12-10 00:47` interaction entry.

**Verification**
- `docker compose ps -a`: all 9 services healthy, `migrate` exited `0`.
- `curl.exe http://localhost/api/v1/health/ready`: `200 {"status": "ok", "checks": {"database": "ok", "redis": "ok"}}`.
- `docker stats --no-stream` after restart: `worker` `99.2 MiB`, `db` `21.64 MiB`, `beat` `82.22 MiB`, `frontend` `39.03 MiB`, `redis` `6.75 MiB`, `proxy` `10.54 MiB`, `mailpit` `6.79 MiB`, `storage` `147 MiB` (`backend` `356.8 MiB` temporarily due to concurrent `mypy .` running inside it).
- `docker compose build` rebuilt `backend:dev`, while `frontend:dev` build failed on concurrent Sprint 3 WIP (`lib/orders/api.ts` missing `Order` types in `schema.d.ts`), so `frontend` started with existing image `59b0be14d341`.

**Response**
- Confirmed all Docker services were stopped and restarted healthy, showed the before/after container memory reductions, explained that WSL2 (`vmmemWSL` without `.wslconfig`) causes the multi-GB Windows RAM usage (`7.457 GiB` limit), and provided an optional `%USERPROFILE%\.wslconfig` snippet.

**Git**
- Branch: main
- Commit: pending
- Push: pending
- Status: committing and pushing `memory.md` only (preserving uncommitted Sprint 1/2/3 WIP and `docker-compose.yml`)

**Notes**
- Once Sprint 3 updates `openapi.yaml` and `schema.d.ts`, run `docker compose up -d --build --wait frontend` so the container picks up both Sprint 3 and the `<Activity>` login/logout fix.
