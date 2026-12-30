"""Enquiry service handling creation and multi-recipient distribution."""

import contextlib
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import register_after_commit
from app.core.exceptions import (
    BusinessRuleViolationException,
    ForbiddenException,
    NotFoundException,
)
from app.integrations.notifications.mailer import send_email_notification
from app.modules.enquiries.models import Enquiry, EnquiryRecipient
from app.modules.enquiries.schemas import EnquiryCreateRequest, EnquiryResponse
from app.modules.identity.models import User
from app.modules.professionals.models import Category, ProfessionalProfile
from app.modules.quotations.models import Quotation

DUPLICATE_ENQUIRY_WINDOW_MINUTES = 2


class EnquiryService:
    @staticmethod
    async def create_enquiry(db: AsyncSession, customer_id: uuid.UUID, req: EnquiryCreateRequest) -> Enquiry:
        unique_prof_ids = list(dict.fromkeys(req.professional_ids))
        if (
            req.budget_min_minor is not None
            and req.budget_max_minor is not None
            and req.budget_min_minor > req.budget_max_minor
        ):
            raise BusinessRuleViolationException("budget_min_minor cannot exceed budget_max_minor.")

        category = await db.get(Category, req.category_id)
        if not category or not category.is_active:
            raise NotFoundException("Category", req.category_id)

        found_profs = set(
            (
                await db.execute(
                    select(ProfessionalProfile.id).where(ProfessionalProfile.id.in_(unique_prof_ids))
                )
            )
            .scalars()
            .all()
        )
        for pid in unique_prof_ids:
            if pid not in found_profs:
                raise NotFoundException("ProfessionalProfile", pid)

        # Double-click / retry guard: an identical enquiry from the same customer in the last two
        # minutes is the same submission, so return it instead of notifying studios a second time.
        recent_cutoff = datetime.now(UTC) - timedelta(minutes=DUPLICATE_ENQUIRY_WINDOW_MINUTES)
        duplicate_id = (
            await db.execute(
                select(Enquiry.id)
                .where(
                    Enquiry.customer_id == customer_id,
                    Enquiry.category_id == req.category_id,
                    Enquiry.title == req.title,
                    Enquiry.description == req.description,
                    Enquiry.shoot_date == req.shoot_date,
                    Enquiry.created_at >= recent_cutoff,
                )
                .order_by(desc(Enquiry.created_at))
                .limit(1)
            )
        ).scalar_one_or_none()
        if duplicate_id is not None:
            return await EnquiryService.get_enquiry_by_id(db, duplicate_id)

        enquiry = Enquiry(
            customer_id=customer_id,
            category_id=req.category_id,
            title=req.title,
            description=req.description,
            shoot_date=req.shoot_date,
            duration_days=req.duration_days,
            location=req.location,
            city=req.city,
            budget_min_minor=req.budget_min_minor,
            budget_max_minor=req.budget_max_minor,
            currency_code=req.currency_code,
            status="open",
        )
        db.add(enquiry)
        await db.flush()

        for prof_id in unique_prof_ids:
            recipient = EnquiryRecipient(
                enquiry_id=enquiry.id,
                professional_id=prof_id,
                recipient_status="sent",
            )
            db.add(recipient)

        await db.flush()
        loaded = await EnquiryService.get_enquiry_by_id(db, enquiry.id)

        owner_emails_raw = list(
            (
                await db.execute(
                    select(User.email)
                    .join(ProfessionalProfile, ProfessionalProfile.owner_user_id == User.id)
                    .where(ProfessionalProfile.id.in_(unique_prof_ids), User.email.is_not(None))
                )
            )
            .scalars()
            .all()
        )
        owner_emails = [email for email in owner_emails_raw if email]
        enquiry_title = loaded.title
        enquiry_city = loaded.city

        async def _notify_recipients() -> None:
            for email in owner_emails:
                with contextlib.suppress(Exception):
                    await send_email_notification(
                        recipient=email,
                        subject=f"New MaanCamera Enquiry: {enquiry_title}",
                        body=f"You received a new shoot enquiry '{enquiry_title}' in {enquiry_city}. Log in to review and send a quotation.",
                        event_type="enquiry_received",
                    )

        if owner_emails:
            register_after_commit(db, _notify_recipients)

        return loaded

    @staticmethod
    async def get_enquiry_by_id(
        db: AsyncSession, enquiry_id: uuid.UUID, current_user: User | None = None
    ) -> Enquiry:
        stmt = (
            select(Enquiry)
            .options(selectinload(Enquiry.recipients))
            .where(Enquiry.id == enquiry_id)
        )
        res = await db.execute(stmt)
        enquiry = res.scalar_one_or_none()
        if not enquiry:
            raise NotFoundException("Enquiry", enquiry_id)

        # IDOR protection: only customer who created it, a recipient professional, or admin
        if current_user and current_user.role != "admin" and enquiry.customer_id != current_user.id:
            # Check if user owns a recipient profile
            prof_stmt = select(ProfessionalProfile.id).where(
                ProfessionalProfile.owner_user_id == current_user.id
            )
            prof_res = await db.execute(prof_stmt)
            user_prof_ids = set(prof_res.scalars().all())
            recipient_prof_ids = {r.professional_id for r in (enquiry.recipients or [])}
            if not (user_prof_ids & recipient_prof_ids):
                raise ForbiddenException("You do not have permission to view this enquiry.")

        return enquiry

    @staticmethod
    async def list_customer_enquiries(
        db: AsyncSession, customer_id: uuid.UUID, *, offset: int = 0, limit: int | None = None
    ) -> list[Enquiry]:
        stmt = (
            select(Enquiry)
            .options(selectinload(Enquiry.recipients))
            .where(Enquiry.customer_id == customer_id)
            .order_by(desc(Enquiry.created_at))
        )
        if limit is not None:
            stmt = stmt.offset(offset).limit(limit)
        res = await db.execute(stmt)
        return list(res.scalars().all())

    @staticmethod
    async def list_professional_enquiries(
        db: AsyncSession, user_id: uuid.UUID, *, offset: int = 0, limit: int | None = None
    ) -> list[Enquiry]:
        prof_stmt = select(ProfessionalProfile.id).where(ProfessionalProfile.owner_user_id == user_id)
        prof_res = await db.execute(prof_stmt)
        prof_ids = list(prof_res.scalars().all())
        if not prof_ids:
            return []

        stmt = (
            select(Enquiry)
            .options(selectinload(Enquiry.recipients))
            .join(EnquiryRecipient, EnquiryRecipient.enquiry_id == Enquiry.id)
            .where(EnquiryRecipient.professional_id.in_(prof_ids))
            .order_by(desc(Enquiry.created_at))
        )
        if limit is not None:
            stmt = stmt.offset(offset).limit(limit)
        res = await db.execute(stmt)
        return list(res.scalars().all())

    @staticmethod
    async def serialize_enquiries(
        db: AsyncSession,
        enquiries: list[Enquiry],
        current_user: User | None = None,
    ) -> list[EnquiryResponse]:
        if not enquiries:
            return []
        cat_ids = {e.category_id for e in enquiries}
        cust_ids = {e.customer_id for e in enquiries}
        enq_ids = [e.id for e in enquiries]

        cats = dict(
            (await db.execute(select(Category.id, Category.name).where(Category.id.in_(cat_ids)))).all()
        )
        customers = dict(
            (await db.execute(select(User.id, User.full_name).where(User.id.in_(cust_ids)))).all()
        )
        quote_counts = dict(
            (
                await db.execute(
                    select(Quotation.enquiry_id, func.count(Quotation.id))
                    .where(Quotation.enquiry_id.in_(enq_ids), Quotation.status != "revised")
                    .group_by(Quotation.enquiry_id)
                )
            ).all()
        )

        viewer_prof_ids: set[uuid.UUID] | None = None
        if current_user and current_user.role == "professional":
            viewer_prof_ids = set(
                (
                    await db.execute(
                        select(ProfessionalProfile.id).where(
                            ProfessionalProfile.owner_user_id == current_user.id
                        )
                    )
                )
                .scalars()
                .all()
            )

        result: list[EnquiryResponse] = []
        for e in enquiries:
            dto = EnquiryResponse.model_validate(e)
            if viewer_prof_ids is not None:
                dto.recipients = [r for r in (dto.recipients or []) if r.professional_id in viewer_prof_ids]
            dto.category_name = cats.get(e.category_id)
            dto.customer_name = customers.get(e.customer_id)
            dto.quotations_count = int(quote_counts.get(e.id, 0))
            result.append(dto)
        return result
