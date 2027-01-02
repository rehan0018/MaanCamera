"""Pluggable notification dispatcher supporting SMTP email and SMS OTP transports."""

import asyncio
import logging
import smtplib
from email.message import EmailMessage
from typing import Any

import httpx

from app.core.config import settings
from app.core.security import mask_pii_text

logger = logging.getLogger("maancamera.notifications")

# In-memory capture list active only when ENVIRONMENT == "test" for verification assertions
_TEST_OUTBOX: list[dict[str, Any]] = []


def get_test_outbox() -> list[dict[str, Any]]:
    """Return captured notification events in test mode."""
    return _TEST_OUTBOX


def clear_test_outbox() -> None:
    """Clear captured test notification events."""
    _TEST_OUTBOX.clear()


def _send_smtp_sync(recipient: str, subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["From"] = settings.SMTP_FROM_EMAIL
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body)

    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as client:
        if settings.SMTP_USE_TLS:
            client.starttls()
        if settings.SMTP_USER and settings.SMTP_PASSWORD:
            client.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        client.send_message(msg)


async def send_email_notification(recipient: str, subject: str, body: str, event_type: str) -> None:
    """Send an email via SMTP when configured, or log safely without leaking secrets/PII."""
    if settings.ENVIRONMENT == "test":
        _TEST_OUTBOX.append(
            {
                "channel": "email",
                "event_type": event_type,
                "recipient": recipient,
                "subject": subject,
                "body": body,
            }
        )
        return

    if settings.SMTP_HOST:
        try:
            await asyncio.to_thread(_send_smtp_sync, recipient, subject, body)
            logger.info("Sent email event=%s recipient=%s", event_type, mask_pii_text(recipient))
        except Exception:
            logger.exception("SMTP email delivery failed: event=%s recipient=%s", event_type, mask_pii_text(recipient))
            raise
        return

    logger.info("Email delivery skipped (SMTP_HOST unset): event=%s recipient=%s", event_type, mask_pii_text(recipient))


async def dispatch_sms_via_provider(phone: str, code: str, purpose: str) -> bool:
    """Deliver OTP using the configured HTTP SMS gateway (Twilio, MSG91, webhook, or log)."""
    provider = settings.SMS_PROVIDER
    if provider == "log":
        logger.info("SMS OTP logged only (SMS_PROVIDER=log): purpose=%s recipient=%s", purpose, mask_pii_text(phone))
        return False

    body_text = f"Your MaanCamera verification code is {code}. Valid for 10 minutes."
    async with httpx.AsyncClient(timeout=10.0) as client:
        if provider == "twilio":
            if not settings.TWILIO_ACCOUNT_SID or not settings.TWILIO_AUTH_TOKEN or not settings.TWILIO_FROM_NUMBER:
                raise RuntimeError("Twilio SMS configuration is incomplete.")
            resp = await client.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{settings.TWILIO_ACCOUNT_SID}/Messages.json",
                auth=(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN),
                data={"To": phone, "From": settings.TWILIO_FROM_NUMBER, "Body": body_text},
            )
            if resp.status_code >= 400:
                raise RuntimeError(f"Twilio SMS delivery failed with status {resp.status_code}.")
            logger.info("Dispatched SMS via Twilio: purpose=%s recipient=%s", purpose, mask_pii_text(phone))
            return True

        if provider == "msg91":
            if not settings.MSG91_AUTH_KEY or not settings.MSG91_TEMPLATE_ID:
                raise RuntimeError("MSG91 SMS configuration is incomplete.")
            resp = await client.post(
                "https://control.msg91.com/api/v5/flow/",
                headers={"authkey": settings.MSG91_AUTH_KEY, "Content-Type": "application/json"},
                json={
                    "template_id": settings.MSG91_TEMPLATE_ID,
                    "recipients": [{"mobiles": phone.lstrip("+"), "var1": code, "purpose": purpose}],
                },
            )
            if resp.status_code >= 400:
                raise RuntimeError(f"MSG91 SMS delivery failed with status {resp.status_code}.")
            logger.info("Dispatched SMS via MSG91: purpose=%s recipient=%s", purpose, mask_pii_text(phone))
            return True

        if provider == "webhook":
            if not settings.SMS_WEBHOOK_URL:
                raise RuntimeError("SMS_WEBHOOK_URL must be configured when SMS_PROVIDER=webhook.")
            headers = {"Content-Type": "application/json"}
            if settings.SMS_WEBHOOK_TOKEN:
                headers["Authorization"] = f"Bearer {settings.SMS_WEBHOOK_TOKEN}"
            resp = await client.post(
                settings.SMS_WEBHOOK_URL,
                headers=headers,
                json={"phone": phone, "code": code, "purpose": purpose, "message": body_text},
            )
            if resp.status_code >= 400:
                raise RuntimeError(f"SMS webhook failed with status {resp.status_code}.")
            logger.info("Dispatched SMS via webhook: purpose=%s recipient=%s", purpose, mask_pii_text(phone))
            return True

    raise RuntimeError(f"Unsupported SMS_PROVIDER: {provider}")


async def send_sms_otp(phone: str, code: str, purpose: str) -> None:
    """Dispatch OTP via configured SMS transport or record in test outbox without logging codes."""
    if settings.ENVIRONMENT == "test":
        _TEST_OUTBOX.append(
            {
                "channel": "sms",
                "event_type": purpose,
                "recipient": phone,
                "code": code,
            }
        )
        return

    try:
        await dispatch_sms_via_provider(phone, code, purpose)
    except Exception:
        logger.exception("SMS OTP dispatch failed: purpose=%s recipient=%s", purpose, mask_pii_text(phone))
        raise
