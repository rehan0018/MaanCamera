"""Service layer for professional profile retrieval, creation, updates, and services."""

import re
import uuid
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import system_rls_scope
from app.core.exceptions import (
    BusinessRuleViolationException,
    ConflictException,
    ForbiddenException,
    NotFoundException,
)
from app.modules.bookings.models import Booking
from app.modules.identity.models import User
from app.modules.platform.models import VerificationRequest
from app.modules.portfolios.models import Portfolio
from app.modules.professionals.models import (
    AvailabilityBlock,
    Category,
    Equipment,
    ProfessionalProfile,
    ProfessionalSkill,
    Service,
    ServicePackage,
)
from app.modules.professionals.schemas import (
    AvailabilityBlockCreateRequest,
    EquipmentCreateRequest,
    ProfileCreateRequest,
    ProfileUpdateRequest,
    ServiceCreateRequest,
    ServicePackageCreateRequest,
    ServiceUpdateRequest,
    SkillCreateRequest,
    VerificationSubmitRequest,
)


async def _require_owned_profile(
    db: AsyncSession, current_user: User, message: str
) -> ProfessionalProfile:
    profile = await ProfessionalService.get_by_user_id(db, current_user.id)
    if not profile:
        raise ForbiddenException(message)
    return profile


async def _sync_profile_onboarding(db: AsyncSession, profile: ProfessionalProfile) -> None:
    active_count = int(
        (
            await db.execute(
                select(func.count(Service.id)).where(
                    Service.professional_id == profile.id,
                    Service.is_active.is_(True),
                )
            )
        ).scalar_one()
    )
    if active_count > 0:
        profile.onboarding_completed = True
        if profile.profile_visibility == "private":
            profile.profile_visibility = "public"
    else:
        profile.onboarding_completed = False
        if profile.profile_visibility == "public":
            profile.profile_visibility = "private"


class ProfessionalService:
    @staticmethod
    async def get_by_id_or_slug(
        db: AsyncSession,
        identifier: str,
        current_user: User | None = None,
    ) -> ProfessionalProfile:
        stmt = (
            select(ProfessionalProfile)
            .options(
                selectinload(ProfessionalProfile.skills),
                selectinload(ProfessionalProfile.equipment_list),
                selectinload(ProfessionalProfile.services).selectinload(Service.packages),
            )
        )
        try:
            val_uuid = uuid.UUID(identifier)
            stmt = stmt.where(ProfessionalProfile.id == val_uuid)
        except ValueError:
            stmt = stmt.where(ProfessionalProfile.slug == identifier)

        res = await db.execute(stmt)
        prof = res.scalar_one_or_none()
        if not prof:
            raise NotFoundException("ProfessionalProfile", identifier)
        if prof.profile_visibility == "private" and (
            not current_user or (current_user.role != "admin" and prof.owner_user_id != current_user.id)
        ):
            raise ForbiddenException("This professional profile is currently private.")
        return prof

    @staticmethod
    async def get_by_user_id(db: AsyncSession, user_id: uuid.UUID) -> ProfessionalProfile | None:
        stmt = (
            select(ProfessionalProfile)
            .options(
                selectinload(ProfessionalProfile.skills),
                selectinload(ProfessionalProfile.equipment_list),
                selectinload(ProfessionalProfile.services).selectinload(Service.packages),
            )
            .where(ProfessionalProfile.owner_user_id == user_id)
        )
        res = await db.execute(stmt)
        return res.scalar_one_or_none()

    @staticmethod
    async def get_categories(db: AsyncSession) -> list[Category]:
        stmt = select(Category).where(Category.is_active.is_(True)).order_by(Category.display_order.asc())
        res = await db.execute(stmt)
        return list(res.scalars().all())

    @staticmethod
    async def create_profile(
        db: AsyncSession, user_id: uuid.UUID, req: ProfileCreateRequest
    ) -> ProfessionalProfile:
        existing = await ProfessionalService.get_by_user_id(db, user_id)
        if existing:
            raise ConflictException("A professional profile already exists for this user.")

        slug_base = re.sub(r"[^a-z0-9]+", "-", req.display_name.lower()).strip("-") or "professional"
        unique_slug = f"{slug_base}-{uuid.uuid4().hex[:6]}"
        profile = ProfessionalProfile(
            owner_user_id=user_id,
            display_name=req.display_name,
            slug=unique_slug,
            headline=req.headline,
            biography=req.biography,
            professional_type=req.professional_type,
            years_experience=req.years_experience,
            base_city=req.base_city,
            state=req.state,
            service_radius_km=req.service_radius_km,
            travel_available=req.travel_available,
            profile_visibility="private",
            onboarding_completed=False,
        )
        db.add(profile)
        await db.flush()
        db.add(
            Portfolio(
                professional_id=profile.id,
                title="Featured Portfolio",
                visibility="public",
            )
        )
        await db.flush()
        return await ProfessionalService.get_by_id_or_slug(
            db, str(profile.id), current_user=await db.get(User, user_id)
        )

    @staticmethod
    async def update_profile(
        db: AsyncSession,
        profile_id: uuid.UUID,
        current_user: User,
        req: ProfileUpdateRequest,
    ) -> ProfessionalProfile:
        stmt = select(ProfessionalProfile).where(ProfessionalProfile.id == profile_id)
        res = await db.execute(stmt)
        profile = res.scalar_one_or_none()
        if not profile:
            raise NotFoundException("ProfessionalProfile", profile_id)

        if current_user.role != "admin" and profile.owner_user_id != current_user.id:
            raise ForbiddenException("You do not have permission to update this professional profile.")

        updates = req.model_dump(exclude_unset=True)
        if updates.get("profile_visibility") == "public" and not profile.onboarding_completed:
            raise BusinessRuleViolationException(
                "Add at least one active service before making your profile public."
            )
        for field, value in updates.items():
            setattr(profile, field, value)

        await db.flush()
        return await ProfessionalService.get_by_id_or_slug(db, str(profile.id), current_user=current_user)

    @staticmethod
    async def delete_profile(
        db: AsyncSession,
        profile_id: uuid.UUID,
        current_user: User,
    ) -> bool:
        stmt = select(ProfessionalProfile).where(ProfessionalProfile.id == profile_id)
        res = await db.execute(stmt)
        profile = res.scalar_one_or_none()
        if not profile:
            raise NotFoundException("ProfessionalProfile", profile_id)

        if current_user.role != "admin" and profile.owner_user_id != current_user.id:
            raise ForbiddenException("You do not have permission to delete this professional profile.")

        await db.delete(profile)
        await db.flush()
        return True

    @staticmethod
    async def create_service(
        db: AsyncSession,
        current_user: User,
        req: ServiceCreateRequest,
    ) -> Service:
        profile = await _require_owned_profile(
            db, current_user, "You must create a professional profile before adding services."
        )

        cat = await db.get(Category, req.category_id)
        if not cat:
            raise NotFoundException("Category", req.category_id)

        service = Service(
            professional_id=profile.id,
            category_id=req.category_id,
            name=req.name,
            description=req.description,
            pricing_type=req.pricing_type,
            starting_price_minor=req.starting_price_minor,
            currency_code=req.currency_code,
            is_active=True,
        )
        db.add(service)
        await db.flush()
        await _sync_profile_onboarding(db, profile)
        await db.flush()
        stmt = select(Service).options(selectinload(Service.packages)).where(Service.id == service.id)
        return (await db.execute(stmt)).scalar_one()

    @staticmethod
    async def update_service(
        db: AsyncSession,
        current_user: User,
        service_id: uuid.UUID,
        req: ServiceUpdateRequest,
    ) -> Service:
        profile = await _require_owned_profile(
            db, current_user, "You must have a professional profile to modify services."
        )
        stmt = select(Service).options(selectinload(Service.packages)).where(Service.id == service_id)
        service = (await db.execute(stmt)).scalar_one_or_none()
        if not service:
            raise NotFoundException("Service", service_id)
        if service.professional_id != profile.id:
            raise ForbiddenException("You do not have permission to update this service.")

        updates = req.model_dump(exclude_unset=True)
        if "category_id" in updates and not await db.get(Category, updates["category_id"]):
            raise NotFoundException("Category", updates["category_id"])
        for field, value in updates.items():
            setattr(service, field, value)

        await db.flush()
        await _sync_profile_onboarding(db, profile)
        await db.flush()
        return service

    @staticmethod
    async def delete_service(
        db: AsyncSession,
        current_user: User,
        service_id: uuid.UUID,
    ) -> None:
        profile = await _require_owned_profile(
            db, current_user, "You must have a professional profile to delete services."
        )
        service = await db.get(Service, service_id)
        if not service:
            raise NotFoundException("Service", service_id)
        if service.professional_id != profile.id:
            raise ForbiddenException("You do not have permission to delete this service.")
        await db.delete(service)
        await db.flush()
        await _sync_profile_onboarding(db, profile)
        await db.flush()

    @staticmethod
    async def create_service_package(
        db: AsyncSession,
        current_user: User,
        service_id: uuid.UUID,
        req: ServicePackageCreateRequest,
    ) -> ServicePackage:
        profile = await _require_owned_profile(
            db, current_user, "You must have a professional profile to manage packages."
        )
        service = await db.get(Service, service_id)
        if not service:
            raise NotFoundException("Service", service_id)
        if service.professional_id != profile.id:
            raise ForbiddenException("You do not have permission to add packages to this service.")
        package = ServicePackage(
            service_id=service.id,
            package_name=req.package_name,
            description=req.description,
            price_minor=req.price_minor,
            currency_code=req.currency_code,
            estimated_duration=req.estimated_duration,
            deliverables=req.deliverables,
            terms=req.terms,
            is_popular=req.is_popular,
        )
        db.add(package)
        await db.flush()
        return package

    @staticmethod
    async def delete_service_package(
        db: AsyncSession,
        current_user: User,
        service_id: uuid.UUID,
        package_id: uuid.UUID,
    ) -> None:
        profile = await _require_owned_profile(
            db, current_user, "You must have a professional profile to manage packages."
        )
        service = await db.get(Service, service_id)
        if not service:
            raise NotFoundException("Service", service_id)
        if service.professional_id != profile.id:
            raise ForbiddenException("You do not have permission to delete packages from this service.")
        package = await db.get(ServicePackage, package_id)
        if not package or package.service_id != service.id:
            raise NotFoundException("ServicePackage", package_id)
        await db.delete(package)
        await db.flush()

    @staticmethod
    async def add_skill(
        db: AsyncSession,
        current_user: User,
        req: SkillCreateRequest,
    ) -> ProfessionalSkill:
        profile = await _require_owned_profile(
            db, current_user, "You must create a professional profile before adding skills."
        )
        if not await db.get(Category, req.category_id):
            raise NotFoundException("Category", req.category_id)
        clean_name = req.skill_name.strip()
        dup = (
            await db.execute(
                select(ProfessionalSkill).where(
                    ProfessionalSkill.professional_id == profile.id,
                    ProfessionalSkill.category_id == req.category_id,
                    func.lower(ProfessionalSkill.skill_name) == clean_name.lower(),
                )
            )
        ).scalar_one_or_none()
        if dup:
            raise ConflictException("This skill already exists under the selected category.")
        skill = ProfessionalSkill(
            professional_id=profile.id,
            category_id=req.category_id,
            skill_name=clean_name,
            proficiency_level=req.proficiency_level,
            years_experience=req.years_experience,
            is_primary=req.is_primary,
        )
        db.add(skill)
        await db.flush()
        return skill

    @staticmethod
    async def delete_skill(
        db: AsyncSession,
        current_user: User,
        skill_id: uuid.UUID,
    ) -> None:
        profile = await _require_owned_profile(
            db, current_user, "You must have a professional profile to delete skills."
        )
        skill = await db.get(ProfessionalSkill, skill_id)
        if not skill:
            raise NotFoundException("ProfessionalSkill", skill_id)
        if skill.professional_id != profile.id:
            raise ForbiddenException("You do not have permission to delete this skill.")
        await db.delete(skill)
        await db.flush()

    @staticmethod
    async def add_equipment(
        db: AsyncSession,
        current_user: User,
        req: EquipmentCreateRequest,
    ) -> Equipment:
        profile = await _require_owned_profile(
            db, current_user, "You must create a professional profile before adding equipment."
        )
        item = Equipment(
            professional_id=profile.id,
            equipment_type=req.equipment_type,
            brand=req.brand.strip(),
            model=req.model.strip(),
            description=req.description,
            is_primary=req.is_primary,
        )
        db.add(item)
        await db.flush()
        return item

    @staticmethod
    async def delete_equipment(
        db: AsyncSession,
        current_user: User,
        equipment_id: uuid.UUID,
    ) -> None:
        profile = await _require_owned_profile(
            db, current_user, "You must have a professional profile to delete equipment."
        )
        item = await db.get(Equipment, equipment_id)
        if not item:
            raise NotFoundException("Equipment", equipment_id)
        if item.professional_id != profile.id:
            raise ForbiddenException("You do not have permission to delete this equipment item.")
        await db.delete(item)
        await db.flush()

    @staticmethod
    async def submit_verification(
        db: AsyncSession,
        current_user: User,
        req: VerificationSubmitRequest,
    ) -> VerificationRequest:
        profile = await _require_owned_profile(
            db, current_user, "Create your professional profile before submitting verification documents."
        )
        expected_prefix = f"private/{current_user.id}/"
        if not req.document_storage_key.startswith(expected_prefix):
            raise BusinessRuleViolationException(
                "Verification document storage key must reside under your private upload prefix."
            )

        ver = VerificationRequest(
            professional_id=profile.id,
            document_type=req.document_type,
            document_storage_key=req.document_storage_key,
            status="pending",
            notes=req.notes,
        )
        db.add(ver)
        await db.flush()
        return ver

    @staticmethod
    async def list_my_verifications(
        db: AsyncSession,
        current_user: User,
    ) -> list[VerificationRequest]:
        profile = await ProfessionalService.get_by_user_id(db, current_user.id)
        if not profile:
            return []
        stmt = (
            select(VerificationRequest)
            .where(VerificationRequest.professional_id == profile.id)
            .order_by(VerificationRequest.created_at.desc())
        )
        return list((await db.execute(stmt)).scalars().all())

    @staticmethod
    async def list_my_availability(
        db: AsyncSession,
        current_user: User,
    ) -> dict[str, Any]:
        profile = await _require_owned_profile(
            db, current_user, "You must create a professional profile before managing availability."
        )
        blocks = list(
            (
                await db.execute(
                    select(AvailabilityBlock)
                    .where(AvailabilityBlock.professional_id == profile.id)
                    .order_by(AvailabilityBlock.blocked_date.asc())
                )
            )
            .scalars()
            .all()
        )
        booked = list(
            (
                await db.execute(
                    select(Booking.shoot_date)
                    .where(
                        Booking.professional_id == profile.id,
                        Booking.booking_status.in_(("confirmed", "in_progress")),
                    )
                    .distinct()
                    .order_by(Booking.shoot_date.asc())
                )
            )
            .scalars()
            .all()
        )
        return {"blocked_dates": blocks, "booked_dates": booked}

    @staticmethod
    async def add_availability_block(
        db: AsyncSession,
        current_user: User,
        req: AvailabilityBlockCreateRequest,
    ) -> AvailabilityBlock:
        profile = await _require_owned_profile(
            db, current_user, "You must create a professional profile before blocking dates."
        )
        existing = (
            await db.execute(
                select(AvailabilityBlock).where(
                    AvailabilityBlock.professional_id == profile.id,
                    AvailabilityBlock.blocked_date == req.blocked_date,
                )
            )
        ).scalar_one_or_none()
        if existing:
            raise ConflictException("This date is already marked blocked on your calendar.")

        async with system_rls_scope(db):
            booked_conflict = (
                await db.execute(
                    select(Booking.id).where(
                        Booking.professional_id == profile.id,
                        Booking.shoot_date == req.blocked_date,
                        Booking.booking_status.in_(("confirmed", "in_progress")),
                    )
                )
            ).scalar_one_or_none()
        if booked_conflict:
            raise ConflictException("You already have an active confirmed booking on this date.")

        block = AvailabilityBlock(
            professional_id=profile.id,
            blocked_date=req.blocked_date,
            reason=req.reason,
        )
        db.add(block)
        await db.flush()
        return block

    @staticmethod
    async def delete_availability_block(
        db: AsyncSession,
        current_user: User,
        block_id: uuid.UUID,
    ) -> None:
        profile = await _require_owned_profile(
            db, current_user, "You must have a professional profile to unblock dates."
        )
        block = await db.get(AvailabilityBlock, block_id)
        if not block:
            raise NotFoundException("AvailabilityBlock", block_id)
        if block.professional_id != profile.id:
            raise ForbiddenException("You do not have permission to unblock this date.")
        await db.delete(block)
        await db.flush()

    @staticmethod
    async def get_public_busy_dates(
        db: AsyncSession,
        identifier: str,
        current_user: User | None = None,
    ) -> dict[str, Any]:
        prof = await ProfessionalService.get_by_id_or_slug(db, identifier, current_user=current_user)
        if db.bind and db.bind.dialect.name == "postgresql":
            res = await db.execute(
                text("SELECT busy_date FROM public.get_professional_busy_dates(:pro_id) ORDER BY busy_date ASC"),
                {"pro_id": prof.id},
            )
            dates = list(res.scalars().all())
        else:
            blocked = set(
                (
                    await db.execute(
                        select(AvailabilityBlock.blocked_date).where(
                            AvailabilityBlock.professional_id == prof.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            booked = set(
                (
                    await db.execute(
                        select(Booking.shoot_date).where(
                            Booking.professional_id == prof.id,
                            Booking.booking_status.in_(("confirmed", "in_progress")),
                        )
                    )
                )
                .scalars()
                .all()
            )
            dates = sorted(blocked | booked)
        return {"professional_id": prof.id, "unavailable_dates": dates}
