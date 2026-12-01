# MaanCamera Production Operations Runbook

## 1. Reverse Proxy, Monitoring & Network Isolation
- Public ingress is terminated exclusively by Caddy (`infra/caddy/Caddyfile`) on ports `80`/`443`.
- Backend (`:8000`) and Frontend (`:3000`) use `expose:` on `maancamera_edge` with zero host port bindings and memory/CPU resource limits across all production services.
- Postgres, Valkey, SeaweedFS, Ollama, Prometheus, Loki, and Grafana operate exclusively inside `maancamera_internal` (`internal: true`).
- `/metrics` is blocked at the Caddy edge (`403 Forbidden`) and scraped internally by Prometheus, which evaluates `infra/monitoring/alerts.yml` (including P95 latency alert `MaanCameraHighP95Latency` over `maancamera_http_request_duration_seconds_bucket`).
- Enable the full FOSS observability stack (`prometheus`, `loki`, `grafana`) using:
  ```bash
  docker compose -f docker-compose.prod.yml --profile monitoring up -d
  ```
- Optional FOSS error reporting (`SENTRY_DSN` pointing to GlitchTip or self-hosted Sentry) can be set in production `.env`; unhandled `500` errors post asynchronous store envelopes from `app/main.py` without third-party proprietary SDK lock-in.

## 2. Database Backup & Verified Restore Drill
Use PostgreSQL 16 client tools matching the `pgvector/pgvector:pg16` database container so `pg_dump` / `pg_restore` major versions stay aligned.
- Production Compose includes an automated `db_backup` service running `infra/scripts/backup.sh` every 24 hours against `postgres` and writing `.dump` + `.sha256` artifacts into `postgres_prod_backups`.
- Before customer launch on a live VPS, configure offsite replication of `postgres_prod_backups` (or enable PostgreSQL `archive_mode=on` / PgBackRest continuous WAL archiving to off-host S3-compatible storage) and wire an external healthcheck monitor.
1. Manual compressed PostgreSQL dump + SHA-256 checksum:
   ```bash
   POSTGRES_USER=maancamera POSTGRES_DB=maancamera_db BACKUP_DIR=/var/backups/maancamera ./infra/scripts/backup.sh
   ```
2. Non-destructive restore drill against an ephemeral verification database:
   ```bash
   POSTGRES_USER=maancamera ./infra/scripts/restore_verify.sh /var/backups/maancamera/maancamera_maancamera_db_<timestamp>.dump
   ```

## 3. Scheduled Tasks & Payment Reconciliation
- `celery_beat` in `docker-compose.prod.yml` runs two recurring Celery Beat jobs:
  - `reconcile-stale-payments-15m` (`tasks.reconcile_stale_payments`): checks Razorpay `GET /v1/orders/{id}/payments` for stale `pending` orders (`> 15 min`).
  - `expire-stale-quotations-hourly` (`tasks.expire_stale_quotations`): transitions past-due `sent` quotations to `expired`.
- Platform admins can also trigger immediate payment reconciliation via `POST /api/v1/payments/admin/reconcile` or **Admin Dashboard -> Run Razorpay Reconciliation**.

## 4. CI/CD Image Build & Safe Rollback Procedure
- `.github/workflows/ci.yml` builds production `backend` and `frontend` containers (`docker-build-and-publish`), runs a nightly backup drill (`schedule`), and supports gated GHCR push + SSH deployment (`vars.ENABLE_GHCR_PUBLISH == 'true'`, `vars.DEPLOY_ENABLED == 'true'`) followed by a live `/ready` health check.
- Production images must keep `NEXT_PUBLIC_ENABLE_MOCK_PAYMENTS=false`.
1. Take a pre-deploy snapshot with `infra/scripts/backup.sh`.
2. Re-tag/roll back backend and frontend images to the previous verified digest and run `docker compose -f docker-compose.prod.yml up -d --no-deps backend frontend`.
3. Only execute `alembic downgrade -1` if schema rollback is explicitly verified non-destructive for live transactions; otherwise restore from the pre-deploy `.dump` archive.
