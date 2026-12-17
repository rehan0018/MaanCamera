"""Offsite S3-compatible replication for PostgreSQL dumps, WAL archives, and SeaweedFS media."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError


def _build_s3_client(
    *,
    endpoint_url: str | None,
    access_key: str,
    secret_key: str,
    region: str,
) -> Any:
    kwargs: dict[str, Any] = {
        "aws_access_key_id": access_key,
        "aws_secret_access_key": secret_key,
        "region_name": region,
        "config": Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    }
    if endpoint_url:
        kwargs["endpoint_url"] = endpoint_url
    return boto3.client("s3", **kwargs)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def _remote_matches(dest_s3: Any, bucket: str, key: str, size_bytes: int, extra_tag: str | None = None) -> bool:
    try:
        head = dest_s3.head_object(Bucket=bucket, Key=key)
    except ClientError:
        return False
    except Exception:
        return False
    if int(head.get("ContentLength", -1)) != size_bytes:
        return False
    if extra_tag is not None:
        meta = head.get("Metadata") or {}
        if meta.get("source-checksum") != extra_tag:
            return False
    return True


def sync_directory_to_offsite(
    dest_s3: Any,
    dest_bucket: str,
    local_dir: Path,
    key_prefix: str,
    *,
    exclude_suffixes: tuple[str, ...] = (".tmp", ".partial"),
) -> dict[str, int]:
    """Upload new or modified local backup files (pg_dump/WAL) to offsite S3 storage."""
    uploaded = 0
    skipped = 0
    if not local_dir.exists() or not local_dir.is_dir():
        return {"uploaded": 0, "skipped": 0}

    prefix = key_prefix.strip("/")
    for file_path in sorted(local_dir.iterdir()):
        if not file_path.is_file() or file_path.name.endswith(exclude_suffixes):
            continue
        size_bytes = file_path.stat().st_size
        checksum = _file_sha256(file_path)
        remote_key = f"{prefix}/{file_path.name}" if prefix else file_path.name
        if _remote_matches(dest_s3, dest_bucket, remote_key, size_bytes, extra_tag=checksum):
            skipped += 1
            continue
        with file_path.open("rb") as fh:
            dest_s3.put_object(
                Bucket=dest_bucket,
                Key=remote_key,
                Body=fh.read(),
                Metadata={"source-checksum": checksum},
            )
        uploaded += 1
    return {"uploaded": uploaded, "skipped": skipped}


def sync_media_buckets_to_offsite(
    src_s3: Any,
    dest_s3: Any,
    dest_bucket: str,
    source_buckets: list[str],
) -> dict[str, int]:
    """Incrementally copy SeaweedFS portfolio and private original media objects to offsite S3."""
    uploaded = 0
    skipped = 0
    for src_bucket in source_buckets:
        token: str | None = None
        while True:
            list_kwargs: dict[str, Any] = {"Bucket": src_bucket, "MaxKeys": 1000}
            if token:
                list_kwargs["ContinuationToken"] = token
            resp = src_s3.list_objects_v2(**list_kwargs)
            for item in resp.get("Contents") or []:
                obj_key = str(item["Key"])
                size_bytes = int(item.get("Size", 0))
                src_etag = str(item.get("ETag", "")).strip('"')
                dest_key = f"media/{src_bucket}/{obj_key}"
                if _remote_matches(dest_s3, dest_bucket, dest_key, size_bytes, extra_tag=src_etag):
                    skipped += 1
                    continue
                obj = src_s3.get_object(Bucket=src_bucket, Key=obj_key)
                raw = obj["Body"].read()
                dest_s3.put_object(
                    Bucket=dest_bucket,
                    Key=dest_key,
                    Body=raw,
                    ContentType=obj.get("ContentType", "application/octet-stream"),
                    Metadata={"source-checksum": src_etag, "source-bucket": src_bucket},
                )
                uploaded += 1
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")
            if not token:
                break
    return {"uploaded": uploaded, "skipped": skipped}


def run_offsite_sync() -> dict[str, Any]:
    """Execute one offsite replication cycle for DB dumps, PostgreSQL WAL segments, and SeaweedFS media."""
    dest_bucket = os.environ.get("S3_BACKUP_BUCKET", "").strip()
    if not dest_bucket:
        print("[offsite-backup] S3_BACKUP_BUCKET not configured; skipping offsite upload.")
        return {"status": "skipped", "reason": "S3_BACKUP_BUCKET not configured"}

    dest_access = os.environ.get("S3_BACKUP_ACCESS_KEY_ID", "").strip() or os.environ["S3_ACCESS_KEY_ID"]
    dest_secret = os.environ.get("S3_BACKUP_SECRET_ACCESS_KEY", "").strip() or os.environ["S3_SECRET_ACCESS_KEY"]
    dest_endpoint = os.environ.get("S3_BACKUP_ENDPOINT_URL", "").strip() or None
    dest_region = os.environ.get("S3_BACKUP_REGION", os.environ.get("S3_REGION", "ap-south-1")).strip()

    dest_s3 = _build_s3_client(
        endpoint_url=dest_endpoint,
        access_key=dest_access,
        secret_key=dest_secret,
        region=dest_region,
    )

    dumps_stats = sync_directory_to_offsite(
        dest_s3,
        dest_bucket,
        Path(os.environ.get("BACKUP_DIR", "/backups")),
        "postgres/dumps",
    )
    wal_stats = sync_directory_to_offsite(
        dest_s3,
        dest_bucket,
        Path(os.environ.get("WAL_ARCHIVE_DIR", "/wal_archive")),
        "postgres/wal",
    )

    media_stats = {"uploaded": 0, "skipped": 0}
    src_endpoint = os.environ.get("SOURCE_S3_ENDPOINT_URL", "").strip() or os.environ.get("S3_ENDPOINT_URL", "").strip()
    src_access = os.environ.get("SOURCE_S3_ACCESS_KEY_ID", "").strip() or os.environ.get("S3_ACCESS_KEY_ID", "").strip()
    src_secret = os.environ.get("SOURCE_S3_SECRET_ACCESS_KEY", "").strip() or os.environ.get("S3_SECRET_ACCESS_KEY", "").strip()
    if src_endpoint and src_access and src_secret:
        src_s3 = _build_s3_client(
            endpoint_url=src_endpoint,
            access_key=src_access,
            secret_key=src_secret,
            region=os.environ.get("S3_REGION", "ap-south-1"),
        )
        raw_buckets = os.environ.get(
            "SOURCE_S3_BUCKETS",
            f"{os.environ.get('S3_BUCKET_PUBLIC_PORTFOLIOS', 'mc-public-portfolios')},"
            f"{os.environ.get('S3_BUCKET_PRIVATE_UPLOADS', 'mc-private-originals')}",
        )
        source_buckets = [b.strip() for b in raw_buckets.split(",") if b.strip()]
        media_stats = sync_media_buckets_to_offsite(src_s3, dest_s3, dest_bucket, source_buckets)

    summary = {
        "status": "completed",
        "dumps": dumps_stats,
        "wal": wal_stats,
        "media": media_stats,
    }
    print(f"[offsite-backup] Sync summary: {summary}")
    return summary


if __name__ == "__main__":
    run_offsite_sync()
