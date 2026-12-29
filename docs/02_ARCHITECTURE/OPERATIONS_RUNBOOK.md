# MaanCamera Production Operations Runbook

## 1. Reverse Proxy, Monitoring & Network Isolation
- Public ingress is terminated exclusively by Caddy (`infra/caddy/Caddyfile`) on ports `80`/`443` with upstream dial/read/write request timeouts (`5s`/`30s`/`30s`).
- Backend (`:8000`) and Frontend (`:3000`) use `expose:` on `maancamera_edge` with zero host port bindings and memory/CPU resource limits across all production services. Postgres runs with `max_connections=200` and Alembic migration `20261229_0007` sets `statement_timeout=10s`, `idle_in_transaction_session_timeout=15s`, and `lock_timeout=5s` on `maancamera_app` (keeping owner migrations/backups exempt).
- Postgres, Valkey, SeaweedFS, Ollama, Prometheus, Alertmanager, Promtail, Loki, Grafana, and exporters operate exclusively inside `maancamera_internal` (`internal: true`).
- `/metrics` is blocked at the Caddy edge (`403 Forbidden`) and scraped internally by Prometheus across multiprocess workers (`PROMETHEUS_MULTIPROC_DIR`), alongside `postgres_exporter`, `valkey_exporter`, and `celery_exporter`, evaluating `infra/monitoring/alerts.yml`. `infra/scripts/alertmanager-start.sh` fails closed unless at least one built-in receiver (`ALERT_SLACK_WEBHOOK_URL` via Slack, `ALERT_EMAIL_TO` + `SMTP_HOST` via Email, or a non-loopback `ALERT_WEBHOOK_URL`) is configured. Promtail (`infra/monitoring/promtail.yml`) ships container logs directly to Loki.
- Enable the full FOSS observability stack (`prometheus`, `alertmanager`, `loki`, `promtail`, `grafana`, exporters) using:
  ```bash
  docker compose -f docker-compose.prod.yml --profile monitoring up -d
  ```
- Optional FOSS error reporting (`SENTRY_DSN` pointing to GlitchTip or self-hosted Sentry) initializes official `sentry-sdk` in `app/core/observability.py` with `data_collection` off (`user_info`, `cookies`, `http_headers`, `http_bodies`, `stack_frame_variables`) and `scrub_sentry_event` PII masking.

## 2. Database Backup, WAL Archiving & Verified Restore Drill
Use PostgreSQL 16 client tools matching the `pgvector/pgvector:pg16` database container so `pg_dump` / `pg_restore` major versions stay aligned.
- Production Compose configures PostgreSQL `wal_level=replica` and `archive_mode=on` archiving WAL segments into `postgres_prod_wal`, runs daily `pg_dump` (`db_backup` -> `postgres_prod_backups`), and runs `offsite_backup` (`infra/scripts/offsite_backup.py`) in `ENVIRONMENT=production` (failing closed if `S3_BACKUP_BUCKET` or `BACKUP_ENCRYPTION_KEY` is unset) to **encrypt client-side with AES-256-GCM-AAD (`BACKUP_ENCRYPTION_KEY`)** and upload `.enc` dumps, `.sha256` manifests, WAL archives, and SeaweedFS media buckets (`mc-public-portfolios`, `mc-private-originals`) to off-host S3-compatible storage (`S3_BACKUP_BUCKET`).
  - Decrypt an offsite object prior to restore verification: `BACKUP_ENCRYPTION_KEY=<key> python infra/scripts/offsite_backup.py decrypt <file.dump.enc> <file.dump> <s3_object_key>`.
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
- `.github/workflows/ci.yml` builds commit-tagged `backend` and `frontend` containers (`docker-build-and-publish`), runs a nightly backup drill (`schedule`), and supports gated GHCR push + SSH deployment via `infra/scripts/deploy_with_rollback.sh` (`vars.ENABLE_GHCR_PUBLISH == 'true'`, `vars.DEPLOY_ENABLED == 'true'`).
- Production deploys use immutable `IMAGE_TAG=<git_sha>` tags and automatically roll back to the previous recorded `IMAGE_TAG` (`.maancamera_active_image_tag`) if database migration, service startup, or the `/ready` health gate fails.
- Production images must keep `NEXT_PUBLIC_ENABLE_MOCK_PAYMENTS=false`.
1. Take a pre-deploy snapshot with `infra/scripts/backup.sh` (`deploy_with_rollback.sh` runs it automatically unless `RUN_PRE_BACKUP=false`).
2. Manual rollback if needed: `IMAGE_TAG=<prev_sha> docker compose -f docker-compose.prod.yml up -d --no-deps backend celery_worker celery_beat offsite_backup frontend caddy`.
3. Only execute `alembic downgrade -1` if schema rollback is explicitly verified non-destructive for live transactions; otherwise restore from the pre-deploy `.dump` archive.
