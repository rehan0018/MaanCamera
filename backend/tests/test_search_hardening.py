"""Search hardening: LIKE wildcard escaping and the radius bounding box."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.search.service import _like_pattern
from tests.conftest import csrf_headers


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


@pytest.mark.asyncio
async def test_identical_enquiry_within_window_is_not_duplicated(client: AsyncClient, seed_users):
    client.cookies.clear()
    login = await client.post(
        "/auth/login", json={"email": "customer@example.com", "password": "CustomerPass@2026!"}
    )
    assert login.status_code == 200, login.text
    headers = csrf_headers(client)
    payload = {
        "category_id": str(seed_users["category"].id),
        "title": "Double click wedding",
        "description": "Same enquiry submitted twice by an impatient click.",
        "shoot_date": "2027-03-01",
        "location": "Kothrud, Pune",
        "city": "Pune",
        "professional_ids": [str(seed_users["professional_profile"].id)],
    }
    first = await client.post("/enquiries", json=payload, headers=headers)
    second = await client.post("/enquiries", json=payload, headers=headers)
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert first.json()["data"]["id"] == second.json()["data"]["id"]

    listing = await client.get("/enquiries/me")
    titles = [e["title"] for e in listing.json()["data"]]
    assert titles.count("Double click wedding") == 1


@pytest.mark.asyncio
async def test_public_search_and_categories_are_briefly_cacheable(client: AsyncClient, seed_users):
    search = await client.get("/search/professionals")
    assert "max-age=30" in search.headers["cache-control"]
    cats = await client.get("/categories")
    assert "max-age=300" in cats.headers["cache-control"]
    # Private data must not pick up a public cache policy.
    client.cookies.clear()
    private = await client.get("/bookings/me")
    assert "public" not in private.headers.get("cache-control", "")


def test_thumb_variant_only_for_processed_display_images():
    from app.modules.search.service import thumb_variant

    assert (
        thumb_variant("http://s3/public/processed/abc/display.webp")
        == "http://s3/public/processed/abc/thumb_300.webp"
    )
    assert thumb_variant("https://images.unsplash.com/photo.jpg") is None
    assert thumb_variant(None) is None


@pytest.mark.asyncio
async def test_search_query_count_stays_constant(client: AsyncClient, db_session: AsyncSession, seed_users):
    """Guards against N+1: a keyword search must stay within a fixed query budget."""
    from sqlalchemy import event

    statements: list[str] = []
    sync_engine = db_session.bind.sync_engine  # type: ignore[union-attr]

    def _count(conn, cursor, statement, params, context, executemany):  # noqa: ANN001
        statements.append(statement)

    event.listen(sync_engine, "before_cursor_execute", _count)
    try:
        res = await client.get("/search/professionals", params={"q": "wedding", "limit": 20})
    finally:
        event.remove(sync_engine, "before_cursor_execute", _count)

    assert res.status_code == 200
    selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
    # count + page, plus rate-limit/session lookups; the budget is generous but fixed per request
    assert len(selects) <= 6, selects
