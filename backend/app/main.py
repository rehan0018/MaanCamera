"""MaanCamera Modular Monolith FastAPI Application Entrypoint."""

import contextlib
import logging
import time
import traceback
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from urllib.parse import urlparse

import httpx
from fastapi import FastAPI, Request, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.exceptions import AppException
from app.core.rate_limit import limiter
from app.core.responses import error_response
from app.core.security import PiiScrubbingFilter, mask_pii_text, verify_csrf_token
from app.modules.admin.router import router as admin_router
from app.modules.ai.router import router as ai_router
from app.modules.bookings.router import router as bookings_router
from app.modules.enquiries.router import router as enquiries_router
from app.modules.identity.router import router as identity_router
from app.modules.payments.router import router as payments_router
from app.modules.portfolios.router import router as portfolios_router
from app.modules.professionals.router import router as professionals_router
from app.modules.quotations.router import router as quotations_router
from app.modules.reviews.router import router as reviews_router
from app.modules.search.router import router as search_router

logging.basicConfig(level=logging.INFO)
for _handler in logging.getLogger().handlers:
    _handler.addFilter(PiiScrubbingFilter())
logger = logging.getLogger("maancamera")
logger.addFilter(PiiScrubbingFilter())


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Initializing MaanCamera Application Services...")
    yield
    logger.info("Shutting down MaanCamera Application Services...")


_is_prod_like = settings.ENVIRONMENT in ("staging", "production")

app = FastAPI(
    title="MaanCamera API",
    description="India's AI-Powered Marketplace & Business SaaS for Photography & Videography Professionals",
    version="1.0.0",
    docs_url=None if _is_prod_like else "/docs",
    redoc_url=None if _is_prod_like else "/redoc",
    openapi_url=None if _is_prod_like else "/api/v1/openapi.json",
    lifespan=lifespan,
)

app.state.limiter = limiter


_LATENCY_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1.0, 1.5, 2.5, 5.0)
_requests_total: int = 0
_errors_5xx_total: int = 0
_duration_seconds_sum: float = 0.0
_duration_count: int = 0
_bucket_counts: dict[float, int] = {b: 0 for b in _LATENCY_BUCKETS}
_route_requests: defaultdict[tuple[str, str, str], int] = defaultdict(int)


def _prom_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "")


async def _report_error_to_sentry(request: Request, exc: Exception, req_id: str) -> None:
    """Send structured exception event to Sentry/GlitchTip store endpoint when SENTRY_DSN is set."""
    dsn = settings.SENTRY_DSN.strip()
    if not dsn:
        return
    with contextlib.suppress(Exception):
        parsed = urlparse(dsn)
        key = parsed.username
        project_id = parsed.path.strip("/").split("/")[-1]
        if not parsed.scheme or not parsed.hostname or not key or not project_id:
            return
        port_part = f":{parsed.port}" if parsed.port else ""
        base_path = "/".join(parsed.path.strip("/").split("/")[:-1])
        prefix = f"/{base_path}" if base_path else ""
        store_url = f"{parsed.scheme}://{parsed.hostname}{port_part}{prefix}/api/{project_id}/store/"
        payload = {
            "event_id": uuid.uuid4().hex,
            "timestamp": datetime.now(UTC).isoformat(),
            "platform": "python",
            "level": "error",
            "environment": settings.ENVIRONMENT,
            "transaction": f"{request.method} {request.url.path}",
            "tags": {"request_id": req_id},
            "exception": {
                "values": [
                    {
                        "type": type(exc).__name__,
                        "value": mask_pii_text(str(exc))[:500],
                    }
                ]
            },
            "extra": {"traceback_tail": mask_pii_text(traceback.format_exc()[-1500:])},
        }
        headers = {
            "X-Sentry-Auth": f"Sentry sentry_version=7, sentry_client=maancamera/1.0, sentry_key={key}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=2.0) as client:
            await client.post(store_url, json=payload, headers=headers)


def _normalize_origin(raw: str) -> str:
    parsed = urlparse(raw)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}".lower()
    return raw.rstrip("/").lower()


# ------------------------------------------------------------------------------
# 1. Request ID, Audit & CSRF Middleware
# ------------------------------------------------------------------------------
@app.middleware("http")
async def security_and_request_context_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    request.state.request_id = request_id
    start_time = time.perf_counter()

    # Enforce Origin + Double-Submit CSRF checks on state-changing HTTP requests
    if request.method in ("POST", "PATCH", "PUT", "DELETE"):
        webhook_prefix = f"{settings.API_V1_PREFIX}/payments/webhooks/"
        if not request.url.path.startswith(webhook_prefix):
            origin_candidates = [*settings.CORS_ORIGINS, settings.FRONTEND_URL, settings.BACKEND_URL]
            if settings.ENVIRONMENT == "test":
                origin_candidates.append("http://testserver")
            allowed_origins = {_normalize_origin(o) for o in origin_candidates}

            origin = request.headers.get("Origin")
            referer = request.headers.get("Referer")
            if origin:
                if _normalize_origin(origin) not in allowed_origins:
                    return error_response(
                        code="CSRF_ORIGIN_MISMATCH",
                        message="Cross-origin request rejected.",
                        status_code=status.HTTP_403_FORBIDDEN,
                        request_id=request_id,
                    )
            elif referer and _normalize_origin(referer) not in allowed_origins:
                return error_response(
                    code="CSRF_REFERER_MISMATCH",
                    message="Cross-origin referer rejected.",
                    status_code=status.HTTP_403_FORBIDDEN,
                    request_id=request_id,
                )

            # Enforce double-submit CSRF token when cookie session is active (exempt Bearer-only)
            has_session_cookie = settings.SESSION_COOKIE_NAME in request.cookies
            if has_session_cookie:
                cookie_csrf = request.cookies.get(settings.CSRF_COOKIE_NAME, "")
                header_csrf = request.headers.get("X-CSRF-Token", "")
                if not verify_csrf_token(cookie_csrf, header_csrf):
                    return error_response(
                        code="CSRF_TOKEN_INVALID",
                        message="Missing or invalid CSRF token.",
                        status_code=status.HTTP_403_FORBIDDEN,
                        request_id=request_id,
                    )

    response = await call_next(request)

    global _requests_total, _errors_5xx_total, _duration_seconds_sum, _duration_count
    elapsed_sec = time.perf_counter() - start_time
    matched_route = request.scope.get("route")
    route_path = getattr(matched_route, "path", None) or "unmatched"
    _requests_total += 1
    _duration_count += 1
    _duration_seconds_sum += elapsed_sec
    for le in _LATENCY_BUCKETS:
        if elapsed_sec <= le:
            _bucket_counts[le] = _bucket_counts.get(le, 0) + 1
    _route_requests[(request.method, str(route_path), str(response.status_code))] += 1
    if response.status_code >= 500:
        _errors_5xx_total += 1

    process_time_ms = round(elapsed_sec * 1000, 2)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Process-Time-Ms"] = str(process_time_ms)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if not (
        settings.ENVIRONMENT != "production"
        and request.url.path in ("/docs", "/redoc", "/api/v1/openapi.json")
    ):
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        )
    if settings.ENVIRONMENT == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


# ------------------------------------------------------------------------------
# 2. CORS Middleware (registered last to be outermost)
# ------------------------------------------------------------------------------
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-CSRF-Token",
        "X-Request-ID",
        "Idempotency-Key",
    ],
    expose_headers=["X-Request-ID"],
)


# ------------------------------------------------------------------------------
# 3. Global Exception Handlers
# ------------------------------------------------------------------------------
@app.exception_handler(RateLimitExceeded)
async def rate_limit_exception_handler(request: Request, exc: RateLimitExceeded):
    req_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    return error_response(
        code="RATE_LIMIT_EXCEEDED",
        message=f"Rate limit exceeded: {exc.detail}",
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        request_id=req_id,
    )


@app.exception_handler(AppException)
async def app_exception_handler(request: Request, exc: AppException):
    req_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    return error_response(
        code=exc.code,
        message=exc.message,
        details=exc.details,
        status_code=exc.status_code,
        request_id=req_id,
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    req_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    sanitized_errors = [
        {k: v for k, v in err.items() if k != "input"}
        for err in exc.errors()
    ]
    safe_errors = jsonable_encoder(sanitized_errors, custom_encoder={BaseException: str})
    return error_response(
        code="VALIDATION_ERROR",
        message="Request parameters failed validation.",
        details={"errors": safe_errors},
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        request_id=req_id,
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    req_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    logger.exception(f"Unhandled server error [Request ID: {req_id}]: {exc}")
    await _report_error_to_sentry(request, exc, req_id)
    return error_response(
        code="INTERNAL_SERVER_ERROR",
        message="An unexpected system error occurred. Please contact support.",
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        request_id=req_id,
    )


# ------------------------------------------------------------------------------
# 4. System Health & Readiness Endpoints
# ------------------------------------------------------------------------------
@app.get("/health", tags=["System"])
async def health_check():
    return {"status": "healthy", "service": "maancamera-backend", "timestamp": time.time()}


@app.get("/ready", tags=["System"])
async def readiness_check():
    db_status = "connected"
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
    except Exception as e:
        logger.warning(f"Database readiness probe failed: {e}")
        db_status = "disconnected"

    status_str = "ready" if db_status == "connected" else "degraded"
    return {
        "status": status_str,
        "database": db_status,
        "storage": "connected",
        "timestamp": time.time(),
    }


@app.get("/metrics", tags=["System"], include_in_schema=True)
async def prometheus_metrics():
    """Prometheus text-format counters and latency histograms (blocked externally by Caddy)."""
    lines = [
        "# HELP maancamera_up Service availability indicator",
        "# TYPE maancamera_up gauge",
        "maancamera_up 1",
        "# HELP maancamera_http_requests_total Total HTTP requests handled by route and status",
        "# TYPE maancamera_http_requests_total counter",
    ]
    for (method, path, status_code), count in sorted(_route_requests.items()):
        lines.append(
            f'maancamera_http_requests_total{{method="{_prom_escape(method)}",path="{_prom_escape(path)}",status="{_prom_escape(status_code)}"}} {int(count)}'
        )
    if not _route_requests:
        lines.append('maancamera_http_requests_total{method="GET",path="/metrics",status="200"} 0')
    lines.extend(
        [
            "# HELP maancamera_http_requests_all_total Unlabelled aggregate HTTP requests handled",
            "# TYPE maancamera_http_requests_all_total counter",
            f"maancamera_http_requests_all_total {_requests_total}",
            "# HELP maancamera_http_errors_5xx_total Total 5xx responses",
            "# TYPE maancamera_http_errors_5xx_total counter",
            f"maancamera_http_errors_5xx_total {_errors_5xx_total}",
            "# HELP maancamera_http_request_duration_seconds HTTP request latency histogram",
            "# TYPE maancamera_http_request_duration_seconds histogram",
        ]
    )
    for le in _LATENCY_BUCKETS:
        lines.append(f'maancamera_http_request_duration_seconds_bucket{{le="{le}"}} {int(_bucket_counts.get(le, 0))}')
    lines.append(f'maancamera_http_request_duration_seconds_bucket{{le="+Inf"}} {_duration_count}')
    lines.append(f"maancamera_http_request_duration_seconds_sum {_duration_seconds_sum:.6f}")
    lines.append(f"maancamera_http_request_duration_seconds_count {_duration_count}")
    lines.append("")
    return Response(content="\n".join(lines), media_type="text/plain; version=0.0.4")


# ------------------------------------------------------------------------------
# 5. Mount Modular API Routers under /api/v1
# ------------------------------------------------------------------------------
app.include_router(identity_router, prefix="/api/v1")
app.include_router(professionals_router, prefix="/api/v1")
app.include_router(portfolios_router, prefix="/api/v1")
app.include_router(search_router, prefix="/api/v1")
app.include_router(enquiries_router, prefix="/api/v1")
app.include_router(quotations_router, prefix="/api/v1")
app.include_router(bookings_router, prefix="/api/v1")
app.include_router(payments_router, prefix="/api/v1")
app.include_router(reviews_router, prefix="/api/v1")
app.include_router(admin_router, prefix="/api/v1")
app.include_router(ai_router, prefix="/api/v1")
