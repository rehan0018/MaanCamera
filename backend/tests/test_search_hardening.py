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


def test_split_page_trims_lookahead_row_and_reports_has_more():
    from app.core.pagination import PageParams, split_page

    params = PageParams(page=2, limit=3)
    assert params.offset == 3 and params.fetch_limit == 4
    rows, meta = split_page([1, 2, 3, 4], params)
    assert rows == [1, 2, 3] and meta == {"page": 2, "limit": 3, "has_more": True}
    rows, meta = split_page([1, 2], params)
    assert rows == [1, 2] and meta["has_more"] is False


@pytest.mark.asyncio
async def test_my_lists_accept_paging_params_and_report_meta(client: AsyncClient, seed_users):
    client.cookies.clear()
    login = await client.post(
        "/auth/login", json={"email": "customer@example.com", "password": "CustomerPass@2026!"}
    )
    assert login.status_code == 200, login.text

    for path in ("/bookings/me", "/enquiries/me", "/quotations/me"):
        ok = await client.get(path, params={"page": 1, "limit": 5})
        assert ok.status_code == 200, (path, ok.text)
        body = ok.json()
        assert isinstance(body["data"], list)
        assert body["meta"]["page"] == 1 and body["meta"]["limit"] == 5
        assert body["meta"]["has_more"] is False

        too_big = await client.get(path, params={"limit": 101})
        assert too_big.status_code == 422, path
        bad_page = await client.get(path, params={"page": 0})
        assert bad_page.status_code == 422, path
