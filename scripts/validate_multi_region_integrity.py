
import base64
import hashlib
import json
import time

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import boto3
from botocore.exceptions import ClientError


PROFILE = "s3-resilient"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REPORT_DIR = PROJECT_ROOT / "reports"
MANIFEST_PATH = REPORT_DIR / "backfill_manifest.json"

EXPECTED_COUNT = 30
TIMEOUT = 300
POLL_INTERVAL = 2

TARGETS = {
    "primary": {
        "bucket": "resilient-primary-ad0e25ff",
        "region": "eu-central-1",
        "expected_status": "COMPLETED"
    },
    "srr": {
        "bucket": "resilient-srr-ad0e25ff",
        "region": "eu-central-1",
        "expected_status": "REPLICA"
    },
    "crr": {
        "bucket": "resilient-dr-ad0e25ff",
        "region": "eu-west-1",
        "expected_status": "REPLICA"
    }
}

session = boto3.Session(profile_name=PROFILE)

clients = {
    name: session.client(
        "s3",
        region_name=config["region"]
    )
    for name, config in TARGETS.items()
}


def load_manifest():
    manifest = json.loads(
        MANIFEST_PATH.read_text(encoding="utf-8")
    )

    objects = manifest["objects"]

    if (
        len(objects) != EXPECTED_COUNT
        or len({obj["key"] for obj in objects})
        != EXPECTED_COUNT
        or any(obj["status"] != "PASS" for obj in objects)
    ):
        raise RuntimeError(
            "Manifest is incomplete or contains failures."
        )

    return objects


def validate_object(target, expected):
    client = clients[target]
    config = TARGETS[target]

    bucket = config["bucket"]
    key = expected["key"]
    version_id = expected["new_version_id"]

    start = time.monotonic()

    while time.monotonic() - start < TIMEOUT:
        try:
            head = client.head_object(
                Bucket=bucket,
                Key=key,
                ChecksumMode="ENABLED"
            )

            replication_status = head.get(
                "ReplicationStatus"
            )

            if replication_status == "FAILED":
                return {
                    "target": target,
                    "key": key,
                    "status": "FAIL",
                    "error": "Replication failed"
                }

            if (
                head.get("VersionId") != version_id
                or replication_status
                != config["expected_status"]
            ):
                time.sleep(POLL_INTERVAL)
                continue

            response = client.get_object(
                Bucket=bucket,
                Key=key,
                VersionId=version_id,
                ChecksumMode="ENABLED"
            )

            with response["Body"] as stream:
                data = stream.read()

            digest = hashlib.sha256(data).digest()

            actual_hex = digest.hex()
            actual_base64 = base64.b64encode(
                digest
            ).decode("utf-8")

            checks = {
                "version": (
                    response.get("VersionId")
                    == version_id
                ),
                "content_size": (
                    len(data)
                    == expected["size_bytes"]
                ),
                "content_sha256": (
                    actual_hex
                    == expected["sha256_hex"]
                ),
                "s3_checksum": (
                    head.get("ChecksumSHA256")
                    == actual_base64
                    == expected["sha256_base64"]
                ),
                "metadata_sha256": (
                    response.get("Metadata", {}).get("sha256")
                    == expected["sha256_hex"]
                ),
                "encryption": (
                    head.get("ServerSideEncryption")
                    == "AES256"
                ),
                "replication_status": (
                    replication_status
                    == config["expected_status"]
                )
            }

            return {
                "target": target,
                "key": key,
                "version_id": version_id,
                "size_bytes": len(data),
                "sha256": actual_hex,
                "checks": checks,
                "status": (
                    "PASS"
                    if all(checks.values())
                    else "FAIL"
                )
            }

        except ClientError as error:
            code = error.response["Error"]["Code"]

            if code not in (
                "404",
                "NotFound",
                "NoSuchKey",
                "NoSuchVersion"
            ):
                return {
                    "target": target,
                    "key": key,
                    "status": "ERROR",
                    "error": str(error)
                }

        time.sleep(POLL_INTERVAL)

    return {
        "target": target,
        "key": key,
        "status": "TIMEOUT"
    }


def safe_validate(target, expected):
    try:
        return validate_object(target, expected)
    except Exception as error:
        return {
            "target": target,
            "key": expected["key"],
            "status": "ERROR",
            "error": str(error)
        }


def main():
    objects = load_manifest()
    results = []

    start = time.monotonic()

    print("=" * 65)
    print("S3 MULTI-REGION DATA INTEGRITY VALIDATION")
    print("=" * 65)

    print(f"Manifest objects: {len(objects)}")
    print(f"Targets: {len(TARGETS)}")
    print(f"Expected validations: {len(objects) * len(TARGETS)}")
    print()

    with ThreadPoolExecutor(max_workers=3) as executor:
        for index, expected in enumerate(objects, start=1):

            futures = {
                target: executor.submit(
                    safe_validate,
                    target,
                    expected
                )
                for target in TARGETS
            }

            object_results = {
                target: future.result()
                for target, future in futures.items()
            }

            results.extend(object_results.values())

            print(
                f"[{index:02d}/{len(objects)}] "
                f"{expected['key']} | "
                f"Primary: {object_results['primary']['status']} | "
                f"SRR: {object_results['srr']['status']} | "
                f"CRR: {object_results['crr']['status']}"
            )

    summary = {}

    print("\n" + "=" * 65)
    print("VALIDATION SUMMARY")
    print("=" * 65)

    for target in TARGETS:
        target_results = [
            result for result in results
            if result["target"] == target
        ]

        passed = sum(
            result["status"] == "PASS"
            for result in target_results
        )

        summary[target] = {
            "total": len(target_results),
            "passed": passed,
            "failed": len(target_results) - passed
        }

        print(
            f"{target.upper():<10} "
            f"{passed}/{len(target_results)} PASS"
        )

    passed = sum(
        result["status"] == "PASS"
        for result in results
    )

    failed = len(results) - passed

    checks_passed = sum(
        sum(result.get("checks", {}).values())
        for result in results
    )

    expected_checks = len(objects) * len(TARGETS) * 7

    duration = round(time.monotonic() - start, 3)

    print(f"\nTotal validations: {len(results)}")
    print(f"Passed: {passed}")
    print(f"Failed: {failed}")
    print(f"Individual checks: {checks_passed}/{expected_checks}")
    print(f"Duration: {duration}s")

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "manifest": str(MANIFEST_PATH),
        "summary": summary,
        "total_validations": len(results),
        "passed": passed,
        "failed": failed,
        "individual_checks_passed": checks_passed,
        "individual_checks_expected": expected_checks,
        "duration_seconds": duration,
        "results": results
    }

    report_path = REPORT_DIR / "multi_region_integrity.json"

    report_path.write_text(
        json.dumps(report, indent=2),
        encoding="utf-8"
    )

    print(f"Report saved: {report_path}")
    print(f"Validation status: {'PASS' if failed == 0 else 'FAIL'}")

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
