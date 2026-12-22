
import base64
import hashlib
import json
import time

from datetime import datetime, timezone
from pathlib import Path

import boto3


PROFILE = "s3-resilient"
REGION = "eu-central-1"
PRIMARY_BUCKET = "resilient-primary-ad0e25ff"

PREFIXES = ["sales/", "finance/", "operations/"]
EXPECTED_COUNT = 30

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REPORT_DIR = PROJECT_ROOT / "reports"

session = boto3.Session(profile_name=PROFILE)
s3 = session.client("s3", region_name=REGION)


def discover_objects():
    paginator = s3.get_paginator("list_objects_v2")
    objects = []

    for prefix in PREFIXES:
        for page in paginator.paginate(
            Bucket=PRIMARY_BUCKET,
            Prefix=prefix
        ):
            objects.extend(
                obj["Key"]
                for obj in page.get("Contents", [])
            )

    return sorted(objects)


def backfill_object(key):
    source = s3.get_object(
        Bucket=PRIMARY_BUCKET,
        Key=key
    )

    with source["Body"] as stream:
        data = stream.read()

    old_version_id = source.get("VersionId", "null")

    digest = hashlib.sha256(data).digest()
    checksum_base64 = base64.b64encode(digest).decode("utf-8")
    checksum_hex = digest.hex()

    tags = s3.get_object_tagging(
        Bucket=PRIMARY_BUCKET,
        Key=key,
        VersionId=old_version_id
    )["TagSet"]

    metadata = dict(source.get("Metadata", {}))
    metadata["sha256"] = checksum_hex

    if (
        source.get("ObjectLockMode")
        or source.get("ObjectLockLegalHoldStatus") == "ON"
    ):
        raise RuntimeError(
            f"Protected object requires separate handling: {key}"
        )

    from urllib.parse import urlencode

    arguments = {
        "Bucket": PRIMARY_BUCKET,
        "Key": key,
        "Body": data,
        "ContentType": source.get(
            "ContentType",
            "application/octet-stream"
        ),
        "Metadata": metadata,
        "ChecksumAlgorithm": "SHA256",
        "ChecksumSHA256": checksum_base64,
        "IfMatch": source["ETag"]
    }

    if tags:
        arguments["Tagging"] = urlencode({
            tag["Key"]: tag["Value"]
            for tag in tags
        })

    response = s3.put_object(**arguments)

    new_version_id = response["VersionId"]

    if new_version_id == old_version_id:
        raise RuntimeError(
            f"New version was not created: {key}"
        )

    verification = s3.head_object(
        Bucket=PRIMARY_BUCKET,
        Key=key,
        VersionId=new_version_id,
        ChecksumMode="ENABLED"
    )

    checksum_valid = (
        verification.get("ChecksumSHA256")
        == checksum_base64
    )

    size_valid = (
        verification["ContentLength"] == len(data)
    )

    return {
        "key": key,
        "old_version_id": old_version_id,
        "new_version_id": new_version_id,
        "size_bytes": len(data),
        "sha256_hex": checksum_hex,
        "sha256_base64": checksum_base64,
        "checksum_valid": checksum_valid,
        "size_valid": size_valid,
        "replication_status": verification.get(
            "ReplicationStatus"
        ),
        "status": (
            "PASS"
            if checksum_valid and size_valid
            else "FAIL"
        )
    }


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    keys = discover_objects()

    print("=" * 60)
    print("S3 EXISTING DATA BACKFILL")
    print("=" * 60)

    print(f"Discovered objects: {len(keys)}")

    if len(keys) != EXPECTED_COUNT:
        raise RuntimeError(
            f"Expected {EXPECTED_COUNT} objects, "
            f"found {len(keys)}. Backfill aborted."
        )

    results = []
    start_time = time.monotonic()

    for index, key in enumerate(keys, start=1):
        try:
            result = backfill_object(key)

            print(
                f"[{index:02d}/{len(keys)}] "
                f"{result['status']} | "
                f"{key} | "
                f"Replication: "
                f"{result['replication_status']}"
            )

        except Exception as error:
            result = {
                "key": key,
                "status": "ERROR",
                "error": str(error)
            }

            print(
                f"[{index:02d}/{len(keys)}] "
                f"ERROR | {key} | {error}"
            )

        results.append(result)

    successful = sum(
        result["status"] == "PASS"
        for result in results
    )

    total_bytes = sum(
        result.get("size_bytes", 0)
        for result in results
        if result["status"] == "PASS"
    )

    duration = round(
        time.monotonic() - start_time, 3
    )

    report = {
        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "primary_bucket": PRIMARY_BUCKET,
        "total_objects": len(keys),
        "successful": successful,
        "unsuccessful": len(keys) - successful,
        "total_bytes": total_bytes,
        "duration_seconds": duration,
        "objects": results
    }

    report_path = REPORT_DIR / "backfill_manifest.json"

    report_path.write_text(
        json.dumps(report, indent=2),
        encoding="utf-8"
    )

    print("\n" + "=" * 60)
    print("BACKFILL SUMMARY")
    print("=" * 60)

    print(f"Total objects: {len(keys)}")
    print(f"Successful: {successful}")
    print(f"Unsuccessful: {len(keys) - successful}")
    print(f"Total bytes: {total_bytes}")
    print(f"Duration: {duration}s")
    print(f"Manifest: {report_path}")

    all_passed = successful == EXPECTED_COUNT

    print(
        f"Backfill status: "
        f"{'PASS' if all_passed else 'FAIL'}"
    )

    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
