import json
import subprocess

from datetime import datetime, timezone
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parent.parent
INFRA = ROOT / "infrastructure"

session = boto3.Session(profile_name="s3-resilient")

outputs = json.loads(subprocess.check_output(
    ["terraform", "output", "-json"],
    cwd=INFRA,
    text=True
))

PRIMARY = outputs["primary_bucket_name"]["value"]
SRR = outputs["srr_bucket_name"]["value"]
DR = outputs["dr_bucket_name"]["value"]
AUDIT = outputs["audit_bucket_name"]["value"]

buckets = {
    PRIMARY: "eu-central-1",
    SRR: "eu-central-1",
    DR: "eu-west-1",
    AUDIT: "eu-central-1"
}

clients = {
    bucket: session.client("s3", region_name=region)
    for bucket, region in buckets.items()
}


def inventory(client, bucket):
    versions = []
    markers = []

    for page in client.get_paginator(
        "list_object_versions"
    ).paginate(Bucket=bucket):
        versions.extend(page.get("Versions", []))
        markers.extend(page.get("DeleteMarkers", []))

    return versions, markers


# Check retention before destructive operations.

for bucket in (PRIMARY, SRR, DR):
    client = clients[bucket]
    versions, markers = inventory(client, bucket)

    for obj in versions:
        head = client.head_object(
            Bucket=bucket,
            Key=obj["Key"],
            VersionId=obj["VersionId"]
        )

        retention = head.get("ObjectLockRetainUntilDate")

        if (
            head.get("ObjectLockMode") == "COMPLIANCE"
            and retention
            and retention > datetime.now(timezone.utc)
        ):
            raise RuntimeError(
                f"Active compliance retention: "
                f"{bucket}/{obj['Key']} until {retention}"
            )

    print(f"Retention preflight PASS: {bucket}")

# Remove trail and replication through Terraform.

subprocess.run(
    [
        "terraform", "destroy",
        "-target=aws_cloudtrail.audit",
        "-target=aws_s3_bucket_replication_configuration.primary",
        "-auto-approve"
    ],
    cwd=INFRA,
    check=True
)

report = {}

for bucket, client in clients.items():
    deleted_versions = 0
    deleted_markers = 0
    removed_holds = 0

    if bucket == AUDIT:
        keys = []

        for page in client.get_paginator(
            "list_objects_v2"
        ).paginate(Bucket=bucket):
            keys.extend(
                obj["Key"] for obj in page.get("Contents", [])
            )

        for key in keys:
            client.delete_object(Bucket=bucket, Key=key)
            deleted_versions += 1

    else:
        versions, markers = inventory(client, bucket)

        for obj in versions:
            args = {
                "Bucket": bucket,
                "Key": obj["Key"],
                "VersionId": obj["VersionId"]
            }

            head = client.head_object(**args)

            if head.get("ObjectLockLegalHoldStatus") == "ON":
                client.put_object_legal_hold(
                    **args,
                    LegalHold={"Status": "OFF"}
                )

                removed_holds += 1

            if head.get("ObjectLockMode") == "GOVERNANCE":
                args["BypassGovernanceRetention"] = True

            client.delete_object(**args)
            deleted_versions += 1

        for marker in markers:
            client.delete_object(
                Bucket=bucket,
                Key=marker["Key"],
                VersionId=marker["VersionId"]
            )

            deleted_markers += 1

    remaining_versions, remaining_markers = inventory(
        client, bucket
    )

    remaining_objects = client.list_objects_v2(
        Bucket=bucket,
        MaxKeys=1
    ).get("KeyCount", 0)

    if (
        remaining_versions
        or remaining_markers
        or remaining_objects
    ):
        raise RuntimeError(f"Bucket not empty: {bucket}")

    report[bucket] = {
        "deleted_objects_or_versions": deleted_versions,
        "deleted_markers": deleted_markers,
        "removed_legal_holds": removed_holds,
        "empty": True
    }

    print(
        f"CLEANUP PASS: {bucket} | "
        f"versions={deleted_versions} | "
        f"markers={deleted_markers} | "
        f"holds={removed_holds}"
    )

    (ROOT / "reports" / "final_cleanup.json").write_text(
        json.dumps(report, indent=2)
    )
