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
- Repository inside `restaurant-saas/` is being initialized/connected to GitHub remote `https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git` on branch `main`.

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
- Prepared initial commit and remote configuration for `origin` (`https://github.com/rajvardhansinghchawda/Resturant-Mangement-Pragyan.git`) on branch `main`.

**Files Changed**
- `memory.md`
  - Created project memory file documenting architecture, current state, and this repository initialization/push task.

**Verification**
- Verified `git add --dry-run .` excludes `.env` and `node_modules/`.
- Git commit and push verification pending execution.

**Response**
- Pending commit and push completion.

**Git**
- Branch: main
- Commit: pending
- Push: pending
- Status: pending

**Notes**
- Note that the parent directory `d:\firebox\Resturant System Pragyan` also had an empty `.git` directory with no commits; per user instruction, all git initialization, remote setup, commit, and push were performed inside `d:\firebox\Resturant System Pragyan\restaurant-saas`.
