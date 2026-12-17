"""Booking state-machine transition matrix (BE-017) and offsite backup sync tests (T-27)."""

import importlib.util
import io
import uuid
from datetime import date
from pathlib import Path

import pytest
from botocore.exceptions import ClientError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BusinessRuleViolationException, ForbiddenException
from app.modules.bookings.models import Booking
from app.modules.bookings.service import BookingService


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
