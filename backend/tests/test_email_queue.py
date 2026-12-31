"""Email delivery goes through the Celery queue with retries, and falls back to inline send."""

import pytest

from app.core.config import settings
from app.integrations.notifications import mailer
from app.workers import celery_app as workers


@pytest.fixture
def smtp_enabled(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.test")


@pytest.mark.asyncio
async def test_email_is_queued_when_broker_available(smtp_enabled, monkeypatch):
    queued: list[tuple] = []
    monkeypatch.setattr(workers.send_email_task, "delay", lambda *a: queued.append(a))
    monkeypatch.setattr(mailer, "_send_smtp_sync", lambda *a: pytest.fail("must not send inline"))

    await mailer.send_email_notification("a@example.com", "Hi", "Body", "evt")

    assert queued == [("a@example.com", "Hi", "Body", "evt")]


@pytest.mark.asyncio
async def test_email_falls_back_to_inline_send_when_queue_fails(smtp_enabled, monkeypatch):
    def broken_delay(*_a):
        raise ConnectionError("broker down")

    sent: list[tuple] = []
    monkeypatch.setattr(workers.send_email_task, "delay", broken_delay)
    monkeypatch.setattr(mailer, "_send_smtp_sync", lambda *a: sent.append(a))

    await mailer.send_email_notification("a@example.com", "Hi", "Body", "evt")

    assert sent == [("a@example.com", "Hi", "Body")]


def test_task_retries_failed_smtp_up_to_limit(monkeypatch):
    calls: list[int] = []

    def failing(*_a):
        calls.append(1)
        raise OSError("smtp down")

    monkeypatch.setattr(workers, "_send_smtp_sync", failing)
    result = workers.send_email_task.apply(args=("a@example.com", "Hi", "Body", "evt"))

    assert result.failed()
    assert len(calls) == 6  # first attempt + 5 retries
