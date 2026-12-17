"""Generate SeaweedFS S3 identity JSON and idempotently create public/private buckets."""

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import boto3
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError


def write_s3_config(dest_path: str) -> None:
    access_key = os.environ["S3_ACCESS_KEY_ID"]
    secret_key = os.environ["S3_SECRET_ACCESS_KEY"]
    public_bucket = os.environ.get("S3_BUCKET_PUBLIC_PORTFOLIOS", "mc-public-portfolios")

    config = {
        "identities": [
            {
                "name": "maancamera_backend",
                "credentials": [
                    {
                        "accessKey": access_key,
                        "secretKey": secret_key,
                    }
                ],
                "actions": ["Admin", "Read", "Write", "List", "Tagging"],
            },
            {
                "name": "anonymous",
                "credentials": [],
                "actions": [f"Read:{public_bucket}"],
            },
        ]
    }
    target = Path(dest_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    os.chmod(target, 0o644)
    print(f"[seaweedfs_init] Wrote S3 config to {target}")


def init_buckets() -> None:
    endpoint = os.environ.get("S3_ENDPOINT_URL", "http://seaweedfs:8333")
    access_key = os.environ["S3_ACCESS_KEY_ID"]
    secret_key = os.environ["S3_SECRET_ACCESS_KEY"]
    region = os.environ.get("S3_REGION", "ap-south-1")
    public_bucket = os.environ.get("S3_BUCKET_PUBLIC_PORTFOLIOS", "mc-public-portfolios")
    private_bucket = os.environ.get("S3_BUCKET_PRIVATE_UPLOADS", "mc-private-originals")

    deadline = time.monotonic() + 120.0
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(endpoint, timeout=2.0):
                break
        except urllib.error.HTTPError:
            # 403/400 from S3 root indicates S3 HTTP listener is ready
            break
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            last_err = exc
            time.sleep(1.5)
    else:
        raise RuntimeError(f"Timed out waiting for SeaweedFS S3 endpoint at {endpoint}: {last_err!r}")

    s3 = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=region,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )

    for bucket in (public_bucket, private_bucket):
        for attempt in range(1, 26):
            try:
                s3.create_bucket(Bucket=bucket)
                print(f"[seaweedfs_init] Created bucket '{bucket}'")
                break
            except ClientError as exc:
                code = exc.response.get("Error", {}).get("Code", "")
                if code in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
                    print(f"[seaweedfs_init] Bucket '{bucket}' already exists")
                    break
                if attempt == 25:
                    raise
                time.sleep(2.0)
            except (BotoCoreError, OSError, TimeoutError):
                if attempt == 25:
                    raise
                time.sleep(2.0)

    public_policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "PublicReadProcessedPortfoliosOnly",
                "Effect": "Allow",
                "Principal": "*",
                "Action": "s3:GetObject",
                "Resource": f"arn:aws:s3:::{public_bucket}/public/processed/*",
            }
        ],
    }
    try:
        s3.put_bucket_policy(Bucket=public_bucket, Policy=json.dumps(public_policy))
        print(f"[seaweedfs_init] Applied processed-only public read policy on '{public_bucket}'")
    except (ClientError, BotoCoreError) as exc:
        print(f"[seaweedfs_init] Note: put_bucket_policy skipped ({exc}); using -s3.config ACLs")


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("Usage: seaweedfs_init.py <write-config <path> | init-buckets>")
    cmd = sys.argv[1]
    if cmd == "write-config":
        if len(sys.argv) != 3:
            raise SystemExit("Usage: seaweedfs_init.py write-config <path>")
        write_s3_config(sys.argv[2])
    elif cmd == "init-buckets":
        init_buckets()
    else:
        raise SystemExit(f"Unknown command: {cmd}")


if __name__ == "__main__":
    main()
