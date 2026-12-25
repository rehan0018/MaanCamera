"""Payment, refund, ledger, and fail-closed webhook HTTP endpoints."""

import uuid

from fastapi import APIRouter, Depends, Header, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import commit_and_dispatch, get_db
from app.core.exceptions import BusinessRuleViolationException
from app.core.permissions import require_admin
from app.core.rate_limit import get_user_or_ip_key, limiter
from app.core.responses import success_response
from app.modules.identity.models import User
from app.modules.identity.router import get_current_user
from app.modules.payments.schemas import (
    BankTransferConfirmRequest,
    CreatePaymentOrderRequest,
    PaymentResponse,
    PayoutReleaseRequest,
    RefundRequest,
    RefundResponse,
    VerifyPaymentRequest,
)
from app.modules.payments.service import PaymentService

router = APIRouter(prefix="", tags=["Payments"])


@router.post("/payments/create-order", status_code=status.HTTP_201_CREATED)
@limiter.limit("20/hour", key_func=get_user_or_ip_key)
async def create_payment_order(
    request: Request,
    req: CreatePaymentOrderRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    order = await PaymentService.create_order(
        db, current_user, req, idempotency_key=idempotency_key
    )
    await commit_and_dispatch(db)
    return success_response(data=order.model_dump(mode="json"), status_code=status.HTTP_201_CREATED)


@router.post("/payments/verify")
async def verify_payment(
    req: VerifyPaymentRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    payment = await PaymentService.verify_payment(db, current_user, req)
    await commit_and_dispatch(db)
    return success_response(data=PaymentResponse.model_validate(payment).model_dump(mode="json"))


@router.post("/payments/{payment_id}/refund", status_code=status.HTTP_201_CREATED)
async def refund_payment(
    payment_id: uuid.UUID,
    req: RefundRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    refund = await PaymentService.create_refund(
        db, payment_id, current_user, req, idempotency_key=idempotency_key
    )
    await commit_and_dispatch(db)
    return success_response(
        data=RefundResponse.model_validate(refund).model_dump(mode="json"),
        status_code=status.HTTP_201_CREATED,
    )


@router.get("/payments/bookings/{booking_id}")
async def get_booking_payments(
    booking_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    summary = await PaymentService.get_booking_payment_summary(db, booking_id, current_user)
    return success_response(data=summary)


@router.get("/payments/bookings/{booking_id}/invoice")
async def get_booking_invoice(
    booking_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    invoice = await PaymentService.get_booking_invoice(db, booking_id, current_user)
    return success_response(data=invoice)


@router.post("/payments/bookings/{booking_id}/release-payout")
async def release_booking_payout(
    booking_id: uuid.UUID,
    req: PayoutReleaseRequest,
    admin_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    released = await PaymentService.release_payout(db, booking_id, admin_user, req)
    await commit_and_dispatch(db)
    return success_response(data=released)


@router.post("/payments/webhooks/{provider}")
async def payment_webhook(
    provider: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    body_bytes = await request.body()
    try:
        body_str = body_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BusinessRuleViolationException("Webhook payload must be valid UTF-8 JSON.") from exc

    signature = request.headers.get("X-Razorpay-Signature") or request.headers.get("X-Mock-Signature")

    await PaymentService.process_webhook(
        db, provider, None, body_str, signature=signature
    )
    await commit_and_dispatch(db)
    return {"status": "ok"}


@router.post("/payments/{payment_id}/mock-capture")
async def mock_capture_payment(
    payment_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    payment = await PaymentService.capture_mock_payment_dev_only(db, payment_id, current_user)
    await commit_and_dispatch(db)
    return success_response(data=PaymentResponse.model_validate(payment).model_dump(mode="json"))


@router.post("/payments/{payment_id}/admin-confirm")
async def admin_confirm_bank_transfer(
    payment_id: uuid.UUID,
    req: BankTransferConfirmRequest,
    admin_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    payment = await PaymentService.confirm_bank_transfer(db, payment_id, admin_user, req.reference_id)
    await commit_and_dispatch(db)
    return success_response(data=PaymentResponse.model_validate(payment).model_dump(mode="json"))


@router.post("/payments/admin/reconcile")
async def reconcile_payments(
    older_than_minutes: int = Query(15, ge=0, le=10080),
    limit: int = Query(50, ge=1, le=200),
    admin_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    summary = await PaymentService.reconcile_pending_payments(
        db,
        admin_user=admin_user,
        older_than_minutes=older_than_minutes,
        limit=limit,
    )
    await commit_and_dispatch(db)
    return success_response(data=summary)
