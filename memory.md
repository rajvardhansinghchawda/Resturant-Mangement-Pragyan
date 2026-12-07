# Project Memory

## Project Overview

Restaurant OS (`restaurant-saas`) is a multi-tenant restaurant management SaaS covering POS billing, kitchen order tickets (KOT), recipe-based inventory, and reporting. Each restaurant is isolated as a tenant with its own PostgreSQL schema accessed via its own subdomain.

## Current Architecture

- **Backend**: Django 5.2 LTS + Django REST Framework + `django-tenants`, Celery (worker + beat), PostgreSQL 18, Redis 8, SeaweedFS (S3-compatible dev object storage), Mailpit (dev email capture).
- **Frontend**: Next.js 16 (App Router, strict TypeScript, Tailwind CSS 4), Vitest, `openapi-typescript` generated API types (`apps/frontend/lib/api/schema.d.ts`).
- **Reverse Proxy & Infra**: Caddy (`infra/proxy/Caddyfile`), Docker Compose (`docker-compose.yml`), GitHub Actions CI (`.github/workflows/ci.yml`).
- **Docs & Planning**: Architecture Decision Records in `docs/ADR/` (`0001`–`0007`), build/test tracking in `docs/BUILD_STATUS.md`, plus product/planning docs (`Competitor Analysis — Restaurant OS.md`, `PRD — Multi-Tenant Restaurant Management SaaS (1).md`, `Restaurant_OS_Phase1_Core_POS_Build_Plan.md`).

## Important Decisions

- Business logic belongs in `services.py` inside `transaction.atomic()`, reads in `selectors.py`, keeping views thin.
- Monetary values use `Decimal` on the backend and integer paise (`BigInt`) on the frontend (serialized as strings over the API).
- Uniform error payload shape (`common/errors.py`) and paginated list endpoints.
- Tenant resolution strictly from hostname; cross-tenant IDs return 404.
- Detailed ADRs are maintained in `docs/ADR/0001` through `0007`.

## Current State

- Sprint 0 (Foundation) is marked complete locally in `docs/BUILD_STATUS.md`.
- Repository inside `restaurant-saas/` is initialized and pushed to GitHub remote `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git` on branch `main` (initial commit `935ee72`).
- Local Docker Compose stack (`restaurant-os`) is running with healthy `frontend` (Next.js 16.5.1), `proxy` (Caddy on port 80), `backend`, `db`, `redis`, `storage`, `worker`, `beat`, and `mailpit`; working tree also contains uncommitted local Sprint 1 backend changes.

## Known Issues

- GitHub Actions CI workflow (`.github/workflows/ci.yml`) has not yet been run on GitHub prior to this initial push.
- On the local Windows development machine, a Windows Application Control policy blocks native Python extension DLLs and Next.js's SWC binary, so backend commands and `next build`/`next dev` run inside Docker (noted in `docs/BUILD_STATUS.md`).
- Sprint 1+ features (tenant provisioning, tenant-bound sessions, auth/roles, POS/KOT modules) are not yet implemented.

## Pending Work

- Verify GitHub Actions CI execution after the initial push to `main`.
- Implement Sprint 1: tenancy provisioning, auth and roles, tenant-bound sessions, permission classes, audit events, and frontend login/navigation.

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
