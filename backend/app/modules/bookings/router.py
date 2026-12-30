"""Booking HTTP endpoints."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.pagination import PageParams, page_params, split_page
from app.core.responses import success_response
from app.modules.bookings.schemas import (
    BookingCancelRequest,
    BookingStatusUpdate,
)
from app.modules.bookings.service import BookingService
from app.modules.identity.models import User
from app.modules.identity.router import get_current_user

router = APIRouter(prefix="", tags=["Bookings"])


@router.get("/bookings/me")
async def get_my_bookings(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    page: PageParams = Depends(page_params),
):
    rows = await BookingService.list_user_bookings(
        db, current_user, offset=page.offset, limit=page.fetch_limit
    )
    bookings, meta = split_page(rows, page)
    serialized = await BookingService.serialize_bookings(db, bookings)
    return success_response(data=[b.model_dump(mode="json") for b in serialized], meta=meta)


@router.get("/bookings/{id}")
async def get_booking(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    booking = await BookingService.get_booking_by_id(db, id, current_user)
    serialized = await BookingService.serialize_bookings(db, [booking])
    return success_response(data=serialized[0].model_dump(mode="json"))


@router.patch("/bookings/{id}/status")
async def update_booking_status(
    id: uuid.UUID,
    req: BookingStatusUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    booking = await BookingService.update_status(db, id, req.booking_status, current_user)
    serialized = await BookingService.serialize_bookings(db, [booking])
    return success_response(data=serialized[0].model_dump(mode="json"))


@router.post("/bookings/{id}/deliver")
async def deliver_booking(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    booking = await BookingService.deliver_booking(db, id, current_user)
    serialized = await BookingService.serialize_bookings(db, [booking])
    return success_response(data=serialized[0].model_dump(mode="json"))


@router.post("/bookings/{id}/complete")
async def complete_booking(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    booking = await BookingService.complete_booking(db, id, current_user)
    serialized = await BookingService.serialize_bookings(db, [booking])
    return success_response(data=serialized[0].model_dump(mode="json"))


@router.post("/bookings/{id}/cancel")
async def cancel_booking(
    id: uuid.UUID,
    req: BookingCancelRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    booking = await BookingService.cancel_booking(db, id, req.cancellation_reason, current_user)
    serialized = await BookingService.serialize_bookings(db, [booking])
    return success_response(data=serialized[0].model_dump(mode="json"))
