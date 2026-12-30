"""Enquiry HTTP endpoints."""

import uuid

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.pagination import PageParams, page_params, split_page
from app.core.rate_limit import get_user_or_ip_key, limiter
from app.core.responses import success_response
from app.modules.enquiries.schemas import EnquiryCreateRequest
from app.modules.enquiries.service import EnquiryService
from app.modules.identity.models import User
from app.modules.identity.router import get_current_user

router = APIRouter(prefix="", tags=["Enquiries"])


@router.post("/enquiries", status_code=status.HTTP_201_CREATED)
@limiter.limit("10/hour", key_func=get_user_or_ip_key)
async def create_enquiry(
    request: Request,
    req: EnquiryCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    enquiry = await EnquiryService.create_enquiry(db, current_user.id, req)
    serialized = await EnquiryService.serialize_enquiries(db, [enquiry], current_user=current_user)
    return success_response(
        data=serialized[0].model_dump(mode="json"),
        status_code=status.HTTP_201_CREATED,
    )


@router.get("/enquiries/me")
async def get_my_enquiries(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    page: PageParams = Depends(page_params),
):
    if current_user.role == "professional":
        rows = await EnquiryService.list_professional_enquiries(
            db, current_user.id, offset=page.offset, limit=page.fetch_limit
        )
    else:
        rows = await EnquiryService.list_customer_enquiries(
            db, current_user.id, offset=page.offset, limit=page.fetch_limit
        )
    enquiries, meta = split_page(rows, page)
    serialized = await EnquiryService.serialize_enquiries(db, enquiries, current_user=current_user)
    return success_response(data=[e.model_dump(mode="json") for e in serialized], meta=meta)


@router.get("/enquiries/{id}")
async def get_enquiry(
    id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    enquiry = await EnquiryService.get_enquiry_by_id(db, id, current_user)
    serialized = await EnquiryService.serialize_enquiries(db, [enquiry], current_user=current_user)
    return success_response(data=serialized[0].model_dump(mode="json"))
