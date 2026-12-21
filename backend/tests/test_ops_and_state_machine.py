"""Booking state-machine transition matrix (BE-017) and offsite backup sync tests (T-27)."""

import importlib.util
import io
import uuid
from datetime import date
from pathlib import Path

import pytest
from botocore.exceptions import ClientError
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessRuleViolationException, ForbiddenException
from app.core.security import hash_password
from app.modules.bookings.models import Booking
from app.modules.bookings.service import BookingService
from app.modules.identity.models import User
from app.modules.portfolios.models import Portfolio, Project
from app.modules.professionals.models import ProfessionalProfile, Service
from tests.conftest import csrf_headers


class _MemoryBackupS3:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], dict] = {}

    def head_object(self, Bucket: str, Key: str) -> dict:
        item = self.objects.get((Bucket, Key))
        if not item:
            raise ClientError({"Error": {"Code": "404", "Message": "Not Found"}}, "HeadObject")
        return {
            "ContentLength": len(item["body"]),
            "Metadata": dict(item["metadata"]),
        }

    def put_object(self, Bucket: str, Key: str, Body: bytes, **kwargs) -> dict:
        body = bytes(Body)
        self.objects[(Bucket, Key)] = {
            "body": body,
            "metadata": dict(kwargs.get("Metadata") or {}),
            "content_type": kwargs.get("ContentType", "application/octet-stream"),
            "etag": f"etag-{len(body)}-{hash(body) & 0xFFFF}",
        }
        return {"ETag": self.objects[(Bucket, Key)]["etag"]}

    def list_objects_v2(self, Bucket: str, **kwargs) -> dict:
        contents = [
            {"Key": key, "Size": len(val["body"]), "ETag": f'"{val["etag"]}"'}
            for (bkt, key), val in sorted(self.objects.items())
            if bkt == Bucket
        ]
        return {"Contents": contents, "IsTruncated": False}

    def get_object(self, Bucket: str, Key: str) -> dict:
        item = self.objects[(Bucket, Key)]
        return {"Body": io.BytesIO(item["body"]), "ContentType": item["content_type"]}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("initial_status", "target_status", "actor_key", "expected_exc"),
    [
        ("pending_payment", "confirmed", "customer", ForbiddenException),
        ("pending_payment", "confirmed", "professional_user", ForbiddenException),
        ("pending_payment", "confirmed", "admin", None),
        ("pending_payment", "in_progress", "professional_user", BusinessRuleViolationException),
        ("confirmed", "in_progress", "customer", ForbiddenException),
        ("confirmed", "in_progress", "professional_user", None),
        ("in_progress", "completed", "professional_user", ForbiddenException),
        ("in_progress", "completed", "customer", None),
        ("in_progress", "completed", "admin", None),
        ("completed", "disputed", "customer", None),
        ("disputed", "completed", "customer", ForbiddenException),
        ("disputed", "completed", "professional_user", ForbiddenException),
        ("disputed", "completed", "admin", None),
        ("cancelled", "confirmed", "admin", BusinessRuleViolationException),
    ],
)
async def test_booking_transition_matrix_enforces_actor_rules(
    db_session: AsyncSession,
    seed_users: dict,
    initial_status: str,
    target_status: str,
    actor_key: str,
    expected_exc: type[Exception] | None,
):
    booking = Booking(
        id=uuid.uuid4(),
        customer_id=seed_users["customer"].id,
        professional_id=seed_users["professional_profile"].id,
        shoot_date=date(2026, 6, 1),
        location="Pune",
        agreed_amount_minor=100000,
        paid_amount_minor=100000,
        booking_status=initial_status,
        completion_status="pending",
    )
    db_session.add(booking)
    await db_session.commit()

    actor = seed_users[actor_key]
    if expected_exc is None:
        updated = await BookingService.update_status(db_session, booking.id, target_status, actor)
        assert updated.booking_status == target_status
    else:
        with pytest.raises(expected_exc):
            await BookingService.update_status(db_session, booking.id, target_status, actor)


def test_offsite_backup_sync_replicates_dumps_wal_and_media_without_duplicates(tmp_path: Path):
    script_path = Path(__file__).resolve().parents[2] / "infra" / "scripts" / "offsite_backup.py"
    spec = importlib.util.spec_from_file_location("offsite_backup", script_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    backup_dir = tmp_path / "backups"
    wal_dir = tmp_path / "wal"
    backup_dir.mkdir()
    wal_dir.mkdir()
    (backup_dir / "mc_20261217.dump").write_bytes(b"PGDMP-DATA-1234")
    (backup_dir / "mc_20261217.dump.sha256").write_text("abc  mc_20261217.dump\n", encoding="utf-8")
    (wal_dir / "000000010000000000000001").write_bytes(b"WAL-SEGMENT-1")

    src_s3 = _MemoryBackupS3()
    dest_s3 = _MemoryBackupS3()
    src_s3.put_object(
        Bucket="mc-public-portfolios",
        Key="public/processed/asset1/display.webp",
        Body=b"WEBPBYTES",
        ContentType="image/webp",
    )
    src_s3.put_object(
        Bucket="mc-private-originals",
        Key="private/user1/raw.jpg",
        Body=b"RAWPRIV",
        ContentType="image/jpeg",
    )

    dump_stats_1 = mod.sync_directory_to_offsite(dest_s3, "offsite-bkt", backup_dir, "postgres/dumps")
    wal_stats_1 = mod.sync_directory_to_offsite(dest_s3, "offsite-bkt", wal_dir, "postgres/wal")
    media_stats_1 = mod.sync_media_buckets_to_offsite(
        src_s3, dest_s3, "offsite-bkt", ["mc-public-portfolios", "mc-private-originals"]
    )
    assert dump_stats_1 == {"uploaded": 2, "skipped": 0}
    assert wal_stats_1 == {"uploaded": 1, "skipped": 0}
    assert media_stats_1 == {"uploaded": 2, "skipped": 0}

    # Re-running cleanly skips identical dumps, WAL files, and SeaweedFS media objects
    assert mod.sync_directory_to_offsite(dest_s3, "offsite-bkt", backup_dir, "postgres/dumps") == {
        "uploaded": 0,
        "skipped": 2,
    }
    assert mod.sync_directory_to_offsite(dest_s3, "offsite-bkt", wal_dir, "postgres/wal") == {
        "uploaded": 0,
        "skipped": 1,
    }
    assert mod.sync_media_buckets_to_offsite(
        src_s3, dest_s3, "offsite-bkt", ["mc-public-portfolios", "mc-private-originals"]
    ) == {"uploaded": 0, "skipped": 2}


@pytest.mark.asyncio
async def test_compare_excludes_private_profiles_and_search_supports_budget_filters(
    client: AsyncClient, db_session: AsyncSession, seed_users
):
    private_user = User(
        id=uuid.uuid4(),
        full_name="Private Studio User",
        email="private.studio@example.com",
        password_hash=hash_password("PrivatePass@2026!"),
        role="professional",
        status="active",
    )
    db_session.add(private_user)
    await db_session.flush()

    private_prof = ProfessionalProfile(
        id=uuid.uuid4(),
        owner_user_id=private_user.id,
        display_name="Hidden Private Studio",
        slug=f"hidden-{uuid.uuid4().hex[:6]}",
        headline="Private",
        biography="Hidden",
        professional_type="studio",
        years_experience=3,
        base_city="Pune",
        state="Maharashtra",
        profile_visibility="private",
        onboarding_completed=True,
    )
    public_user_2 = User(
        id=uuid.uuid4(),
        full_name="Second Public Studio User",
        email="public2.studio@example.com",
        password_hash=hash_password("PublicPass@2026!"),
        role="professional",
        status="active",
    )
    db_session.add(public_user_2)
    await db_session.flush()

    public_prof_2 = ProfessionalProfile(
        id=uuid.uuid4(),
        owner_user_id=public_user_2.id,
        display_name="Second Public Studio",
        slug=f"pub2-{uuid.uuid4().hex[:6]}",
        headline="Luxury candid cinema",
        biography="Editorial documentary",
        professional_type="studio",
        years_experience=4,
        base_city="Pune",
        state="Maharashtra",
        profile_visibility="public",
        onboarding_completed=True,
    )
    db_session.add_all([private_prof, public_prof_2])
    await db_session.flush()
    db_session.add(
        Service(
            id=uuid.uuid4(),
            professional_id=public_prof_2.id,
            category_id=seed_users["category"].id,
            name="Candid Cinema Package",
            starting_price_minor=9000000,
            is_active=True,
        )
    )
    await db_session.commit()

    # /search/compare must exclude private profile and preserve caller order for public ones
    pub1 = seed_users["professional_profile"]
    cmp_res = await client.post(
        "/search/compare",
        json={"professional_ids": [str(public_prof_2.id), str(private_prof.id), str(pub1.id)]},
    )
    assert cmp_res.status_code == 200
    returned_ids = [item["id"] for item in cmp_res.json()["data"]["professionals"]]
    assert returned_ids == [str(public_prof_2.id), str(pub1.id)]
    assert str(private_prof.id) not in returned_ids

    # Budget HTTP query params filter accurately
    low_budget = await client.get("/search/professionals?budget_max_paise=6000000")
    assert low_budget.status_code == 200
    low_ids = {r["id"] for r in low_budget.json()["data"]["results"]}
    assert str(pub1.id) in low_ids
    assert str(public_prof_2.id) not in low_ids


@pytest.mark.asyncio
async def test_ai_portfolio_analyze_enforces_visibility_and_avoids_fabricated_claims(
    client: AsyncClient, db_session: AsyncSession, seed_users
):
    await client.post(
        "/auth/login",
        json={"email": "customer@example.com", "password": "CustomerPass@2026!"},
    )
    headers = csrf_headers(client)

    # Missing project -> 404
    missing = await client.post(
        "/ai/portfolio/analyze",
        json={"project_id": str(uuid.uuid4())},
        headers=headers,
    )
    assert missing.status_code == 404

    # Private/draft project -> 403 for unrelated customer
    priv_portfolio = Portfolio(
        id=uuid.uuid4(),
        professional_id=seed_users["professional_profile"].id,
        title="Hidden Portfolio",
        visibility="private",
    )
    db_session.add(priv_portfolio)
    await db_session.flush()
    draft_project = Project(
        id=uuid.uuid4(),
        portfolio_id=priv_portfolio.id,
        category_id=seed_users["category"].id,
        title="Secret Client Shoot",
        slug=f"secret-{uuid.uuid4().hex[:6]}",
        publication_status="draft",
    )
    db_session.add(draft_project)
    await db_session.commit()

    forbidden = await client.post(
        "/ai/portfolio/analyze",
        json={"project_id": str(draft_project.id)},
        headers=headers,
    )
    assert forbidden.status_code == 403

    # Published public project -> metadata-only without hardcoded visual fabrication
    pub_res = await client.post(
        "/ai/portfolio/analyze",
        json={"project_id": str(seed_users["project"].id)},
        headers=headers,
    )
    assert pub_res.status_code == 200
    body = pub_res.json()["data"]
    assert "Not analyzed" in body["lighting_style"]
    assert "Not analyzed" in body["composition"]
    assert "Balanced ambient lighting" not in body["lighting_style"]
    assert "natural-tones" not in body["suggested_tags"]
