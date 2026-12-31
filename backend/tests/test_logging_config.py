"""JSON log format carries request context and masks PII."""

import json
import logging

from app.core.logging_config import JsonFormatter, request_id_ctx
from app.core.security import PiiScrubbingFilter


def _render(record: logging.LogRecord) -> dict:
    handler = logging.StreamHandler()
    handler.addFilter(PiiScrubbingFilter())
    assert handler.filter(record)
    return json.loads(JsonFormatter().format(record))


def test_json_log_has_request_context_and_extra_fields():
    token = request_id_ctx.set("req-123")
    try:
        record = logging.LogRecord("maancamera.access", logging.INFO, __file__, 1, "request completed", (), None)
        record.method, record.route, record.status, record.duration_ms, record.user_id = (
            "GET",
            "/api/v1/bookings/me",
            200,
            12.5,
            "u-1",
        )
        doc = _render(record)
    finally:
        request_id_ctx.reset(token)

    assert doc["request_id"] == "req-123"
    assert doc["route"] == "/api/v1/bookings/me" and doc["status"] == 200 and doc["duration_ms"] == 12.5
    assert doc["level"] == "INFO" and doc["user_id"] == "u-1"


def test_json_log_masks_email_and_includes_exception():
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        record = logging.LogRecord(
            "x", logging.ERROR, __file__, 1, "failed for %s", ("someone@example.com",), sys.exc_info()
        )
    doc = _render(record)
    assert "someone@example.com" not in doc["message"]
    assert "ValueError: boom" in doc["exception"]
