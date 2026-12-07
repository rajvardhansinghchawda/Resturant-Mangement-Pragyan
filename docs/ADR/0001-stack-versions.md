# ADR 0001: Stack versions and tooling

- Status: Accepted
- Date: 2026-12-08
- Build plan: Sprint 0.8 · PRD §6.1 ("pin the latest mutually compatible stable releases … record them in an ADR")

## Context

The PRD fixes the stack (Django + DRF + django-tenants, PostgreSQL, Redis, Celery, Next.js App Router, Tailwind, Docker Compose) but not the versions. Versions were checked against PyPI, npm and Docker Hub on 2026-12-08.

## Decision

| Layer | Version | Why this one |
| --- | --- | --- |
| Python | 3.13 (image `python:3.13.18-slim-trixie`) | Highest version django-tenants 4.1.3 declares support for |
| Django | **5.2.20 (LTS)** | Supported by every package below. Django 6.1 is newer, but drf-spectacular 0.30.0 doesn't declare support for it yet, and Django 6.0's security support ends about April 2027. 5.2 LTS has security fixes until April 2028 |
| djangorestframework | 3.18.3 | Latest |
| django-tenants | 4.1.3 | Latest; supports Django 5.2–6.1 |
| drf-spectacular | 0.30.0 | Latest; supports up to Django 6.0 |
| django-filter | 26.2 | Latest |
| psycopg | 3.3.9 (binary) | Latest psycopg 3 |
| redis (py) | 8.2.0 | Latest. Django's built-in `RedisCache` is used, so django-redis isn't needed |
| Celery | 5.7.0 | Latest |
| gunicorn / whitenoise | 27.0.1 / 6.12.0 | Latest |
| PostgreSQL | 18.7 (alpine) | Current major |
| Redis | 8.6.9 (alpine) | Current stable |
| Caddy | 2.11.9 (alpine) | Reverse proxy; passes the original Host through by default |
| Node.js | 24 LTS in Docker/CI | Current LTS. Node 25+ no longer ships corepack, which the image uses for pnpm |
| Next.js | 16.5.1 | Latest. Cache Components and Partial Prefetching are on (the `create-next-app` default) |
| React | 19.3.1 | Bundled with Next 16.5 |
| TypeScript | 5.9.3 | Picked by `create-next-app`. TS 7 exists but Next's type tooling targets 5.x |
| Tailwind CSS | 4.3.3 | Picked by `create-next-app` (Turbopack CSS loader) |
| Vitest / Testing Library | 5.1.2 / 16.3.3 | Latest |
| openapi-typescript | 7.13.0 | Latest |

**Package managers.** Backend: **uv** with `pyproject.toml` + `uv.lock` (fully locked, including hashes). This replaces the PRD's `requirements/{base,dev,prod}.txt`: the dependency groups do the same job with one lock file. Frontend: **pnpm** (lockfile committed).

## Consequences

- Upgrading to Django 6.x is its own task. Do it once drf-spectacular declares support, and before 5.2 LTS ends (April 2028).
- Pins are exact (`==`). Dependabot/Renovate can be added later to propose bumps.
- MinIO no longer publishes images; local object storage uses SeaweedFS (ADR 0007).
