"""Search hardening: LIKE wildcard escaping and the radius bounding box."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.search.service import _like_pattern


def test_like_pattern_escapes_wildcards_and_backslash():
    assert _like_pattern("100%") == "%100\\%%"
    assert _like_pattern("a_b") == "%a\\_b%"
    assert _like_pattern("c:\\x") == "%c:\\\\x%"
    assert _like_pattern("plain") == "%plain%"


@pytest.mark.asyncio
async def test_percent_and_underscore_in_query_match_literally(
    client: AsyncClient, db_session: AsyncSession, seed_users
):
    prof = seed_users["professional_profile"]
    prof.headline = "Weddings and portraits"
    await db_session.commit()

    # Before escaping, '%' or '_' alone matched every profile.
    for wildcard in ("%", "_", "%%"):
        res = await client.get("/search/professionals", params={"q": wildcard})
        assert res.status_code == 200, res.text
        assert res.json()["data"]["total_results"] == 0, wildcard

    ok = await client.get("/search/professionals", params={"q": "portraits"})
    assert ok.json()["data"]["total_results"] == 1


@pytest.mark.asyncio
async def test_radius_bounding_box_keeps_nearby_and_drops_far_profiles(
    client: AsyncClient, db_session: AsyncSession, seed_users
):
    prof = seed_users["professional_profile"]
    prof.latitude = 18.5204
    prof.longitude = 73.8567
    prof.service_radius_km = 25
    await db_session.commit()

    # No radius_km: the profile's own 25 km service radius applies.
    inside = await client.get("/search/professionals", params={"latitude": 18.55, "longitude": 73.85})
    assert inside.json()["data"]["total_results"] == 1
    outside = await client.get("/search/professionals", params={"latitude": 19.076, "longitude": 72.8777})
    assert outside.json()["data"]["total_results"] == 0

    # Explicit radius wider than the profile's own still works.
    wide = await client.get(
        "/search/professionals",
        params={"latitude": 18.6298, "longitude": 73.7997, "radius_km": 200},
    )
    assert wide.json()["data"]["total_results"] == 1
