# MaanCamera Production Readiness & Verification Status

**Last Updated:** December 2026  
**Governance Mandate:** 100% Free & Open-Source Software (FOSS) Foundation — zero proprietary SaaS lock-in.

---

## 1. Completed Engineering Hardening

### Backend API, Async Workers & Security
- **Prometheus Histograms & Metrics**: `/metrics` (`app/main.py`) exposes Prometheus `maancamera_http_requests_total` (route, method, status) and histogram buckets `maancamera_http_request_duration_seconds_bucket` (`0.05s` to `5.0s` + `+Inf`), gated from external public access at Caddy (`infra/caddy/Caddyfile`).
- **FOSS Error Reporting Hook**: Optional `SENTRY_DSN` in `app/core/config.py` dispatches async HTTP store envelopes from `unhandled_exception_handler` via `httpx` (compatible with self-hosted GlitchTip / Sentry) with zero proprietary SDK lock-in.
- **Celery Beat Scheduling**: `app/workers/celery_app.py` defines `reconcile-stale-payments-15m` (`tasks.reconcile_stale_payments`) and `expire-stale-quotations-hourly` (`tasks.expire_stale_quotations`), scheduled by `celery_beat` in `docker-compose.prod.yml`.
- **Search Keyword & Availability Exclusion**: `/api/v1/search/professionals` supports free-text `q` filtering (`display_name`, `headline`, `biography`, published `Project.title`/`style`) and `shoot_date` exclusion of professionals holding `confirmed` or `in_progress` bookings on the requested date.
- **Payment Webhook Resilience & Test Coverage**: Webhook ingestion reads body `event` types with SHA-256 payload-hash idempotency fallback when gateway event-ID headers are absent, plus strict `ENVIRONMENT=production` guards disabling dev mock capture (`403`) and rejecting `http://testserver` origins.
- **PostgreSQL RLS & Multi-Transaction Safety**: `tests/test_rls_postgres.py` validates SQLAlchemy `after_begin` RLS GUC re-injection across commits (`app.current_user_id`, `app.current_user_role`), and CI enforces zero skipped tests against real PostgreSQL 16 + pgvector + Valkey (`uv run pytest -rs && uv run pytest -q tests/test_rls_postgres.py`).

### Frontend Type Safety, Auth Guardrails & Accessibility
- **Zero-`any` TypeScript API Client**: `frontend/lib/api.ts` and `frontend/lib/api.generated.ts` define strict interfaces backed by `api/openapi.yaml` (`72` exported FastAPI paths), eliminating explicit `any` annotations across application components and pages.
- **Next.js Edge Middleware Auth Gate**: `frontend/middleware.ts` enforces `mc_session` presence across `/customer/*`, `/professional/*`, `/admin/*`, and `/settings/*`, with `prefetch={false}` on protected links and explicit navigation cleanup across login, registration, and sign-out.
- **Mock UI Production Exclusion**: The developer mock payment capture action (`Complete Dev Mock Payment`) renders only when `NEXT_PUBLIC_ENABLE_MOCK_PAYMENTS === "true"`, hardcoded `false` in `docker-compose.prod.yml` and clean production builds.
- **WCAG 2 AA Contrast & Playwright Coverage**: UI palette buttons and muted text satisfy WCAG AA (`>= 4.5:1`), backed by `@axe-core/playwright` scanning (`/`, `/search`, `/login`, `/compare`, `/professionals/aura-weddings`) alongside full customer/pro/admin E2E journeys (`frontend/e2e/`).

### Production Compose, Observability & CI/CD
- **Observability Profile**: `docker-compose.prod.yml` (`--profile monitoring`) runs Prometheus (`infra/monitoring/prometheus.yml` + P95 latency alert `MaanCameraHighP95Latency` in `alerts.yml`), Grafana Loki (`infra/monitoring/loki-config.yml`), and Grafana (`infra/monitoring/grafana-datasources.yml`), with CPU/memory resource limits on every container.
- **Automated Backups & Restore Drills**: `db_backup` runs `infra/scripts/backup.sh` daily into `postgres_prod_backups`, paired with `infra/scripts/restore_verify.sh` and CI `prod-ops-and-backup-check` (including scheduled cron runs).
- **Container Builds & Gated Deployments**: `.github/workflows/ci.yml` executes container image builds (`docker-build-and-publish`), gated GHCR image publishing (`vars.ENABLE_GHCR_PUBLISH`), and gated SSH deployment + `/ready` smoke checks (`vars.DEPLOY_ENABLED`).

---

## 2. Pre-Cutover Operational Prerequisites (Target Production Host)

Before opening live customer traffic and real-money settlement in a production VPS/cloud environment, operators must complete the following environment-specific steps (documented in `OPERATIONS_RUNBOOK.md`):
1. Provision DNS, TLS domain (`APP_DOMAIN`), and runtime `.env` secrets (`SECRET_KEY`, `CSRF_SECRET`, `APP_DB_PASSWORD`, `PAYMENT_PROVIDER=razorpay`, live `RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET` / `RAZORPAY_WEBHOOK_SECRET`, and `NEXT_PUBLIC_ENABLE_MOCK_PAYMENTS=false`).
2. Configure external offsite replication of `postgres_prod_backups` (or PgBackRest / `archive_mode=on` WAL shipping to off-host S3 storage) and set up external alerting endpoints (`Grafana` contact points + optional `SENTRY_DSN` GlitchTip DSN).
3. Enable `ENABLE_GHCR_PUBLISH=true` / `DEPLOY_ENABLED=true` GitHub Actions repository variables and secrets if automated SSH CD is used.
