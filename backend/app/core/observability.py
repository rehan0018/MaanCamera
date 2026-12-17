"""Prometheus multiprocess metrics and PII-scrubbed Sentry error reporting."""

import os
from typing import Any

import sentry_sdk
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    multiprocess,
)

from app.core.config import settings
from app.core.security import mask_pii_text

_LATENCY_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1.0, 1.5, 2.5, 5.0)
_MULTIPROC_DIR = os.environ.get("PROMETHEUS_MULTIPROC_DIR", "").strip()
if _MULTIPROC_DIR:
    os.makedirs(_MULTIPROC_DIR, exist_ok=True)

_BASE_REGISTRY = CollectorRegistry(auto_describe=True)

MAANCAMERA_UP = Gauge(
    "maancamera_up",
    "Service availability indicator",
    multiprocess_mode="max",
    registry=_BASE_REGISTRY,
)
MAANCAMERA_UP.set(1)

HTTP_REQUESTS_TOTAL = Counter(
    "maancamera_http_requests_total",
    "Total HTTP requests handled by route and status",
    labelnames=("method", "path", "status"),
    registry=_BASE_REGISTRY,
)
HTTP_REQUESTS_ALL_TOTAL = Counter(
    "maancamera_http_requests_all_total",
    "Unlabelled aggregate HTTP requests handled",
    registry=_BASE_REGISTRY,
)
HTTP_ERRORS_5XX_TOTAL = Counter(
    "maancamera_http_errors_5xx_total",
    "Total 5xx responses",
    registry=_BASE_REGISTRY,
)
HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "maancamera_http_request_duration_seconds",
    "HTTP request latency histogram",
    buckets=_LATENCY_BUCKETS,
    registry=_BASE_REGISTRY,
)

_SENSITIVE_HEADERS = {"authorization", "cookie", "set-cookie", "x-csrf-token", "x-razorpay-signature"}
_sentry_initialized = False


def observe_http_request(method: str, route_path: str, status_code: int, elapsed_sec: float) -> None:
    """Record HTTP request counters and latency histogram observation."""
    HTTP_REQUESTS_TOTAL.labels(method=method, path=route_path, status=str(status_code)).inc()
    HTTP_REQUESTS_ALL_TOTAL.inc()
    if status_code >= 500:
        HTTP_ERRORS_5XX_TOTAL.inc()
    HTTP_REQUEST_DURATION_SECONDS.observe(max(0.0, elapsed_sec))


def render_prometheus_metrics() -> tuple[bytes, str]:
    """Serialize Prometheus metrics cleanly across single- or multi-worker deployments."""
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        return generate_latest(registry), CONTENT_TYPE_LATEST
    return generate_latest(_BASE_REGISTRY), CONTENT_TYPE_LATEST


def scrub_sentry_event(event: dict[str, Any], _hint: dict[str, Any] | None = None) -> dict[str, Any]:
    """Strip cookies, auth headers, frame locals, and email/phone PII before leaving the host."""
    req = event.get("request")
    if isinstance(req, dict):
        req.pop("cookies", None)
        req.pop("data", None)
        headers = req.get("headers")
        if isinstance(headers, dict):
            req["headers"] = {
                k: ("[REDACTED]" if k.lower() in _SENSITIVE_HEADERS else mask_pii_text(str(v)))
                for k, v in headers.items()
            }

    if isinstance(event.get("message"), str):
        event["message"] = mask_pii_text(event["message"])

    logentry = event.get("logentry")
    if isinstance(logentry, dict) and isinstance(logentry.get("formatted"), str):
        logentry["formatted"] = mask_pii_text(logentry["formatted"])

    exception = event.get("exception")
    if isinstance(exception, dict):
        for exc_val in exception.get("values", []) or []:
            if not isinstance(exc_val, dict):
                continue
            if isinstance(exc_val.get("value"), str):
                exc_val["value"] = mask_pii_text(exc_val["value"])[:500]
            stack = exc_val.get("stacktrace")
            if isinstance(stack, dict):
                for frame in stack.get("frames", []) or []:
                    if isinstance(frame, dict):
                        frame.pop("vars", None)

    breadcrumbs = event.get("breadcrumbs")
    if isinstance(breadcrumbs, dict):
        for crumb in breadcrumbs.get("values", []) or []:
            if isinstance(crumb, dict):
                if isinstance(crumb.get("message"), str):
                    crumb["message"] = mask_pii_text(crumb["message"])
                crumb.pop("data", None)

    event.pop("user", None)
    return event


def init_sentry() -> None:
    """Initialize official Sentry SDK (GlitchTip/Sentry compatible) strictly without PII."""
    global _sentry_initialized
    dsn = settings.SENTRY_DSN.strip()
    if not dsn or _sentry_initialized:
        return
    sentry_sdk.init(
        dsn=dsn,
        environment=settings.ENVIRONMENT,
        max_request_body_size="never",
        data_collection={
            "user_info": False,
            "cookies": {"mode": "off"},
            "http_headers": {"request": {"mode": "off"}},
            "http_bodies": [],
            "url_query_params": {"mode": "off"},
            "database_query_data": False,
            "stack_frame_variables": False,
        },
        traces_sample_rate=0.05 if settings.ENVIRONMENT == "production" else 0.0,
        before_send=scrub_sentry_event,  # type: ignore[arg-type]
    )
    _sentry_initialized = True
