"""MaanCamera Modular Monolith FastAPI Application Entrypoint."""

import logging
import time
import uuid
from contextlib import asynccontextmanager
from urllib.parse import urlparse

import redis.asyncio as aioredis
import sentry_sdk
from fastapi import FastAPI, Request, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.exceptions import AppException
from app.core.logging_config import configure_logging, request_id_ctx
from app.core.observability import init_sentry, observe_http_request, render_prometheus_metrics
from app.core.rate_limit import limiter
from app.core.responses import error_response
from app.core.security import PiiScrubbingFilter, verify_csrf_token
from app.modules.admin.router import router as admin_router
from app.modules.ai.router import router as ai_router
from app.modules.bookings.router import router as bookings_router
from app.modules.enquiries.router import router as enquiries_router
from app.modules.identity.router import router as identity_router
from app.modules.messaging.router import router as messaging_router
from app.modules.payments.router import router as payments_router
from app.modules.portfolios.router import router as portfolios_router
from app.modules.professionals.router import router as professionals_router
from app.modules.quotations.router import router as quotations_router
from app.modules.reviews.router import router as reviews_router
from app.modules.search.router import router as search_router

configure_logging()
logger = logging.getLogger("maancamera")
logger.addFilter(PiiScrubbingFilter())
access_logger = logging.getLogger("maancamera.access")
_QUIET_ROUTES = frozenset({"/health", "/ready", "/metrics"})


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
init_sentry()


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
    request_id_ctx.set(request_id)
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

    elapsed_sec = time.perf_counter() - start_time
    matched_route = request.scope.get("route")
    route_path = str(getattr(matched_route, "path", None) or "unmatched")
    observe_http_request(request.method, route_path, response.status_code, elapsed_sec)

    process_time_ms = round(elapsed_sec * 1000, 2)
    if route_path not in _QUIET_ROUTES:
        access_logger.info(
            "request completed",
            extra={
                "method": request.method,
                "route": route_path,
                "status": response.status_code,
                "duration_ms": process_time_ms,
                "user_id": getattr(request.state, "user_id", None),
            },
        )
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
    with sentry_sdk.new_scope() as scope:
        scope.set_tag("request_id", req_id)
        scope.set_transaction_name(f"{request.method} {request.url.path}")
        sentry_sdk.capture_exception(exc)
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

    cache_status = "skipped"
    if settings.ENVIRONMENT in ("staging", "production"):
        cache_uri = (settings.RATE_LIMIT_STORAGE_URI or settings.REDIS_URL).strip()
        if cache_uri.startswith("redis://") or cache_uri.startswith("rediss://"):
            cache_status = "connected"
            redis_client = None
            try:
                redis_client = aioredis.from_url(cache_uri, socket_connect_timeout=2.0, socket_timeout=2.0)
                await redis_client.ping()
            except Exception as e:
                logger.warning(f"Valkey readiness probe failed: {e}")
                cache_status = "disconnected"
            finally:
                if redis_client is not None:
                    await redis_client.aclose()

    is_ready = db_status == "connected" and cache_status in ("connected", "skipped")
    return JSONResponse(
        status_code=status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "status": "ready" if is_ready else "degraded",
            "database": db_status,
            "cache": cache_status,
            "storage": "connected",
            "timestamp": time.time(),
        },
    )


@app.get("/metrics", tags=["System"], include_in_schema=True)
async def prometheus_metrics():
    """Prometheus text-format counters and latency histograms (blocked externally by Caddy)."""
    payload, media_type = render_prometheus_metrics()
    return Response(content=payload, media_type=media_type)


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
app.include_router(messaging_router, prefix="/api/v1")
