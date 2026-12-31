"""Search and comparison service using PostgreSQL structured filtering & ranking."""

import math
import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import case, desc, func, literal_column, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.bookings.models import Booking
from app.modules.portfolios.models import Portfolio, Project
from app.modules.professionals.models import AvailabilityBlock, Category, ProfessionalProfile, Service
from app.modules.search.schemas import (
    ComparisonMatrix,
    SearchCandidateResult,
    SearchFilterParams,
    SearchResponse,
)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate great-circle distance in kilometers between two WGS84 coordinates."""
    r_km = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * (math.sin(dl / 2.0) ** 2)
    return 2.0 * r_km * math.asin(min(1.0, math.sqrt(a)))


def thumb_variant(url: str | None) -> str | None:
    """Smaller WebP written by the media worker next to each processed image, when the URL is one of those."""
    if url and "/processed/" in url and url.endswith("/display.webp"):
        return url[: -len("display.webp")] + "thumb_300.webp"
    return None


_LIKE_ESCAPE = "\\"


def _like_pattern(term: str) -> str:
    """Build a contains-pattern with LIKE wildcards in the user's text escaped, so '100%' matches literally."""
    escaped = (
        term.replace(_LIKE_ESCAPE, _LIKE_ESCAPE * 2)
        .replace("%", _LIKE_ESCAPE + "%")
        .replace("_", _LIKE_ESCAPE + "_")
    )
    return f"%{escaped}%"


class SearchService:
    @staticmethod
    async def search_professionals(db: AsyncSession, params: SearchFilterParams) -> SearchResponse:
        # Lowest starting price subquery to eliminate N+1 queries
        price_subq = (
            select(
                Service.professional_id,
                func.min(Service.starting_price_minor).label("min_price"),
            )
            .where(Service.is_active.is_(True))
            .group_by(Service.professional_id)
            .subquery()
        )

        query = (
            select(ProfessionalProfile, price_subq.c.min_price)
            .outerjoin(price_subq, price_subq.c.professional_id == ProfessionalProfile.id)
            .where(
                ProfessionalProfile.profile_visibility == "public",
                ProfessionalProfile.onboarding_completed.is_(True),
            )
        )

        if params.city:
            query = query.where(func.lower(ProfessionalProfile.base_city) == params.city.strip().lower())

        if params.verified_only:
            query = query.where(ProfessionalProfile.verification_status == "verified")

        # Category filter via subquery to avoid inflating count or duplicating rows
        if params.category_slug:
            cat_subq = (
                select(Service.professional_id)
                .join(Category, Category.id == Service.category_id)
                .where(
                    Category.slug == params.category_slug.strip().lower(),
                    Service.is_active.is_(True),
                )
            )
            query = query.where(ProfessionalProfile.id.in_(cat_subq))

        # Keyword search across profile fields and published portfolios
        q_term = (params.q or "").strip().lower()
        q_like = _like_pattern(q_term) if q_term else ""
        if q_term:
            proj_match_subq = (
                select(Portfolio.professional_id)
                .join(Project, Project.portfolio_id == Portfolio.id)
                .where(
                    Project.publication_status == "published",
                    or_(
                        func.lower(Project.title).like(q_like, escape=_LIKE_ESCAPE),
                        func.lower(Project.style).like(q_like, escape=_LIKE_ESCAPE),
                    ),
                )
            )
            query = query.where(
                or_(
                    func.lower(ProfessionalProfile.display_name).like(q_like, escape=_LIKE_ESCAPE),
                    func.lower(ProfessionalProfile.headline).like(q_like, escape=_LIKE_ESCAPE),
                    func.lower(ProfessionalProfile.biography).like(q_like, escape=_LIKE_ESCAPE),
                    ProfessionalProfile.id.in_(proj_match_subq),
                )
            )

        # Calendar availability filter: exclude professionals with active bookings on shoot_date
        if params.shoot_date is not None:
            if db.bind and db.bind.dialect.name == "postgresql":
                # Query strictly via SECURITY DEFINER function so FORCE RLS on bookings stays enforced
                busy_res = await db.execute(
                    text("SELECT professional_id FROM public.get_busy_professional_ids(:target_date)"),
                    {"target_date": params.shoot_date},
                )
                busy_ids = list(busy_res.scalars().all())
                if busy_ids:
                    query = query.where(~ProfessionalProfile.id.in_(busy_ids))
            else:
                busy_bookings = select(Booking.professional_id).where(
                    Booking.shoot_date == params.shoot_date,
                    Booking.booking_status.in_(("confirmed", "in_progress")),
                )
                busy_blocks = select(AvailabilityBlock.professional_id).where(
                    AvailabilityBlock.blocked_date == params.shoot_date
                )
                query = query.where(
                    ~ProfessionalProfile.id.in_(busy_bookings),
                    ~ProfessionalProfile.id.in_(busy_blocks),
                )

        # Style keyword filter across headline and bio
        if params.style:
            style_term = _like_pattern(params.style.strip().lower())
            query = query.where(
                or_(
                    func.lower(ProfessionalProfile.headline).like(style_term, escape=_LIKE_ESCAPE),
                    func.lower(ProfessionalProfile.biography).like(style_term, escape=_LIKE_ESCAPE),
                )
            )

        # Budget range filter on actual service price
        if params.budget_min_paise is not None:
            query = query.where(price_subq.c.min_price >= params.budget_min_paise)
        if params.budget_max_paise is not None:
            query = query.where(price_subq.c.min_price <= params.budget_max_paise)

        use_radius = params.latitude is not None and params.longitude is not None
        if use_radius:
            assert params.latitude is not None and params.longitude is not None
            # Bounding box in SQL first, so only nearby rows are loaded for the exact distance check.
            radius_expr = (
                literal_column(str(float(params.radius_km)))
                if params.radius_km is not None
                else func.coalesce(ProfessionalProfile.service_radius_km, 50)
            )
            lat_delta = radius_expr / 111.0
            lon_scale = 111.32 * max(math.cos(math.radians(params.latitude)), 0.01)
            lon_delta = radius_expr / lon_scale
            query = query.where(
                ProfessionalProfile.latitude.is_not(None),
                ProfessionalProfile.longitude.is_not(None),
                func.abs(ProfessionalProfile.latitude - params.latitude) <= lat_delta,
                func.abs(ProfessionalProfile.longitude - params.longitude) <= lon_delta,
            )

        # Composite ranking: exact keyword match boost + verification + Bayesian review average
        bayesian_rank = (
            ProfessionalProfile.avg_rating * ProfessionalProfile.total_reviews + literal_column("8.0")
        ) / (ProfessionalProfile.total_reviews + 2)
        verified_boost = case(
            (ProfessionalProfile.verification_status == "verified", literal_column("0.35")),
            else_=literal_column("0.0"),
        )
        name_boost = (
            case(
                (
                    func.lower(ProfessionalProfile.display_name).like(q_like, escape=_LIKE_ESCAPE),
                    literal_column("1.0"),
                ),
                else_=literal_column("0.0"),
            )
            if q_term
            else literal_column("0.0")
        )

        query = query.order_by(
            desc(bayesian_rank + verified_boost + name_boost),
            desc(ProfessionalProfile.completed_bookings_count),
            desc(ProfessionalProfile.created_at),
        )

        if use_radius:
            assert params.latitude is not None and params.longitude is not None
            all_rows = (await db.execute(query)).all()
            within_radius: list[tuple[ProfessionalProfile, int | None, float]] = []
            for p, min_price in all_rows:
                dist_km = _haversine_km(
                    params.latitude,
                    params.longitude,
                    float(p.latitude),  # type: ignore[arg-type]
                    float(p.longitude),  # type: ignore[arg-type]
                )
                max_dist = params.radius_km if params.radius_km is not None else float(p.service_radius_km or 50)
                if dist_km <= max_dist:
                    within_radius.append((p, min_price, round(dist_km, 2)))
            total = len(within_radius)
            offset = (params.page - 1) * params.limit
            paged_radius = within_radius[offset : offset + params.limit]
            results = [
                SearchCandidateResult(
                    id=p.id,
                    display_name=p.display_name,
                    slug=p.slug,
                    headline=p.headline,
                    profile_image=p.profile_image,
                    cover_image=p.cover_image,
                    cover_thumb_image=thumb_variant(p.cover_image),
                    base_city=p.base_city,
                    state=p.state,
                    years_experience=p.years_experience,
                    avg_rating=float(p.avg_rating),
                    total_reviews=p.total_reviews,
                    starting_price_minor=min_price or 0,
                    verification_status=p.verification_status,
                    distance_km=dist_km,
                )
                for p, min_price, dist_km in paged_radius
            ]
            return SearchResponse(
                total_results=total,
                page=params.page,
                limit=params.limit,
                results=results,
            )

        # Count total
        count_query = select(func.count()).select_from(query.subquery())
        total_res = await db.execute(count_query)
        total = total_res.scalar() or 0

        # Pagination
        offset = (params.page - 1) * params.limit
        query = query.offset(offset).limit(params.limit)

        res = await db.execute(query)
        rows = res.all()

        results = []
        for p, min_price in rows:
            results.append(
                SearchCandidateResult(
                    id=p.id,
                    display_name=p.display_name,
                    slug=p.slug,
                    headline=p.headline,
                    profile_image=p.profile_image,
                    cover_image=p.cover_image,
                    cover_thumb_image=thumb_variant(p.cover_image),
                    base_city=p.base_city,
                    state=p.state,
                    years_experience=p.years_experience,
                    avg_rating=float(p.avg_rating),
                    total_reviews=p.total_reviews,
                    starting_price_minor=min_price or 0,
                    verification_status=p.verification_status,
                )
            )

        return SearchResponse(
            total_results=total,
            page=params.page,
            limit=params.limit,
            results=results,
        )

    @staticmethod
    async def compare_professionals(db: AsyncSession, professional_ids: list[uuid.UUID]) -> ComparisonMatrix:
        ordered_ids = list(dict.fromkeys(professional_ids))
        stmt = select(ProfessionalProfile).where(
            ProfessionalProfile.id.in_(ordered_ids),
            ProfessionalProfile.profile_visibility == "public",
        )
        res = await db.execute(stmt)
        profiles_by_id = {p.id: p for p in res.scalars().all()}
        profiles = [profiles_by_id[pid] for pid in ordered_ids if pid in profiles_by_id]

        services_by_pro: dict[uuid.UUID, list[str]] = defaultdict(list)
        if profiles:
            serv_q = select(Service).where(
                Service.professional_id.in_([p.id for p in profiles]),
                Service.is_active.is_(True),
            )
            for svc in (await db.execute(serv_q)).scalars().all():
                services_by_pro[svc.professional_id].append(svc.name)

        prof_list = []
        for p in profiles:
            prof_list.append({
                "id": str(p.id),
                "display_name": p.display_name,
                "slug": p.slug,
                "headline": p.headline,
                "profile_image": p.profile_image,
                "base_city": p.base_city,
                "years_experience": p.years_experience,
                "avg_rating": float(p.avg_rating),
                "total_reviews": p.total_reviews,
                "verification_status": p.verification_status,
                "travel_available": p.travel_available,
                "services": services_by_pro.get(p.id, []),
            })

        feature_matrix: dict[str, list[Any]] = {
            "Experience (Years)": [p["years_experience"] for p in prof_list],
            "City": [p["base_city"] for p in prof_list],
            "Rating": [p["avg_rating"] for p in prof_list],
            "Verified": [p["verification_status"] == "verified" for p in prof_list],
            "Travel Outside City": [p["travel_available"] for p in prof_list],
        }

        return ComparisonMatrix(
            professionals=prof_list,
            feature_matrix=feature_matrix,
        )
