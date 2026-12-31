"""Search and Comparison HTTP endpoints."""

from datetime import date

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import limiter
from app.core.responses import success_response
from app.modules.search.schemas import (
    CompareRequest,
    SearchFilterParams,
)
from app.modules.search.service import SearchService

router = APIRouter(prefix="", tags=["Search & Comparison"])


@router.get("/search/professionals")
@limiter.limit("60/minute")
async def search_professionals(
    request: Request,
    q: str | None = Query(None, description="Keyword search across studio name, headline, bio, and projects"),
    category_slug: str | None = Query(None, description="Category filter (e.g. wedding-photography)"),
    city: str | None = Query(None, description="City name (e.g. Pune, Mumbai)"),
    shoot_date: date | None = Query(None, description="Exclude professionals already booked on this date"),
    budget_min_paise: int | None = Query(None, ge=0, description="Minimum starting price in paise"),
    budget_max_paise: int | None = Query(None, ge=0, description="Maximum starting price in paise"),
    style: str | None = Query(None, max_length=100, description="Photography or videography style keyword"),
    latitude: float | None = Query(None, ge=-90.0, le=90.0, description="Search origin latitude"),
    longitude: float | None = Query(None, ge=-180.0, le=180.0, description="Search origin longitude"),
    radius_km: float | None = Query(None, gt=0.0, le=2000.0, description="Search radius in km"),
    verified_only: bool = Query(False, description="Filter only verified profiles"),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    params = SearchFilterParams(
        q=q,
        category_slug=category_slug,
        city=city,
        shoot_date=shoot_date,
        budget_min_paise=budget_min_paise,
        budget_max_paise=budget_max_paise,
        style=style,
        latitude=latitude,
        longitude=longitude,
        radius_km=radius_km,
        verified_only=verified_only,
        page=page,
        limit=limit,
    )
    result = await SearchService.search_professionals(db, params)
    response = success_response(data=result.model_dump(mode="json"))
    # Public, identical for every visitor: let browsers reuse it briefly (repeat searches, back button).
    response.headers["Cache-Control"] = "public, max-age=30, stale-while-revalidate=60"
    return response


@router.post("/search/compare")
@limiter.limit("60/minute")
async def compare_professionals(
    request: Request,
    req: CompareRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await SearchService.compare_professionals(db, req.professional_ids)
    return success_response(data=result.model_dump(mode="json"))
