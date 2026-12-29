"""Authenticated AES-256-GCM encrypted offsite S3 replication for DB dumps, WAL, and SeaweedFS media."""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import sys
from pathlib import Path
from typing import Any

import boto3
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_ENCRYPTION_MAGIC = b"MCENC1"
_NONCE_BYTES = 12
_TAG_BYTES = 16
_HEADER_OVERHEAD = len(_ENCRYPTION_MAGIC) + _NONCE_BYTES + _TAG_BYTES


def parse_backup_encryption_key(raw_key: str) -> bytes:
    """Decode and validate a 256-bit (32-byte) AES-GCM backup encryption key from hex or base64."""
    cleaned = raw_key.strip()
    if not cleaned:
        raise ValueError("BACKUP_ENCRYPTION_KEY is required for offsite encrypted backups.")
    if len(cleaned) == 64:
        try:
            key = bytes.fromhex(cleaned)
            if len(key) == 32:
                return key
        except ValueError:
            pass
    for decoder in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            padded = cleaned + ("=" * (-len(cleaned) % 4))
            decoded = decoder(padded.encode("ascii"))
            if len(decoded) == 32:
                return decoded
        except (binascii.Error, ValueError):
            continue
    raise ValueError(
        "BACKUP_ENCRYPTION_KEY must decode to exactly 32 bytes (64 hex characters or 32-byte base64)."
    )


def encrypt_backup_bytes(plaintext: bytes, key: bytes, *, aad: str) -> bytes:
    """Encrypt backup bytes with AES-256-GCM bound to the offsite object key as AAD."""
    if len(key) != 32:
        raise ValueError("Encryption key must be 32 bytes for AES-256-GCM.")
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, aad.encode("utf-8"))
    return _ENCRYPTION_MAGIC + nonce + ciphertext


def decrypt_backup_bytes(payload: bytes, key: bytes, *, aad: str) -> bytes:
    """Authenticate and decrypt a backup payload created by encrypt_backup_bytes."""
    if len(key) != 32:
        raise ValueError("Decryption key must be 32 bytes for AES-256-GCM.")
    if not payload.startswith(_ENCRYPTION_MAGIC) or len(payload) < _HEADER_OVERHEAD:
        raise ValueError("Encrypted backup payload is missing valid MCENC1 header.")
    nonce_start = len(_ENCRYPTION_MAGIC)
    nonce_end = nonce_start + _NONCE_BYTES
    nonce = payload[nonce_start:nonce_end]
    ciphertext = payload[nonce_end:]
    return AESGCM(key).decrypt(nonce, ciphertext, aad.encode("utf-8"))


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


def _encrypted_remote_matches(
    dest_s3: Any,
    bucket: str,
    key: str,
    plain_size_bytes: int,
    plain_checksum: str,
) -> bool:
    try:
        head = dest_s3.head_object(Bucket=bucket, Key=key)
    except (ClientError, BotoCoreError, OSError):
        return False
    expected_cipher_size = plain_size_bytes + _HEADER_OVERHEAD
    if int(head.get("ContentLength", -1)) != expected_cipher_size:
        return False
    meta = head.get("Metadata") or {}
    return (
        meta.get("source-checksum") == plain_checksum
        and meta.get("encryption") == "AES-256-GCM-AAD"
    )


def sync_directory_to_offsite(
    dest_s3: Any,
    dest_bucket: str,
    source_dir: Path,
    prefix: str,
    encryption_key: bytes,
) -> dict[str, int]:
    if len(encryption_key) != 32:
        raise RuntimeError("A valid 32-byte encryption_key is required before offsite upload.")
    if not source_dir.exists():
        return {"uploaded": 0, "skipped": 0}
    uploaded = 0
    skipped = 0
    clean_prefix = prefix.strip("/")
    for path in sorted(source_dir.iterdir()):
        if not path.is_file():
            continue
        raw = path.read_bytes()
        plain_sha256 = _file_sha256(path)
        remote_key = f"{clean_prefix}/{path.name}.enc"
        if _encrypted_remote_matches(dest_s3, dest_bucket, remote_key, len(raw), plain_sha256):
            skipped += 1
            continue
        encrypted = encrypt_backup_bytes(raw, encryption_key, aad=remote_key)
        dest_s3.put_object(
            Bucket=dest_bucket,
            Key=remote_key,
            Body=encrypted,
            ContentType="application/octet-stream",
            Metadata={
                "source-checksum": plain_sha256,
                "source-size": str(len(raw)),
                "encryption": "AES-256-GCM-AAD",
            },
        )
        uploaded += 1
    return {"uploaded": uploaded, "skipped": skipped}


def sync_media_buckets_to_offsite(
    src_s3: Any,
    dest_s3: Any,
    dest_bucket: str,
    source_buckets: list[str],
    encryption_key: bytes,
) -> dict[str, int]:
    if len(encryption_key) != 32:
        raise RuntimeError("A valid 32-byte encryption_key is required before offsite media sync.")
    uploaded = 0
    skipped = 0
    for src_bucket in source_buckets:
        token: str | None = None
        while True:
            list_kwargs: dict[str, Any] = {"Bucket": src_bucket}
            if token:
                list_kwargs["ContinuationToken"] = token
            resp = src_s3.list_objects_v2(**list_kwargs)
            for item in resp.get("Contents") or []:
                key = item["Key"]
                obj = src_s3.get_object(Bucket=src_bucket, Key=key)
                raw = obj["Body"].read()
                plain_sha256 = hashlib.sha256(raw).hexdigest()
                dest_key = f"media/{src_bucket}/{key}.enc"
                if _encrypted_remote_matches(dest_s3, dest_bucket, dest_key, len(raw), plain_sha256):
                    skipped += 1
                    continue
                encrypted = encrypt_backup_bytes(raw, encryption_key, aad=dest_key)
                dest_s3.put_object(
                    Bucket=dest_bucket,
                    Key=dest_key,
                    Body=encrypted,
                    ContentType="application/octet-stream",
                    Metadata={
                        "source-checksum": plain_sha256,
                        "source-size": str(len(raw)),
                        "source-bucket": src_bucket,
                        "source-content-type": str(obj.get("ContentType", "application/octet-stream")),
                        "encryption": "AES-256-GCM-AAD",
                    },
                )
                uploaded += 1
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")
            if not token:
                break
    return {"uploaded": uploaded, "skipped": skipped}


def run_offsite_sync() -> dict[str, Any]:
    """Execute one encrypted offsite replication cycle for DB dumps, WAL segments, and media."""
    dest_bucket = os.environ.get("S3_BACKUP_BUCKET", "").strip()
    env_name = os.environ.get("ENVIRONMENT", "").strip().lower()
    require_offsite = env_name in ("staging", "production") or (
        os.environ.get("BACKUP_REQUIRE_OFFSITE", "").strip().lower() in ("1", "true", "yes")
    )
    if not dest_bucket:
        if require_offsite:
            raise ValueError(
                "S3_BACKUP_BUCKET is required for offsite backups in staging/production."
            )
        print("[offsite-backup] S3_BACKUP_BUCKET not configured; skipping offsite upload.")
        return {"status": "skipped", "reason": "S3_BACKUP_BUCKET not configured"}

    raw_enc_key = os.environ.get("BACKUP_ENCRYPTION_KEY", "").strip()
    encryption_key = parse_backup_encryption_key(raw_enc_key)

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
        encryption_key,
    )
    wal_stats = sync_directory_to_offsite(
        dest_s3,
        dest_bucket,
        Path(os.environ.get("WAL_ARCHIVE_DIR", "/wal_archive")),
        "postgres/wal",
        encryption_key,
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
        media_stats = sync_media_buckets_to_offsite(
            src_s3, dest_s3, dest_bucket, source_buckets, encryption_key
        )

    summary = {
        "status": "completed",
        "encryption": "AES-256-GCM-AAD",
        "dumps": dumps_stats,
        "wal": wal_stats,
        "media": media_stats,
    }
    print(f"[offsite-backup] Sync summary: {summary}")
    return summary


def main() -> None:
    if len(sys.argv) >= 5 and sys.argv[1] == "decrypt":
        enc_path = Path(sys.argv[2])
        out_path = Path(sys.argv[3])
        aad = sys.argv[4]
        key = parse_backup_encryption_key(os.environ.get("BACKUP_ENCRYPTION_KEY", ""))
        plaintext = decrypt_backup_bytes(enc_path.read_bytes(), key, aad=aad)
        out_path.write_bytes(plaintext)
        print(f"[offsite-backup] Decrypted {enc_path} -> {out_path} ({len(plaintext)} bytes)")
        return
    run_offsite_sync()


if __name__ == "__main__":
    main()
