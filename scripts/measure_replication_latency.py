
import base64
import hashlib
import json
import os
import statistics
import time
import uuid

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import boto3
from botocore.exceptions import ClientError


PROFILE = "s3-resilient"

PRIMARY_BUCKET = "resilient-primary-ad0e25ff"
SRR_BUCKET = "resilient-srr-ad0e25ff"
DR_BUCKET = "resilient-dr-ad0e25ff"

TEST_COUNT = 10
OBJECT_SIZE = 1024 * 1024
POLL_INTERVAL = 1
TIMEOUT = 300

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REPORT_DIR = PROJECT_ROOT / "reports"

RUN_ID = uuid.uuid4().hex[:12]

session = boto3.Session(profile_name=PROFILE)

primary_client = session.client("s3", region_name="eu-central-1")
srr_client = session.client("s3", region_name="eu-central-1")
dr_client = session.client("s3", region_name="eu-west-1")


def calculate_checksum(data):
    return base64.b64encode(
        hashlib.sha256(data).digest()
    ).decode("utf-8")


def wait_for_replica(
    client,
    bucket,
    key,
    version_id,
    expected_checksum,
    start_time
):
    attempts = 0

    while time.monotonic() - start_time < TIMEOUT:
        attempts += 1

        try:
            response = client.head_object(
                Bucket=bucket,
                Key=key,
                VersionId=version_id,
                ChecksumMode="ENABLED"
            )

            if response.get("ReplicationStatus") == "REPLICA":
                latency = time.monotonic() - start_time

                checksum_valid = (
                    response.get("ChecksumSHA256")
                    == expected_checksum
                )

                size_valid = (
                    response.get("ContentLength")
                    == OBJECT_SIZE
                )

                version_valid = (
                    response.get("VersionId")
                    == version_id
                )

                return {
                    "status": (
                        "PASS"
                        if checksum_valid
                        and size_valid
                        and version_valid
                        else "FAIL"
                    ),
                    "latency_seconds": round(latency, 3),
                    "checksum_valid": checksum_valid,
                    "size_valid": size_valid,
                    "version_valid": version_valid,
                    "attempts": attempts
                }

        except ClientError as error:
            error_code = error.response["Error"]["Code"]

            if error_code not in (
                "404",
                "NotFound",
                "NoSuchKey",
                "NoSuchVersion"
            ):
                return {
                    "status": "ERROR",
                    "latency_seconds": None,
                    "error": str(error),
                    "attempts": attempts
                }

        time.sleep(POLL_INTERVAL)

    return {
        "status": "TIMEOUT",
        "latency_seconds": None,
        "attempts": attempts
    }


def run_test(test_number):
    key = (
        f"replication-tests/latency/"
        f"{RUN_ID}/object-{test_number:03d}.bin"
    )

    data = os.urandom(OBJECT_SIZE)
    checksum = calculate_checksum(data)

    print(f"\nTest {test_number}/{TEST_COUNT}")
    print(f"Object: {key}")

    start_time = time.monotonic()

    response = primary_client.put_object(
        Bucket=PRIMARY_BUCKET,
        Key=key,
        Body=data,
        ContentType="application/octet-stream",
        ChecksumAlgorithm="SHA256",
        ChecksumSHA256=checksum
    )

    upload_latency = time.monotonic() - start_time
    version_id = response["VersionId"]

    print(f"Upload completed: {upload_latency:.3f}s")

    with ThreadPoolExecutor(max_workers=2) as executor:

        srr_future = executor.submit(
            wait_for_replica,
            srr_client,
            SRR_BUCKET,
            key,
            version_id,
            checksum,
            start_time
        )

        crr_future = executor.submit(
            wait_for_replica,
            dr_client,
            DR_BUCKET,
            key,
            version_id,
            checksum,
            start_time
        )

        srr_result = srr_future.result()
        crr_result = crr_future.result()

    for name, result in [
        ("SRR", srr_result),
        ("CRR", crr_result)
    ]:
        latency = result["latency_seconds"]

        latency_text = (
            f"{latency:.3f}s"
            if latency is not None
            else "N/A"
        )

        print(
            f"{name}: {result['status']} | "
            f"Latency: {latency_text} | "
            f"Attempts: {result['attempts']}"
        )

        if result.get("error"):
            print(result["error"])

    return {
        "test_number": test_number,
        "key": key,
        "version_id": version_id,
        "object_size_bytes": OBJECT_SIZE,
        "checksum_sha256": checksum,
        "upload_latency_seconds": round(upload_latency, 3),
        "srr": srr_result,
        "crr": crr_result
    }


def calculate_statistics(results, target):
    latencies = [
        result[target]["latency_seconds"]
        for result in results
        if result[target]["status"] == "PASS"
    ]

    summary = {
        "total": len(results),
        "successful": len(latencies),
        "unsuccessful": len(results) - len(latencies),
        "min_seconds": None,
        "max_seconds": None,
        "mean_seconds": None,
        "median_seconds": None
    }

    if latencies:
        summary.update({
            "min_seconds": round(min(latencies), 3),
            "max_seconds": round(max(latencies), 3),
            "mean_seconds": round(
                statistics.mean(latencies), 3
            ),
            "median_seconds": round(
                statistics.median(latencies), 3
            )
        })

    return summary


def print_summary(srr_stats, crr_stats):
    print("\n" + "=" * 60)
    print("REPLICATION LATENCY SUMMARY")
    print("=" * 60)

    print(f"{'Metric':<25}{'SRR':>15}{'CRR':>15}")
    print("-" * 55)

    metrics = [
        ("Successful tests", "successful"),
        ("Unsuccessful tests", "unsuccessful"),
        ("Minimum (s)", "min_seconds"),
        ("Maximum (s)", "max_seconds"),
        ("Mean (s)", "mean_seconds"),
        ("Median (s)", "median_seconds")
    ]

    for label, field in metrics:
        srr_value = srr_stats[field]
        crr_value = crr_stats[field]

        print(
            f"{label:<25}"
            f"{str(srr_value):>15}"
            f"{str(crr_value):>15}"
        )

    print("=" * 60)


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    results = []
    experiment_start = time.monotonic()

    print("=" * 60)
    print("S3 MULTI-REGION REPLICATION LATENCY EXPERIMENT")
    print("=" * 60)

    print(f"Run ID: {RUN_ID}")
    print(f"Tests: {TEST_COUNT}")
    print(f"Object size: {OBJECT_SIZE} bytes")
    print(f"Polling interval: {POLL_INTERVAL}s")
    print(f"Timeout: {TIMEOUT}s")

    for test_number in range(1, TEST_COUNT + 1):
        result = run_test(test_number)
        results.append(result)

    srr_stats = calculate_statistics(results, "srr")
    crr_stats = calculate_statistics(results, "crr")

    print_summary(srr_stats, crr_stats)

    total_duration = round(
        time.monotonic() - experiment_start, 3
    )

    report = {
        "run_id": RUN_ID,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "configuration": {
            "test_count": TEST_COUNT,
            "object_size_bytes": OBJECT_SIZE,
            "poll_interval_seconds": POLL_INTERVAL,
            "timeout_seconds": TIMEOUT,
            "primary_bucket": PRIMARY_BUCKET,
            "srr_bucket": SRR_BUCKET,
            "crr_bucket": DR_BUCKET
        },
        "summary": {
            "srr": srr_stats,
            "crr": crr_stats
        },
        "total_duration_seconds": total_duration,
        "results": results
    }

    report_path = (
        REPORT_DIR / f"replication_latency_{RUN_ID}.json"
    )

    report_path.write_text(
        json.dumps(report, indent=2),
        encoding="utf-8"
    )

    print(f"\nTotal duration: {total_duration}s")
    print(f"Report saved: {report_path}")

    all_passed = (
        srr_stats["successful"] == TEST_COUNT
        and crr_stats["successful"] == TEST_COUNT
    )

    print(
        f"Experiment status: "
        f"{'PASS' if all_passed else 'FAIL'}"
    )

    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
