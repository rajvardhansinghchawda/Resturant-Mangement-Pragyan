# ADR 0007: SeaweedFS instead of MinIO for local object storage

- Status: Accepted
- Date: 2026-12-08
- Build plan: Sprint 0.2 · PRD §6.1, §21.2 ("S3-compatible … e.g. MinIO locally")

## Context

MinIO stopped publishing community images in 2025: `minio/minio` on Docker Hub and `quay.io/minio/minio` no longer resolve (checked 2026-12-08). The app only needs a private, S3-compatible bucket in development. Production uses a managed S3-compatible service.

## Decision

Use **SeaweedFS 4.56** (`chrislusf/seaweedfs`, Apache-2.0) as the `storage` service in `docker-compose.yml`, with its S3 gateway on port 8333 (internal network only). Credentials come from `S3_ACCESS_KEY` / `S3_SECRET_KEY` in `.env`; the container writes its `s3.json` identity file from them at start-up. Anonymous requests are refused (verified: `403 AccessDenied`).

Application code talks plain S3 through `S3_ENDPOINT_URL`, so the storage service can be swapped (RustFS, Garage, AWS S3, Cloudflare R2) without code changes.

## Consequences

- The bucket isn't created yet; Sprint 2 (menu images) adds django-storages/boto3 and an idempotent "ensure bucket" step.
- Data lives in the `storage_data` volume.
