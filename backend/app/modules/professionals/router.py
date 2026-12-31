"""HTTP endpoints for professionals, categories, and services."""

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import NotFoundException
from app.core.permissions import require_professional
from app.core.responses import success_response
from app.modules.identity.models import User
from app.modules.identity.router import get_current_user, get_optional_current_user
from app.modules.professionals.schemas import (
    AvailabilityBlockCreateRequest,
    AvailabilityBlockResponse,
    CategoryResponse,
    EquipmentCreateRequest,
    EquipmentResponse,
    ProfessionalProfileResponse,
    ProfileCreateRequest,
    ProfileUpdateRequest,
    ServiceCreateRequest,
    ServicePackageCreateRequest,
    ServicePackageResponse,
    ServiceResponse,
    ServiceUpdateRequest,
    SkillCreateRequest,
    SkillResponse,
    VerificationRequestResponse,
    VerificationSubmitRequest,
)
from app.modules.professionals.service import ProfessionalService

router = APIRouter(prefix="", tags=["Professionals & Marketplace"])


@router.get("/categories")
async def get_categories(db: AsyncSession = Depends(get_db)):
    cats = await ProfessionalService.get_categories(db)
    response = success_response(
        data=[CategoryResponse.model_validate(c).model_dump(mode="json") for c in cats]
    )
    response.headers["Cache-Control"] = "public, max-age=300, stale-while-revalidate=600"
    return response


@router.get("/professionals/me")
async def get_my_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    profile = await ProfessionalService.get_by_user_id(db, current_user.id)
    if not profile:
        return success_response(data=None)
    return success_response(
        data=ProfessionalProfileResponse.model_validate(profile).model_dump(mode="json")
    )


@router.patch("/professionals/me")
async def update_my_profile(
    req: ProfileUpdateRequest,
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    profile = await ProfessionalService.get_by_user_id(db, current_user.id)
    if not profile:
        raise NotFoundException("ProfessionalProfile", current_user.id)
    updated = await ProfessionalService.update_profile(db, profile.id, current_user, req)
    return success_response(
        data=ProfessionalProfileResponse.model_validate(updated).model_dump(mode="json")
    )


@router.post("/professionals/me/services", status_code=status.HTTP_201_CREATED)
async def create_my_service(
    req: ServiceCreateRequest,
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    service = await ProfessionalService.create_service(db, current_user, req)
    return success_response(
        data=ServiceResponse.model_validate(service).model_dump(mode="json"),
        status_code=status.HTTP_201_CREATED,
    )


@router.patch("/professionals/me/services/{service_id}")
async def update_my_service(
    service_id: uuid.UUID,
    req: ServiceUpdateRequest,
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    service = await ProfessionalService.update_service(db, current_user, service_id, req)
    return success_response(data=ServiceResponse.model_validate(service).model_dump(mode="json"))


@router.delete("/professionals/me/services/{service_id}")
async def delete_my_service(
    service_id: uuid.UUID,
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    await ProfessionalService.delete_service(db, current_user, service_id)
    return success_response(data={"deleted": True, "service_id": str(service_id)})


@router.post("/professionals/me/services/{service_id}/packages", status_code=status.HTTP_201_CREATED)
async def create_my_service_package(
    service_id: uuid.UUID,
    req: ServicePackageCreateRequest,
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    pkg = await ProfessionalService.create_service_package(db, current_user, service_id, req)
    return success_response(
        data=ServicePackageResponse.model_validate(pkg).model_dump(mode="json"),
        status_code=status.HTTP_201_CREATED,
    )


@router.delete("/professionals/me/services/{service_id}/packages/{package_id}")
async def delete_my_service_package(
    service_id: uuid.UUID,
    package_id: uuid.UUID,
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    await ProfessionalService.delete_service_package(db, current_user, service_id, package_id)
    return success_response(data={"deleted": True, "package_id": str(package_id)})


@router.post("/professionals/me/skills", status_code=status.HTTP_201_CREATED)
async def add_my_skill(
    req: SkillCreateRequest,
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    skill = await ProfessionalService.add_skill(db, current_user, req)
    return success_response(
        data=SkillResponse.model_validate(skill).model_dump(mode="json"),
        status_code=status.HTTP_201_CREATED,
    )


@router.delete("/professionals/me/skills/{skill_id}")
async def delete_my_skill(
    skill_id: uuid.UUID,
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    await ProfessionalService.delete_skill(db, current_user, skill_id)
    return success_response(data={"deleted": True, "skill_id": str(skill_id)})


@router.post("/professionals/me/equipment", status_code=status.HTTP_201_CREATED)
async def add_my_equipment(
    req: EquipmentCreateRequest,
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    item = await ProfessionalService.add_equipment(db, current_user, req)
    return success_response(
        data=EquipmentResponse.model_validate(item).model_dump(mode="json"),
        status_code=status.HTTP_201_CREATED,
    )


@router.delete("/professionals/me/equipment/{equipment_id}")
async def delete_my_equipment(
    equipment_id: uuid.UUID,
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    await ProfessionalService.delete_equipment(db, current_user, equipment_id)
    return success_response(data={"deleted": True, "equipment_id": str(equipment_id)})


@router.get("/professionals/me/verifications")
async def list_my_verifications(
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    rows = await ProfessionalService.list_my_verifications(db, current_user)
    return success_response(
        data=[VerificationRequestResponse.model_validate(r).model_dump(mode="json") for r in rows]
    )


@router.post("/professionals/me/verifications", status_code=status.HTTP_201_CREATED)
async def submit_verification(
    req: VerificationSubmitRequest,
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    row = await ProfessionalService.submit_verification(db, current_user, req)
    return success_response(
        data=VerificationRequestResponse.model_validate(row).model_dump(mode="json"),
        status_code=status.HTTP_201_CREATED,
    )


@router.get("/professionals/me/availability")
async def list_my_availability(
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    cal = await ProfessionalService.list_my_availability(db, current_user)
    return success_response(
        data={
            "blocked_dates": [
                AvailabilityBlockResponse.model_validate(b).model_dump(mode="json")
                for b in cal["blocked_dates"]
            ],
            "booked_dates": [d.isoformat() for d in cal["booked_dates"]],
        }
    )


@router.post("/professionals/me/availability", status_code=status.HTTP_201_CREATED)
async def block_my_availability_date(
    req: AvailabilityBlockCreateRequest,
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    block = await ProfessionalService.add_availability_block(db, current_user, req)
    return success_response(
        data=AvailabilityBlockResponse.model_validate(block).model_dump(mode="json"),
        status_code=status.HTTP_201_CREATED,
    )


@router.delete("/professionals/me/availability/{block_id}")
async def unblock_my_availability_date(
    block_id: uuid.UUID,
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    await ProfessionalService.delete_availability_block(db, current_user, block_id)
    return success_response(data={"deleted": True, "block_id": str(block_id)})


@router.get("/professionals/{id}/availability")
async def get_professional_availability(
    id: str,
    current_user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    avail = await ProfessionalService.get_public_busy_dates(db, id, current_user=current_user)
    return success_response(
        data={
            "professional_id": str(avail["professional_id"]),
            "unavailable_dates": [d.isoformat() for d in avail["unavailable_dates"]],
        }
    )


@router.get("/professionals/{id}")
async def get_professional(
    id: str,
    current_user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    profile = await ProfessionalService.get_by_id_or_slug(db, id, current_user=current_user)
    return success_response(
        data=ProfessionalProfileResponse.model_validate(profile).model_dump(mode="json")
    )


@router.post("/professionals", status_code=status.HTTP_201_CREATED)
async def create_professional_profile(
    req: ProfileCreateRequest,
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    profile = await ProfessionalService.create_profile(db, current_user.id, req)
    return success_response(
        data=ProfessionalProfileResponse.model_validate(profile).model_dump(mode="json"),
        status_code=status.HTTP_201_CREATED,
    )


@router.patch("/professionals/{id}")
async def update_professional_profile(
    id: uuid.UUID,
    req: ProfileUpdateRequest,
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    updated = await ProfessionalService.update_profile(db, id, current_user, req)
    return success_response(
        data=ProfessionalProfileResponse.model_validate(updated).model_dump(mode="json")
    )


@router.delete("/professionals/{id}")
async def delete_professional_profile(
    id: uuid.UUID,
    current_user: User = Depends(require_professional),
    db: AsyncSession = Depends(get_db),
):
    await ProfessionalService.delete_profile(db, id, current_user)
    return success_response(data={"deleted": True})
