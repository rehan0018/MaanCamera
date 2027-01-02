"""Payment service: Razorpay Orders API, idempotency, locking, ledger, refunds, and safe webhooks."""

import contextlib
import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.database import apply_rls_context, register_after_commit
from app.core.exceptions import (
    BusinessRuleViolationException,
    ConflictException,
    ForbiddenException,
    NotFoundException,
)
from app.integrations.notifications.mailer import send_email_notification
from app.modules.bookings.models import Booking
from app.modules.bookings.service import BookingService
from app.modules.identity.models import User
from app.modules.payments.models import Payment, PaymentEvent, PaymentLedgerEntry, Refund
from app.modules.payments.schemas import (
    CreatePaymentOrderRequest,
    CreatePaymentOrderResponse,
    PaymentLedgerEntryResponse,
    PaymentResponse,
    PayoutReleaseRequest,
    RefundRequest,
    RefundResponse,
    VerifyPaymentRequest,
)
from app.modules.platform.models import AuditLog, IdempotencyRecord
from app.modules.professionals.models import ProfessionalProfile
from app.modules.quotations.models import Quotation


def _summarize_ledger_totals(ledger: list[PaymentLedgerEntry]) -> dict[str, int]:
    """Summarize cumulative capture, refund, commission, hold, and payout amounts from ledger entries."""
    captured_credit = sum(
        e.amount_minor for e in ledger if e.entry_type == "payment_captured" and e.direction == "credit"
    )
    captured_debit = sum(
        e.amount_minor for e in ledger if e.entry_type == "payment_captured" and e.direction == "debit"
    )
    refund_debit = sum(
        e.amount_minor for e in ledger if e.entry_type == "refund_issued" and e.direction == "debit"
    )
    refund_credit = sum(
        e.amount_minor for e in ledger if e.entry_type == "refund_issued" and e.direction == "credit"
    )
    comm_debit = sum(
        e.amount_minor for e in ledger if e.entry_type == "platform_commission" and e.direction == "debit"
    )
    comm_credit = sum(
        e.amount_minor for e in ledger if e.entry_type == "platform_commission" and e.direction == "credit"
    )
    hold_credit = sum(
        e.amount_minor for e in ledger if e.entry_type == "payout_hold" and e.direction == "credit"
    )
    hold_debit = sum(
        e.amount_minor for e in ledger if e.entry_type == "payout_hold" and e.direction == "debit"
    )
    released_credit = sum(
        e.amount_minor for e in ledger if e.entry_type == "payout_released" and e.direction == "credit"
    )
    released_debit = sum(
        e.amount_minor for e in ledger if e.entry_type == "payout_released" and e.direction == "debit"
    )

    gross_captured = max(0, captured_credit - captured_debit)
    total_refunded = max(0, refund_debit - refund_credit)
    return {
        "gross_captured_minor": gross_captured,
        "total_refunded_minor": total_refunded,
        "net_collected_minor": max(0, gross_captured - total_refunded),
        "platform_commission_minor": max(0, comm_debit - comm_credit),
        "commission_reversed_minor": max(0, comm_credit),
        "payout_hold_minor": max(0, hold_credit - hold_debit),
        "payout_released_minor": max(0, released_credit - released_debit),
    }


def compute_mock_signature(order_id: str, payment_id: str) -> str:
    """Compute deterministic HMAC-SHA256 verification signature for dev/test mock mode."""
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        f"{order_id}|{payment_id}".encode(),
        hashlib.sha256,
    ).hexdigest()


def _normalize_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _safe_hmac_compare(signature: str | None, expected: str) -> bool:
    """Constant-time ASCII signature check that fails closed on non-ASCII inputs."""
    if not signature:
        return False
    try:
        return hmac.compare_digest(signature.encode("ascii"), expected.encode("ascii"))
    except UnicodeEncodeError:
        return False


async def _lock_booking_then_payment(
    db: AsyncSession, payment_id: uuid.UUID
) -> tuple[Booking, Payment]:
    """Acquire row locks in global order (Booking -> Payment) to eliminate deadlocks."""
    bid_row = (
        await db.execute(select(Payment.booking_id).where(Payment.id == payment_id))
    ).scalar_one_or_none()
    if bid_row is None:
        raise NotFoundException("Payment", payment_id)

    booking = (
        await db.execute(select(Booking).where(Booking.id == bid_row).with_for_update())
    ).scalar_one_or_none()
    if not booking:
        raise NotFoundException("Booking", bid_row)

    payment = (
        await db.execute(select(Payment).where(Payment.id == payment_id).with_for_update())
    ).scalar_one_or_none()
    if not payment:
        raise NotFoundException("Payment", payment_id)
    return booking, payment


def _match_pending_order_replay(
    open_payment: Payment | None,
    *,
    payment_type: str,
    provider: str,
    expected_amount: int,
) -> CreatePaymentOrderResponse | None:
    """Return an idempotent replay DTO when an existing pending order matches the stage and amount."""
    if (
        open_payment
        and open_payment.payment_type == payment_type
        and open_payment.provider == provider
        and open_payment.amount_minor == expected_amount
        and open_payment.provider_order_id
    ):
        return CreatePaymentOrderResponse(
            payment_id=open_payment.id,
            booking_id=open_payment.booking_id,
            provider=open_payment.provider,
            provider_order_id=open_payment.provider_order_id,
            provider_key_id=settings.RAZORPAY_KEY_ID if provider == "razorpay" else None,
            amount_minor=open_payment.amount_minor,
            currency_code=open_payment.currency_code,
            client_secret=None,
            idempotent_replay=True,
        )
    return None


class PaymentService:
    @staticmethod
    async def _create_razorpay_order(
        *,
        payment_id: uuid.UUID,
        amount_minor: int,
        currency: str,
        booking_id: uuid.UUID,
        payment_type: str,
    ) -> str:
        """Create real order on Razorpay Orders API and return its provider order_id."""
        if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
            raise BusinessRuleViolationException("Razorpay API credentials are not configured.")

        payload = {
            "amount": amount_minor,
            "currency": currency.upper(),
            "receipt": str(payment_id)[:40],
            "notes": {
                "payment_id": str(payment_id),
                "booking_id": str(booking_id),
                "payment_type": payment_type,
            },
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                "https://api.razorpay.com/v1/orders",
                auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET),
                json=payload,
            )
        if resp.status_code not in (200, 201):
            raise BusinessRuleViolationException("Failed to create payment order with Razorpay gateway.")
        data = resp.json()
        order_id = data.get("id")
        if not order_id or not isinstance(order_id, str):
            raise BusinessRuleViolationException("Razorpay gateway returned an invalid order response.")
        return order_id

    @staticmethod
    async def _create_razorpay_refund(
        provider_payment_id: str,
        amount_minor: int,
        reason: str,
        idempotency_key: str | None = None,
    ) -> str:
        """Issue refund via Razorpay Refunds API and return provider refund_id."""
        if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
            raise BusinessRuleViolationException("Razorpay API credentials are not configured.")

        headers = {"X-Razorpay-Idempotency": idempotency_key.strip()} if idempotency_key else {}
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"https://api.razorpay.com/v1/payments/{provider_payment_id}/refund",
                auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET),
                headers=headers,
                json={"amount": amount_minor, "notes": {"reason": reason[:250]}},
            )
        if resp.status_code not in (200, 201):
            raise BusinessRuleViolationException("Failed to process refund with Razorpay gateway.")
        data = resp.json()
        refund_id = data.get("id")
        if not refund_id or not isinstance(refund_id, str):
            raise BusinessRuleViolationException("Razorpay gateway returned an invalid refund response.")
        return refund_id

    @staticmethod
    async def _create_razorpayx_payout(
        *,
        fund_account_id: str,
        amount_minor: int,
        currency_code: str,
        reference_id: str,
        mode: str,
        booking_id: uuid.UUID,
    ) -> str:
        """Initiate an automated payout via RazorpayX Payouts API and return provider payout_id."""
        if (
            not settings.RAZORPAY_KEY_ID
            or not settings.RAZORPAY_KEY_SECRET
            or not settings.RAZORPAYX_ACCOUNT_NUMBER
        ):
            raise BusinessRuleViolationException("RazorpayX payout credentials are not configured.")

        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                "https://api.razorpay.com/v1/payouts",
                auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET),
                headers={"X-Payout-Idempotency": reference_id},
                json={
                    "account_number": settings.RAZORPAYX_ACCOUNT_NUMBER,
                    "fund_account_id": fund_account_id,
                    "amount": amount_minor,
                    "currency": currency_code,
                    "mode": mode,
                    "purpose": "payout",
                    "queue_if_low_balance": True,
                    "reference_id": reference_id[:40],
                    "narration": f"MaanCamera booking {str(booking_id)[:8]}",
                },
            )
        if resp.status_code not in (200, 201):
            raise BusinessRuleViolationException("Failed to initiate payout with RazorpayX gateway.")
        data = resp.json()
        payout_id = data.get("id")
        if not payout_id or not isinstance(payout_id, str):
            raise BusinessRuleViolationException("RazorpayX gateway returned an invalid payout response.")
        return payout_id

    @staticmethod
    async def create_order(
        db: AsyncSession,
        current_user: User,
        req: CreatePaymentOrderRequest,
        *,
        idempotency_key: str | None = None,
    ) -> CreatePaymentOrderResponse:
        # 1. Check explicit Idempotency-Key record if supplied
        scoped_key: str | None = None
        if idempotency_key:
            scoped_key = f"payment_order:{current_user.id}:{idempotency_key.strip()}"
            existing_rec = await db.get(IdempotencyRecord, scoped_key)
            if existing_rec and _normalize_utc(existing_rec.expires_at) > datetime.now(UTC):
                payload = dict(existing_rec.response_payload)
                if payload.get("booking_id") != str(req.booking_id) or payload.get("payment_type") != req.payment_type:
                    raise ConflictException("Idempotency-Key already used for a different payment request.")
                return CreatePaymentOrderResponse(
                    payment_id=uuid.UUID(payload["payment_id"]),
                    booking_id=uuid.UUID(payload["booking_id"]),
                    provider=payload["provider"],
                    provider_order_id=payload["provider_order_id"],
                    provider_key_id=payload.get("provider_key_id"),
                    amount_minor=int(payload["amount_minor"]),
                    currency_code=payload["currency_code"],
                    client_secret=None,
                    idempotent_replay=True,
                )

        # 2. Lock Booking FOR UPDATE so balance and pending orders cannot race
        stmt = select(Booking).where(Booking.id == req.booking_id).with_for_update()
        booking = (await db.execute(stmt)).scalar_one_or_none()
        if not booking:
            raise NotFoundException("Booking", req.booking_id)

        if current_user.role != "admin" and booking.customer_id != current_user.id:
            raise ForbiddenException("You do not have permission to initiate payments for this booking.")

        if booking.booking_status in ("cancelled", "completed", "disputed"):
            raise BusinessRuleViolationException(
                f"Cannot create payment order for booking in '{booking.booking_status}' status."
            )

        remaining_balance = max(0, booking.agreed_amount_minor - (booking.paid_amount_minor or 0))
        if remaining_balance <= 0:
            raise BusinessRuleViolationException("Booking has already been fully paid.")

        # 3. Server-side amount computation capped strictly by remaining balance
        if req.payment_type == "advance":
            if booking.quotation_id:
                quot = await db.get(Quotation, booking.quotation_id)
                raw_advance = (
                    quot.advance_amount_minor
                    if quot and quot.advance_amount_minor > 0
                    else (booking.agreed_amount_minor * settings.DEFAULT_ADVANCE_PERCENT) // 100
                )
            else:
                raw_advance = (booking.agreed_amount_minor * settings.DEFAULT_ADVANCE_PERCENT) // 100
            expected_amount = min(remaining_balance, max(1, raw_advance))
        else:
            expected_amount = remaining_balance

        if expected_amount <= 0 or expected_amount > remaining_balance:
            raise BusinessRuleViolationException("Payment order amount exceeds remaining booking balance.")

        provider = settings.PAYMENT_PROVIDER
        if settings.ENVIRONMENT == "production" and provider == "mock":
            raise BusinessRuleViolationException("Mock payment provider is disabled in production.")

        # 4. Enforce single pending payment order per booking and idempotent reuse for matching stage
        open_stmt = (
            select(Payment)
            .where(
                Payment.booking_id == req.booking_id,
                Payment.payment_status == "pending",
            )
            .order_by(Payment.created_at.desc())
            .with_for_update()
        )
        open_payments = list((await db.execute(open_stmt)).scalars().all())
        for open_payment in open_payments:
            replay = _match_pending_order_replay(
                open_payment,
                payment_type=req.payment_type,
                provider=provider,
                expected_amount=expected_amount,
            )
            if replay:
                return replay
        if open_payments:
            raise ConflictException(
                "An open payment order is already pending for this booking. Complete or expire it before initiating another."
            )

        payment_id = uuid.uuid4()
        currency = (booking.currency_code or "INR").upper()
        if provider == "razorpay":
            provider_order_id = await PaymentService._create_razorpay_order(
                payment_id=payment_id,
                amount_minor=expected_amount,
                currency=currency,
                booking_id=req.booking_id,
                payment_type=req.payment_type,
            )
        else:
            provider_order_id = f"order_{provider}_{uuid.uuid4().hex[:12]}"

        uid_str = str(current_user.id)
        role_str = str(current_user.role)
        payment = Payment(
            id=payment_id,
            booking_id=req.booking_id,
            provider=provider,
            provider_order_id=provider_order_id,
            amount_minor=expected_amount,
            currency_code=currency,
            payment_status="pending",
            payment_type=req.payment_type,
        )
        try:
            db.add(payment)
            await db.flush()
        except IntegrityError as exc:
            # Concurrent request created the pending order first (e.g. without row-lock isolation)
            await db.rollback()
            await apply_rls_context(db, user_id=uid_str, role=role_str)
            winner = (
                await db.execute(
                    select(Payment)
                    .where(
                        Payment.booking_id == req.booking_id,
                        Payment.payment_status == "pending",
                    )
                    .order_by(Payment.created_at.desc())
                )
            ).scalars().first()
            replay = _match_pending_order_replay(
                winner,
                payment_type=req.payment_type,
                provider=provider,
                expected_amount=expected_amount,
            )
            if replay:
                return replay
            raise ConflictException(
                "An open payment order is already pending for this booking. Complete or expire it before initiating another."
            ) from exc

        key_id = settings.RAZORPAY_KEY_ID if provider == "razorpay" else None
        if scoped_key:
            db.add(
                IdempotencyRecord(
                    key=scoped_key,
                    action="create_payment_order",
                    response_code=201,
                    response_payload={
                        "payment_id": str(payment.id),
                        "booking_id": str(payment.booking_id),
                        "payment_type": req.payment_type,
                        "provider": provider,
                        "provider_order_id": provider_order_id,
                        "provider_key_id": key_id,
                        "amount_minor": payment.amount_minor,
                        "currency_code": payment.currency_code,
                    },
                    expires_at=datetime.now(UTC) + timedelta(hours=24),
                )
            )
            await db.flush()

        return CreatePaymentOrderResponse(
            payment_id=payment.id,
            booking_id=payment.booking_id,
            provider=provider,
            provider_order_id=provider_order_id,
            provider_key_id=key_id,
            amount_minor=payment.amount_minor,
            currency_code=payment.currency_code,
            client_secret=None,
            idempotent_replay=False,
        )

    @staticmethod
    async def _fetch_razorpay_payment_entity(provider_payment_id: str) -> dict[str, Any]:
        """Confirm captured amount and currency directly from Razorpay API."""
        if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
            raise BusinessRuleViolationException("Razorpay API credentials are not configured.")

        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"https://api.razorpay.com/v1/payments/{provider_payment_id}",
                auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET),
            )
            if resp.status_code != 200:
                raise BusinessRuleViolationException("Failed to verify payment details with Razorpay gateway.")
            return dict(resp.json())

    @staticmethod
    def _record_capture_ledger(
        db: AsyncSession, booking: Booking, payment: Payment
    ) -> None:
        """Append immutable capture, platform commission, and payable hold ledger entries."""
        commission = (payment.amount_minor * settings.PLATFORM_COMMISSION_BPS) // 10_000
        payable = payment.amount_minor - commission

        db.add(
            PaymentLedgerEntry(
                booking_id=booking.id,
                payment_id=payment.id,
                entry_type="payment_captured",
                direction="credit",
                amount_minor=payment.amount_minor,
                currency_code=payment.currency_code,
                notes=f"Captured {payment.payment_type} payment via {payment.provider}",
            )
        )
        if commission > 0:
            db.add(
                PaymentLedgerEntry(
                    booking_id=booking.id,
                    payment_id=payment.id,
                    entry_type="platform_commission",
                    direction="debit",
                    amount_minor=commission,
                    currency_code=payment.currency_code,
                    notes=f"Platform commission ({settings.PLATFORM_COMMISSION_BPS} bps)",
                )
            )
        if payable > 0:
            db.add(
                PaymentLedgerEntry(
                    booking_id=booking.id,
                    payment_id=payment.id,
                    entry_type="payout_hold",
                    direction="credit",
                    amount_minor=payable,
                    currency_code=payment.currency_code,
                    notes="Held until shoot completion and acceptance",
                )
            )

    @staticmethod
    def _record_refund_ledger(
        db: AsyncSession,
        booking: Booking,
        payment: Payment,
        refund: Refund,
        reason: str,
        *,
        actor_user_id: uuid.UUID | None = None,
        already_refunded_before: int = 0,
    ) -> None:
        """Append immutable refund debit and exact cumulative commission/payout-hold reversals."""
        db.add(
            PaymentLedgerEntry(
                booking_id=booking.id,
                payment_id=payment.id,
                refund_id=refund.id,
                entry_type="refund_issued",
                direction="debit",
                amount_minor=refund.amount_minor,
                currency_code=payment.currency_code,
                notes=reason,
            )
        )
        cum_comm_before = (already_refunded_before * settings.PLATFORM_COMMISSION_BPS) // 10_000
        cum_comm_after = (
            (already_refunded_before + refund.amount_minor) * settings.PLATFORM_COMMISSION_BPS
        ) // 10_000
        rev_commission = max(0, cum_comm_after - cum_comm_before)
        rev_payable = refund.amount_minor - rev_commission
        if rev_commission > 0:
            db.add(
                PaymentLedgerEntry(
                    booking_id=booking.id,
                    payment_id=payment.id,
                    refund_id=refund.id,
                    entry_type="platform_commission",
                    direction="credit",
                    amount_minor=rev_commission,
                    currency_code=payment.currency_code,
                    notes="Proportional commission reversal on refund",
                )
            )
        if rev_payable > 0:
            db.add(
                PaymentLedgerEntry(
                    booking_id=booking.id,
                    payment_id=payment.id,
                    refund_id=refund.id,
                    entry_type="payout_hold",
                    direction="debit",
                    amount_minor=rev_payable,
                    currency_code=payment.currency_code,
                    notes="Payout hold released/reversed for refund",
                )
            )
        db.add(
            AuditLog(
                actor_user_id=actor_user_id,
                action="payment_refunded",
                resource_type="refund",
                resource_id=refund.id,
                metadata_payload={
                    "booking_id": str(booking.id),
                    "payment_id": str(payment.id),
                    "amount_minor": refund.amount_minor,
                    "provider_refund_id": refund.provider_refund_id,
                    "reason": reason[:200],
                },
            )
        )

    @staticmethod
    def _apply_captured_payment(
        db: AsyncSession,
        booking: Booking,
        payment: Payment,
        provider_payment_id: str | None,
        signature: str | None,
        *,
        allow_overcapture_audit: bool = False,
    ) -> None:
        """Apply verified payment amount to booking row and ledger (expects Booking -> Payment locked)."""
        if payment.payment_status == "captured":
            return
        if payment.payment_status == "refunded":
            raise BusinessRuleViolationException("Cannot mark a refunded payment as captured.")

        new_paid_total = (booking.paid_amount_minor or 0) + payment.amount_minor
        is_cancelled = booking.booking_status == "cancelled"
        is_overcapture = new_paid_total > booking.agreed_amount_minor

        if (is_cancelled or is_overcapture) and not allow_overcapture_audit:
            if is_cancelled:
                raise BusinessRuleViolationException("Cannot capture payment for a cancelled booking.")
            raise BusinessRuleViolationException(
                "Capturing this payment would exceed the agreed booking total."
            )

        payment.payment_status = "captured"
        if provider_payment_id:
            payment.provider_payment_id = provider_payment_id
        if signature:
            payment.signature = signature
        payment.verified_at = datetime.now(UTC)

        booking.paid_amount_minor = new_paid_total
        if is_cancelled or is_overcapture:
            db.add(
                PaymentLedgerEntry(
                    booking_id=booking.id,
                    payment_id=payment.id,
                    entry_type="payment_captured",
                    direction="credit",
                    amount_minor=payment.amount_minor,
                    currency_code=payment.currency_code,
                    notes="Gateway capture recorded while booking cancelled/overpaid (refund review required)",
                )
            )
            db.add(
                AuditLog(
                    actor_user_id=None,
                    action="payment_capture_anomaly_needs_review",
                    resource_type="payment",
                    resource_id=payment.id,
                    metadata_payload={
                        "booking_id": str(booking.id),
                        "booking_status": booking.booking_status,
                        "paid_amount_minor": new_paid_total,
                        "agreed_amount_minor": booking.agreed_amount_minor,
                    },
                )
            )
            return

        if booking.booking_status == "pending_payment":
            booking.booking_status = "confirmed"

        PaymentService._record_capture_ledger(db, booking, payment)

    @staticmethod
    async def _persist_failed_payment(db: AsyncSession, payment_id: uuid.UUID) -> None:
        """Release active transaction lock cleanly and persist failed payment status."""
        if not db.bind:
            return
        if db.in_transaction():
            await db.rollback()
        iso_factory = async_sessionmaker(bind=db.bind, class_=AsyncSession, expire_on_commit=False)
        async with iso_factory() as iso_db:
            await apply_rls_context(iso_db, role="system")
            failed_payment = await iso_db.get(Payment, payment_id)
            if failed_payment and failed_payment.payment_status == "pending":
                failed_payment.payment_status = "failed"
                await iso_db.commit()

    @staticmethod
    async def verify_payment(
        db: AsyncSession, current_user: User, req: VerifyPaymentRequest
    ) -> Payment:
        booking, payment = await _lock_booking_then_payment(db, req.payment_id)

        if current_user.role != "admin" and booking.customer_id != current_user.id:
            raise ForbiddenException("You do not have permission to verify payments for this booking.")

        if payment.payment_status == "captured":
            return payment
        if booking.booking_status == "cancelled":
            raise BusinessRuleViolationException("Cannot capture payment for a cancelled booking.")

        if not req.provider_signature:
            raise BusinessRuleViolationException("Payment signature is required for verification.")

        if payment.provider == "mock":
            if settings.ENVIRONMENT == "production":
                raise BusinessRuleViolationException("Mock payment verification is disabled in production.")
            expected_mock = compute_mock_signature(payment.provider_order_id or "", req.provider_payment_id)
            if not _safe_hmac_compare(req.provider_signature, expected_mock):
                await PaymentService._persist_failed_payment(db, payment.id)
                raise BusinessRuleViolationException("Payment signature verification failed.")
            if req.amount_minor is not None and req.amount_minor != payment.amount_minor:
                await PaymentService._persist_failed_payment(db, payment.id)
                raise BusinessRuleViolationException("Verified payment amount mismatch.")

        elif payment.provider == "razorpay":
            if not settings.RAZORPAY_KEY_SECRET:
                raise BusinessRuleViolationException("Razorpay key secret is not configured.")
            expected = hmac.new(
                settings.RAZORPAY_KEY_SECRET.encode("utf-8"),
                f"{payment.provider_order_id}|{req.provider_payment_id}".encode(),
                hashlib.sha256,
            ).hexdigest()
            if not _safe_hmac_compare(req.provider_signature, expected):
                await PaymentService._persist_failed_payment(db, payment.id)
                raise BusinessRuleViolationException("Payment signature verification failed.")

            # Confirm exact order_id, amount, currency, and strictly captured status from Razorpay API
            entity = await PaymentService._fetch_razorpay_payment_entity(req.provider_payment_id)
            entity_amount = entity.get("amount")
            entity_currency = str(entity.get("currency", "")).upper()
            entity_order_id = entity.get("order_id")
            if (
                entity_amount != payment.amount_minor
                or entity_currency != payment.currency_code.upper()
                or not entity_order_id
                or entity_order_id != payment.provider_order_id
                or entity.get("status") != "captured"
            ):
                await PaymentService._persist_failed_payment(db, payment.id)
                raise BusinessRuleViolationException("Gateway payment order, amount, or status mismatch.")
        else:
            raise BusinessRuleViolationException(f"Unsupported payment provider '{payment.provider}'.")

        PaymentService._apply_captured_payment(
            db=db,
            booking=booking,
            payment=payment,
            provider_payment_id=req.provider_payment_id,
            signature=req.provider_signature,
        )
        await db.flush()
        if current_user.email:
            cust_email = current_user.email
            amt_inr = payment.amount_minor / 100
            stage = payment.payment_type

            async def _notify_capture() -> None:
                with contextlib.suppress(Exception):
                    await send_email_notification(
                        recipient=cust_email,
                        subject="MaanCamera Payment Confirmed",
                        body=f"Payment of INR {amt_inr:,.2f} ({stage}) has been confirmed for your booking.",
                        event_type="payment_captured",
                    )

            register_after_commit(db, _notify_capture)
        return payment

    @staticmethod
    async def process_webhook(
        db: AsyncSession,
        provider: str,
        event_id: str | None,
        payload_str: str,
        signature: str | None = None,
    ) -> bool:
        await apply_rls_context(db, role="system")

        # 1. Fail-closed signature check BEFORE trusting any payload field (safe against non-ASCII)
        if provider == "razorpay":
            if not settings.RAZORPAY_WEBHOOK_SECRET:
                raise BusinessRuleViolationException("Razorpay webhook secret is not configured.")
            expected = hmac.new(
                settings.RAZORPAY_WEBHOOK_SECRET.encode("utf-8"),
                payload_str.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            if not _safe_hmac_compare(signature, expected):
                raise BusinessRuleViolationException("Invalid webhook signature.")
        elif provider == "mock":
            if settings.ENVIRONMENT == "production":
                raise BusinessRuleViolationException("Mock payment webhooks are disabled in production.")
            expected_mock = hmac.new(
                settings.SECRET_KEY.encode("utf-8"),
                payload_str.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
            if not _safe_hmac_compare(signature, expected_mock):
                raise BusinessRuleViolationException("Invalid webhook signature.")
        else:
            raise BusinessRuleViolationException(f"Unsupported webhook provider '{provider}'.")

        payload_hash = hashlib.sha256(payload_str.encode("utf-8")).hexdigest()
        try:
            raw_payload = json.loads(payload_str)
        except Exception as exc:
            raise BusinessRuleViolationException("Invalid JSON webhook payload.") from exc

        # Read event & id strictly from the HMAC-signed JSON body (ignore untrusted header ids)
        event_type = raw_payload.get("event")
        if not event_type or not isinstance(event_type, str):
            raise BusinessRuleViolationException("Webhook payload must specify a valid 'event' name.")

        signed_event_id = raw_payload.get("id")
        resolved_event_id = (
            signed_event_id
            if isinstance(signed_event_id, str) and signed_event_id.strip()
            else f"hash_{payload_hash}"
        )

        stmt = select(PaymentEvent).where(
            PaymentEvent.provider == provider,
            PaymentEvent.provider_event_id == resolved_event_id,
        )
        if (await db.execute(stmt)).scalar_one_or_none():
            return True

        matched_payment_id: uuid.UUID | None = None
        payment_entity = raw_payload.get("payload", {}).get("payment", {}).get("entity", {})
        refund_entity = raw_payload.get("payload", {}).get("refund", {}).get("entity", {})

        if event_type in ("payment.captured", "order.paid", "payment.failed"):
            order_id = payment_entity.get("order_id")
            if order_id:
                p_lookup = (
                    await db.execute(select(Payment.id).where(Payment.provider_order_id == order_id))
                ).scalar_one_or_none()
                if p_lookup:
                    booking, p = await _lock_booking_then_payment(db, p_lookup)
                    matched_payment_id = p.id
                    if event_type in ("payment.captured", "order.paid"):
                        if p.payment_status in ("pending", "failed"):
                            captured_amount = payment_entity.get("amount")
                            captured_currency = str(payment_entity.get("currency", p.currency_code)).upper()
                            if captured_amount is None or int(captured_amount) != p.amount_minor:
                                raise BusinessRuleViolationException(
                                    "Webhook payment amount does not match order amount."
                                )
                            if captured_currency != p.currency_code.upper():
                                raise BusinessRuleViolationException(
                                    "Webhook payment currency does not match order currency."
                                )
                            PaymentService._apply_captured_payment(
                                db=db,
                                booking=booking,
                                payment=p,
                                provider_payment_id=payment_entity.get("id"),
                                signature=signature,
                                allow_overcapture_audit=True,
                            )
                    elif event_type == "payment.failed" and p.payment_status == "pending":
                        p.payment_status = "failed"

        elif event_type == "refund.processed":
            provider_pay_id = refund_entity.get("payment_id") or payment_entity.get("id")
            provider_ref_id = refund_entity.get("id")
            if provider_pay_id:
                p_lookup = (
                    await db.execute(
                        select(Payment.id).where(Payment.provider_payment_id == provider_pay_id)
                    )
                ).scalar_one_or_none()
                if p_lookup:
                    booking, p = await _lock_booking_then_payment(db, p_lookup)
                    matched_payment_id = p.id
                    refund_amount = int(refund_entity.get("amount") or 0)
                    if refund_amount > 0:
                        existing_ref = None
                        if provider_ref_id:
                            existing_ref = (
                                await db.execute(
                                    select(Refund).where(Refund.provider_refund_id == provider_ref_id)
                                )
                            ).scalar_one_or_none()
                        if not existing_ref:
                            already_refunded = int(
                                (
                                    await db.execute(
                                        select(func.coalesce(func.sum(Refund.amount_minor), 0)).where(
                                            Refund.payment_id == p.id,
                                            Refund.status == "processed",
                                        )
                                    )
                                ).scalar()
                                or 0
                            )
                            if already_refunded + refund_amount <= p.amount_minor:
                                ref_row = Refund(
                                    payment_id=p.id,
                                    amount_minor=refund_amount,
                                    currency_code=p.currency_code,
                                    reason="Gateway refund webhook processed",
                                    status="processed",
                                    provider_refund_id=provider_ref_id,
                                )
                                db.add(ref_row)
                                await db.flush()
                                PaymentService._record_refund_ledger(
                                    db=db,
                                    booking=booking,
                                    payment=p,
                                    refund=ref_row,
                                    reason="Webhook refund processed",
                                    actor_user_id=None,
                                    already_refunded_before=already_refunded,
                                )
                                booking.paid_amount_minor = max(
                                    0, (booking.paid_amount_minor or 0) - refund_amount
                                )
                                if already_refunded + refund_amount == p.amount_minor:
                                    p.payment_status = "refunded"

        event = PaymentEvent(
            payment_id=matched_payment_id,
            provider=provider,
            provider_event_id=resolved_event_id,
            event_type=event_type,
            payload_hash=payload_hash,
            raw_payload=raw_payload,
            received_at=datetime.now(UTC),
            processed_at=datetime.now(UTC),
        )
        try:
            async with db.begin_nested():
                db.add(event)
                await db.flush()
        except IntegrityError:
            return True
        return True

    @staticmethod
    async def create_refund(
        db: AsyncSession,
        payment_id: uuid.UUID,
        current_user: User,
        req: RefundRequest,
        *,
        idempotency_key: str | None = None,
    ) -> Refund:
        if current_user.role != "admin":
            raise ForbiddenException(
                "Direct gateway refunds require admin approval; submit a cancellation or dispute."
            )

        scoped_key: str | None = None
        if idempotency_key:
            scoped_key = f"payment_refund:{current_user.id}:{payment_id}:{idempotency_key.strip()}"
            existing_rec = await db.get(IdempotencyRecord, scoped_key)
            if existing_rec and _normalize_utc(existing_rec.expires_at) > datetime.now(UTC):
                existing_ref = await db.get(Refund, uuid.UUID(str(existing_rec.response_payload["refund_id"])))
                if existing_ref:
                    return existing_ref

        booking, payment = await _lock_booking_then_payment(db, payment_id)

        if payment.payment_status not in ("captured", "refunded"):
            raise BusinessRuleViolationException("Only captured payments can be refunded.")

        already_refunded = int(
            (
                await db.execute(
                    select(func.coalesce(func.sum(Refund.amount_minor), 0)).where(
                        Refund.payment_id == payment.id,
                        Refund.status == "processed",
                    )
                )
            ).scalar()
            or 0
        )
        remaining_refundable = payment.amount_minor - already_refunded
        if req.amount_minor > remaining_refundable:
            raise BusinessRuleViolationException(
                f"Refund amount exceeds remaining refundable balance ({remaining_refundable} minor units)."
            )

        if payment.provider == "razorpay":
            if not payment.provider_payment_id:
                raise BusinessRuleViolationException("Missing Razorpay payment ID for refund.")
            provider_refund_id = await PaymentService._create_razorpay_refund(
                payment.provider_payment_id,
                req.amount_minor,
                req.reason,
                idempotency_key=idempotency_key,
            )
        else:
            provider_refund_id = f"rfnd_{payment.provider}_{uuid.uuid4().hex[:10]}"

        refund = Refund(
            payment_id=payment.id,
            amount_minor=req.amount_minor,
            currency_code=payment.currency_code,
            reason=req.reason,
            status="processed",
            provider_refund_id=provider_refund_id,
        )
        db.add(refund)
        await db.flush()

        PaymentService._record_refund_ledger(
            db=db,
            booking=booking,
            payment=payment,
            refund=refund,
            reason=req.reason,
            actor_user_id=current_user.id,
            already_refunded_before=already_refunded,
        )
        booking.paid_amount_minor = max(0, (booking.paid_amount_minor or 0) - req.amount_minor)
        if already_refunded + req.amount_minor == payment.amount_minor:
            payment.payment_status = "refunded"

        if scoped_key:
            db.add(
                IdempotencyRecord(
                    key=scoped_key,
                    action="create_refund",
                    response_code=201,
                    response_payload={"refund_id": str(refund.id)},
                    expires_at=datetime.now(UTC) + timedelta(hours=24),
                )
            )
        await db.flush()
        return refund

    @staticmethod
    async def get_booking_payment_summary(
        db: AsyncSession, booking_id: uuid.UUID, current_user: User
    ) -> dict[str, Any]:
        booking = await BookingService.get_booking_by_id(db, booking_id, current_user)
        payments = list(
            (
                await db.execute(
                    select(Payment).where(Payment.booking_id == booking.id).order_by(Payment.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        payment_ids = [p.id for p in payments]
        refunds: list[Refund] = []
        if payment_ids:
            refunds = list(
                (
                    await db.execute(
                        select(Refund).where(Refund.payment_id.in_(payment_ids)).order_by(Refund.created_at.desc())
                    )
                )
                .scalars()
                .all()
            )
        ledger = list(
            (
                await db.execute(
                    select(PaymentLedgerEntry)
                    .where(PaymentLedgerEntry.booking_id == booking.id)
                    .order_by(PaymentLedgerEntry.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        ledger_summary = _summarize_ledger_totals(ledger)
        return {
            "booking_id": str(booking.id),
            "agreed_amount_minor": booking.agreed_amount_minor,
            "paid_amount_minor": booking.paid_amount_minor,
            "remaining_amount_minor": max(0, booking.agreed_amount_minor - (booking.paid_amount_minor or 0)),
            "ledger_summary": ledger_summary,
            "payments": [PaymentResponse.model_validate(p).model_dump(mode="json") for p in payments],
            "refunds": [RefundResponse.model_validate(r).model_dump(mode="json") for r in refunds],
            "ledger_entries": [
                PaymentLedgerEntryResponse.model_validate(entry).model_dump(mode="json")
                for entry in ledger
            ],
        }

    @staticmethod
    async def release_payout(
        db: AsyncSession, booking_id: uuid.UUID, admin_user: User, req: PayoutReleaseRequest
    ) -> dict[str, Any]:
        """Release held escrow payout after booking completion and customer acceptance."""
        booking = (
            await db.execute(select(Booking).where(Booking.id == booking_id).with_for_update())
        ).scalar_one_or_none()
        if not booking:
            raise NotFoundException("Booking", booking_id)

        if booking.booking_status != "completed" or booking.completion_status != "customer_accepted":
            raise BusinessRuleViolationException(
                "Booking must be completed and accepted by the customer before releasing payout."
            )

        ledger = list(
            (
                await db.execute(
                    select(PaymentLedgerEntry)
                    .where(PaymentLedgerEntry.booking_id == booking.id)
                    .order_by(PaymentLedgerEntry.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        totals = _summarize_ledger_totals(ledger)
        hold_minor = totals["payout_hold_minor"]
        if hold_minor <= 0:
            raise BusinessRuleViolationException(
                "No pending payout hold remains to release for this booking."
            )

        gateway_payout_id: str | None = None
        if settings.PAYOUT_PROVIDER == "razorpayx":
            if not req.fund_account_id:
                raise BusinessRuleViolationException(
                    "fund_account_id is required when PAYOUT_PROVIDER=razorpayx."
                )
            gateway_payout_id = await PaymentService._create_razorpayx_payout(
                fund_account_id=req.fund_account_id,
                amount_minor=hold_minor,
                currency_code=booking.currency_code,
                reference_id=req.reference_id,
                mode=req.payout_mode or "IMPS",
                booking_id=booking.id,
            )

        ref_note = (
            f"Payout released (ref={req.reference_id}"
            + (f", gateway={gateway_payout_id}" if gateway_payout_id else "")
            + ")"
            + (f" — {req.notes}" if req.notes else "")
        )
        db.add(
            PaymentLedgerEntry(
                booking_id=booking.id,
                entry_type="payout_hold",
                direction="debit",
                amount_minor=hold_minor,
                currency_code=booking.currency_code,
                notes=ref_note,
            )
        )
        db.add(
            PaymentLedgerEntry(
                booking_id=booking.id,
                entry_type="payout_released",
                direction="credit",
                amount_minor=hold_minor,
                currency_code=booking.currency_code,
                notes=ref_note,
            )
        )
        db.add(
            AuditLog(
                actor_user_id=admin_user.id,
                action="payout_released",
                resource_type="booking",
                resource_id=booking.id,
                metadata_payload={
                    "booking_id": str(booking.id),
                    "amount_minor": hold_minor,
                    "reference_id": req.reference_id,
                    "gateway_payout_id": gateway_payout_id,
                    "payout_provider": settings.PAYOUT_PROVIDER,
                    "notes": req.notes,
                },
            )
        )
        await db.flush()

        prof = await db.get(ProfessionalProfile, booking.professional_id)
        if prof:
            pro_owner = await db.get(User, prof.owner_user_id)
            if pro_owner and pro_owner.email:
                pro_email = pro_owner.email
                amt_inr = hold_minor / 100
                ref_copy = req.reference_id

                async def _notify_payout() -> None:
                    with contextlib.suppress(Exception):
                        await send_email_notification(
                            recipient=pro_email,
                            subject="MaanCamera Payout Released",
                            body=f"Payout of INR {amt_inr:,.2f} has been released (ref: {ref_copy}).",
                            event_type="payout_released",
                        )

                register_after_commit(db, _notify_payout)

        updated_summary = {
            **totals,
            "payout_hold_minor": 0,
            "payout_released_minor": totals["payout_released_minor"] + hold_minor,
        }
        return {
            "booking_id": str(booking.id),
            "released_amount_minor": hold_minor,
            "currency_code": booking.currency_code,
            "reference_id": req.reference_id,
            "gateway_payout_id": gateway_payout_id,
            "notes": req.notes,
            "ledger_summary": updated_summary,
        }

    @staticmethod
    async def get_booking_invoice(
        db: AsyncSession, booking_id: uuid.UUID, current_user: User
    ) -> dict[str, Any]:
        """Generate participant-scoped GST commission and settlement breakdown for a booking."""
        booking = await BookingService.get_booking_by_id(db, booking_id, current_user)
        customer = await db.get(User, booking.customer_id)
        prof = await db.get(ProfessionalProfile, booking.professional_id)
        ledger = list(
            (
                await db.execute(
                    select(PaymentLedgerEntry)
                    .where(PaymentLedgerEntry.booking_id == booking.id)
                    .order_by(PaymentLedgerEntry.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        totals = _summarize_ledger_totals(ledger)
        commission_minor = totals["platform_commission_minor"]
        gst_total_minor = (commission_minor * 18) // 118
        cgst_minor = gst_total_minor // 2
        sgst_minor = gst_total_minor - cgst_minor
        taxable_minor = commission_minor - gst_total_minor

        issued_ts = booking.created_at or datetime.now(UTC)
        return {
            "invoice_number": f"MC-INV-{issued_ts.strftime('%Y%m')}-{str(booking.id)[:8].upper()}",
            "issued_at": datetime.now(UTC).isoformat(),
            "booking_id": str(booking.id),
            "booking_status": booking.booking_status,
            "completion_status": booking.completion_status,
            "shoot_date": booking.shoot_date.isoformat(),
            "currency_code": booking.currency_code,
            "customer_name": customer.full_name if customer else "Customer",
            "professional_name": prof.display_name if prof else "Professional",
            "agreed_amount_minor": booking.agreed_amount_minor,
            "gross_captured_minor": totals["gross_captured_minor"],
            "total_refunded_minor": totals["total_refunded_minor"],
            "net_collected_minor": totals["net_collected_minor"],
            "commission_bps": settings.PLATFORM_COMMISSION_BPS,
            "platform_commission_minor": commission_minor,
            "commission_reversed_minor": totals["commission_reversed_minor"],
            "gst_mode": "inclusive_18_pct",
            "gst_rate_bps": 1800,
            "commission_taxable_minor": taxable_minor,
            "cgst_minor": cgst_minor,
            "sgst_minor": sgst_minor,
            "gst_total_minor": gst_total_minor,
            "payout_hold_minor": totals["payout_hold_minor"],
            "payout_released_minor": totals["payout_released_minor"],
        }

    @staticmethod
    async def capture_mock_payment_dev_only(
        db: AsyncSession, payment_id: uuid.UUID, current_user: User
    ) -> Payment:
        """Complete a mock payment in non-production environments without exposing SECRET_KEY to clients."""
        if settings.ENVIRONMENT == "production":
            raise ForbiddenException("Dev mock payment capture is disabled in production.")

        booking, payment = await _lock_booking_then_payment(db, payment_id)
        if payment.provider != "mock":
            raise BusinessRuleViolationException("Mock capture endpoint only supports mock provider orders.")

        if current_user.role != "admin" and booking.customer_id != current_user.id:
            raise ForbiddenException("You do not have permission to capture this payment.")

        if payment.payment_status == "captured":
            return payment

        sim_pay_id = f"pay_mock_{uuid.uuid4().hex[:12]}"
        sig = compute_mock_signature(payment.provider_order_id or "", sim_pay_id)
        PaymentService._apply_captured_payment(
            db=db,
            booking=booking,
            payment=payment,
            provider_payment_id=sim_pay_id,
            signature=sig,
        )
        await db.flush()
        return payment

    @staticmethod
    async def confirm_bank_transfer(
        db: AsyncSession, payment_id: uuid.UUID, admin_user: User, reference_id: str
    ) -> Payment:
        """Admin-only confirmation for bank_transfer payment orders with full ledger & audit trail."""
        if admin_user.role != "admin":
            raise ForbiddenException("Only platform administrators may confirm bank transfers.")

        booking, payment = await _lock_booking_then_payment(db, payment_id)
        if payment.provider != "bank_transfer":
            raise BusinessRuleViolationException("Manual confirmation is only supported for bank_transfer orders.")
        if payment.payment_status == "captured":
            return payment

        PaymentService._apply_captured_payment(
            db=db,
            booking=booking,
            payment=payment,
            provider_payment_id=reference_id.strip(),
            signature=f"bank_ref:{reference_id.strip()}",
        )
        db.add(
            AuditLog(
                actor_user_id=admin_user.id,
                action="bank_transfer_confirmed",
                resource_type="payment",
                resource_id=payment.id,
                metadata_payload={"booking_id": str(booking.id), "reference_id": reference_id.strip()},
            )
        )
        await db.flush()
        return payment

    @staticmethod
    async def _fetch_razorpay_order_payments(order_id: str) -> list[dict[str, Any]]:
        if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
            raise BusinessRuleViolationException("Razorpay API credentials are not configured.")
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"https://api.razorpay.com/v1/orders/{order_id}/payments",
                auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET),
            )
            if resp.status_code != 200:
                raise BusinessRuleViolationException(
                    f"Razorpay order payments lookup failed ({resp.status_code})."
                )
            data = dict(resp.json())
            items = data.get("items") or []
            return [dict(item) for item in items]

    @staticmethod
    async def reconcile_pending_payments(
        db: AsyncSession,
        *,
        admin_user: User | None = None,
        older_than_minutes: int = 15,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Reconcile stale pending Razorpay orders against Razorpay Orders/Payments API."""
        await apply_rls_context(db, role="system")
        cutoff = datetime.now(UTC) - timedelta(minutes=max(0, older_than_minutes))
        stmt = (
            select(Payment)
            .where(
                Payment.provider == "razorpay",
                Payment.payment_status == "pending",
                Payment.provider_order_id.is_not(None),
                Payment.created_at <= cutoff,
            )
            .order_by(Payment.created_at.asc())
            .limit(limit)
        )
        pending = list((await db.execute(stmt)).scalars().all())
        checked = 0
        reconciled_captured = 0
        reconciled_failed = 0
        details: list[dict[str, Any]] = []

        for item in pending:
            checked += 1
            order_id = item.provider_order_id or ""
            try:
                gw_payments = await PaymentService._fetch_razorpay_order_payments(order_id)
            except Exception as exc:
                details.append({"payment_id": str(item.id), "status": "lookup_error", "error": str(exc)})
                continue

            captured_entity = next(
                (
                    gp
                    for gp in gw_payments
                    if gp.get("status") == "captured"
                    and gp.get("amount") == item.amount_minor
                    and str(gp.get("currency", "")).upper() == item.currency_code.upper()
                ),
                None,
            )
            try:
                async with db.begin_nested():
                    if captured_entity:
                        locked_booking, locked_pay = await _lock_booking_then_payment(db, item.id)
                        if locked_pay.payment_status == "pending":
                            PaymentService._apply_captured_payment(
                                db=db,
                                booking=locked_booking,
                                payment=locked_pay,
                                provider_payment_id=str(captured_entity.get("id") or ""),
                                signature="reconciled_api",
                                allow_overcapture_audit=True,
                            )
                            db.add(
                                AuditLog(
                                    actor_user_id=admin_user.id if admin_user else None,
                                    action="payment_reconciled",
                                    resource_type="payment",
                                    resource_id=locked_pay.id,
                                    metadata_payload={
                                        "provider_order_id": order_id,
                                        "provider_payment_id": captured_entity.get("id"),
                                        "new_status": "captured",
                                    },
                                )
                            )
                            reconciled_captured += 1
                            details.append({"payment_id": str(item.id), "status": "captured"})
                    elif gw_payments and all(gp.get("status") == "failed" for gp in gw_payments):
                        _, locked_pay = await _lock_booking_then_payment(db, item.id)
                        if locked_pay.payment_status == "pending":
                            locked_pay.payment_status = "failed"
                            db.add(
                                AuditLog(
                                    actor_user_id=admin_user.id if admin_user else None,
                                    action="payment_reconciled",
                                    resource_type="payment",
                                    resource_id=locked_pay.id,
                                    metadata_payload={"provider_order_id": order_id, "new_status": "failed"},
                                )
                            )
                            reconciled_failed += 1
                            details.append({"payment_id": str(item.id), "status": "failed"})
            except Exception as exc:
                details.append({"payment_id": str(item.id), "status": "reconcile_error", "error": str(exc)})

        await db.flush()
        return {
            "checked": checked,
            "reconciled_captured": reconciled_captured,
            "reconciled_failed": reconciled_failed,
            "details": details,
        }
