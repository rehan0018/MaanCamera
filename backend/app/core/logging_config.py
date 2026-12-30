"""Structured JSON logging with per-request context (request id, user id, route, status, duration)."""

import contextvars
import json
import logging
from datetime import UTC, datetime

from app.core.config import settings
from app.core.security import PiiScrubbingFilter

request_id_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)

# Fields a caller may attach with logger.info(..., extra={...}); copied into the JSON document.
_EXTRA_FIELDS = ("method", "route", "status", "duration_ms", "user_id")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        doc: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = request_id_ctx.get()
        if request_id:
            doc["request_id"] = request_id
        for field in _EXTRA_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                doc[field] = value
        if record.exc_info:
            doc["exception"] = self.formatException(record.exc_info)
        return json.dumps(doc, default=str)


def use_json_logs() -> bool:
    fmt = settings.LOG_FORMAT.strip().lower()
    if fmt:
        return fmt == "json"
    return settings.ENVIRONMENT in ("staging", "production")


def configure_logging() -> None:
    """Install one root handler (JSON in staging/production, plain text elsewhere) with PII masking."""
    handler = logging.StreamHandler()
    if use_json_logs():
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    handler.addFilter(PiiScrubbingFilter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
