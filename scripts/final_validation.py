import base64
import gzip
import hashlib
import json
import subprocess
import time
import uuid

from datetime import datetime, timezone, timedelta
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reports"

session = boto3.Session(profile_name="s3-resilient")

outputs = json.loads(subprocess.check_output(
    ["terraform", "output", "-json"],
    cwd=ROOT / "infrastructure",
    text=True
))

PRIMARY = outputs["primary_bucket_name"]["value"]
SRR = outputs["srr_bucket_name"]["value"]
DR = outputs["dr_bucket_name"]["value"]
AUDIT = outputs["audit_bucket_name"]["value"]

source = session.client("s3", region_name="eu-central-1")
srr = session.client("s3", region_name="eu-central-1")
dr = session.client("s3", region_name="eu-west-1")

run_id = uuid.uuid4().hex[:12]
key = f"replication-tests/final/{run_id}.json"

started = datetime.now(timezone.utc)
report = {"run_id": run_id, "started": started.isoformat()}

report_path = REPORTS / f"final_validation_{run_id}.json"


def save():
    report_path.write_text(
        json.dumps(report, indent=2, default=str)
    )


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def missing(error):
    return error.response["Error"]["Code"] in {
        "404", "NotFound", "NoSuchKey", "NoSuchVersion"
    }


def wait_for(function, timeout=300, interval=2):
    start = time.monotonic()

    while time.monotonic() - start < timeout:
        if function():
            return round(time.monotonic() - start, 3)
        time.sleep(interval)

    raise TimeoutError("Validation timeout")


def read(client, bucket, object_key, version=None):
    args = {"Bucket": bucket, "Key": object_key}

    if version is not None:
        args["VersionId"] = version

    response = client.get_object(**args)

    with response["Body"] as body:
        return body.read()


def absent(client, bucket, object_key, version=None):
    args = {"Bucket": bucket, "Key": object_key}

    if version is not None:
        args["VersionId"] = version

    try:
        client.head_object(**args)
        return False
    except ClientError as error:
        if missing(error):
            return True
        raise


def replica_ready(client, bucket, version, digest):
    try:
        response = client.head_object(
            Bucket=bucket,
            Key=key,
            VersionId=version,
            ChecksumMode="ENABLED"
        )

        return (
            response.get("ReplicationStatus") == "REPLICA"
            and response.get("ChecksumSHA256") == digest
        )

    except ClientError as error:
        if missing(error):
            return False
        raise


try:
    print("\n=== REPLICATION VALIDATION ===")

    payload = json.dumps({
        "run_id": run_id,
        "category": "critical-business-data",
        "amount": 12500
    }).encode()

    digest = base64.b64encode(
        hashlib.sha256(payload).digest()
    ).decode()

    start = time.monotonic()

    uploaded = source.put_object(
        Bucket=PRIMARY,
        Key=key,
        Body=payload,
        ContentType="application/json",
        ChecksumAlgorithm="SHA256",
        ChecksumSHA256=digest
    )

    version = uploaded["VersionId"]
    observed = {}

    def check_replicas():
        for name, client, bucket in [
            ("SRR", srr, SRR),
            ("CRR", dr, DR)
        ]:
            if name not in observed:
                if replica_ready(client, bucket, version, digest):
                    observed[name] = round(
                        time.monotonic() - start, 3
                    )

        return len(observed) == 2

    wait_for(check_replicas)

    report["replication_observation_seconds"] = observed

    require(read(srr, SRR, key, version) == payload,
            "SRR content mismatch")

    require(read(dr, DR, key, version) == payload,
            "CRR content mismatch")

    print("Replication and integrity: PASS", observed)

    # --------------------------------------------------
    # Accidental deletion and Delete Marker isolation
    # --------------------------------------------------

    print("\n=== DELETE MARKER TEST ===")

    deleted = source.delete_object(
        Bucket=PRIMARY,
        Key=key
    )

    marker = deleted["VersionId"]

    require(deleted.get("DeleteMarker"), "No Delete Marker")

    require(absent(source, PRIMARY, key),
            "Primary object remains visible")

    def srr_marker_exists():
        response = srr.list_object_versions(
            Bucket=SRR,
            Prefix=key
        )

        return any(
            item["Key"] == key
            and item["VersionId"] == marker
            and item["IsLatest"]
            for item in response.get("DeleteMarkers", [])
        )

    wait_for(srr_marker_exists)

    require(absent(srr, SRR, key),
            "SRR object remains visible")

    require(read(dr, DR, key) == payload,
            "DR object unavailable")

    report["delete_marker_isolation"] = "PASS"

    print("Primary hidden: PASS")
    print("SRR hidden: PASS")
    print("CRR remains readable: PASS")

    # --------------------------------------------------
    # Permanent deletion of disposable test version
    # --------------------------------------------------

    print("\n=== PERMANENT DELETION TEST ===")

    source.delete_object(
        Bucket=PRIMARY,
        Key=key,
        VersionId=version
    )

    require(absent(source, PRIMARY, key, version),
            "Source version still exists")

    require(read(srr, SRR, key, version) == payload,
            "SRR version lost")

    require(read(dr, DR, key, version) == payload,
            "CRR version lost")

    report["permanent_deletion_isolation"] = "PASS"

    print("Permanent deletion isolation: PASS")

    # --------------------------------------------------
    # Disaster Recovery: read business data only from DR
    # --------------------------------------------------

    print("\n=== DISASTER RECOVERY ===")

    manifest = json.loads(
        (REPORTS / "backfill_manifest.json").read_text()
    )

    objects = manifest["objects"]

    require(len(objects) == 30, "Unexpected manifest size")

    require(len({obj["key"] for obj in objects}) == 30,
            "Duplicate manifest keys")

    require(all(obj["status"] == "PASS" for obj in objects),
            "Manifest contains unsuccessful objects")

    recovery_dir = REPORTS / f"recovered_{run_id}"
    recovery_dir.mkdir(exist_ok=True)

    recovery_start = time.monotonic()
    recovered = []

    for obj in objects:
        object_key = obj["key"]

        require(
            object_key.startswith(
                ("sales/", "finance/", "operations/")
            ) and ".." not in Path(object_key).parts,
            "Unexpected object key"
        )

        data = read(
            dr,
            DR,
            object_key,
            obj["new_version_id"]
        )

        require(
            hashlib.sha256(data).hexdigest()
            == obj["sha256_hex"],
            f"Checksum mismatch: {object_key}"
        )

        require(
            len(data) == obj["size_bytes"],
            f"Size mismatch: {object_key}"
        )

        destination = recovery_dir / object_key
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)

        recovered.append(object_key)

        print(f"RECOVERED: {object_key}")

    elapsed = round(time.monotonic() - recovery_start, 3)

    report["disaster_recovery"] = {
        "recovered_objects": len(recovered),
        "expected_objects": 30,
        "recovered_bytes": sum(
            obj["size_bytes"] for obj in objects
        ),
        "missing_manifest_objects": 0,
        "observed_recovery_seconds": elapsed,
        "checksum_validation": "PASS",
        "source_bucket_used_for_recovery": False
    }

    print(f"Recovered: {len(recovered)}/30")
    print(f"Recovery duration: {elapsed}s")

    # --------------------------------------------------
    # Restore test object from DR to Primary
    # --------------------------------------------------

    restored = source.put_object(
        Bucket=PRIMARY,
        Key=key,
        Body=read(dr, DR, key, version),
        ContentType="application/json",
        ChecksumAlgorithm="SHA256",
        ChecksumSHA256=digest
    )

    require(
        read(source, PRIMARY, key, restored["VersionId"])
        == payload,
        "Source restoration failed"
    )

    wait_for(lambda: (
        replica_ready(
            srr, SRR, restored["VersionId"], digest
        )
        and replica_ready(
            dr, DR, restored["VersionId"], digest
        )
    ))

    report["source_restoration"] = "PASS"
    report["dr_status"] = "PASS"

    save()

    # --------------------------------------------------
    # Monitoring and audit delivery
    # --------------------------------------------------

    print("\n=== MONITORING AND AUDIT ===")
    print("Waiting up to 10 minutes for telemetry...")

    trail = session.client(
        "cloudtrail",
        region_name="eu-central-1"
    )

    report["cloudtrail_logging"] = trail.get_trail_status(
        Name="s3-resilient-audit"
    ).get("IsLogging", False)

    metrics = {}
    alarms = {}
    audit_events = {}
    inspected_logs = set()

    targets = [
        ("srr", "eu-central-1", SRR, "same-region-replication"),
        ("crr", "eu-west-1", DR, "cross-region-replication")
    ]

    deadline = time.monotonic() + 600

    while True:
        for name, region, bucket, rule in targets:
            cw = session.client(
                "cloudwatch",
                region_name=region
            )

            dimensions = [
                {"Name": "SourceBucket", "Value": PRIMARY},
                {"Name": "DestinationBucket", "Value": bucket},
                {"Name": "RuleId", "Value": rule}
            ]

            metrics.setdefault(name, {})

            for metric, statistic in [
                ("ReplicationLatency", "Maximum"),
                ("BytesPendingReplication", "Maximum"),
                ("OperationsPendingReplication", "Maximum"),
                ("OperationsFailedReplication", "Sum")
            ]:
                response = cw.get_metric_statistics(
                    Namespace="AWS/S3",
                    MetricName=metric,
                    Dimensions=dimensions,
                    StartTime=started - timedelta(minutes=5),
                    EndTime=datetime.now(timezone.utc),
                    Period=60,
                    Statistics=[statistic]
                )

                metrics[name][metric] = response.get(
                    "Datapoints", []
                )

            response = cw.describe_alarms(
                AlarmNames=[
                    f"s3-resilient-{name}-latency",
                    f"s3-resilient-{name}-failures"
                ]
            )

            alarms[name] = [
                {
                    "name": alarm["AlarmName"],
                    "state": alarm["StateValue"]
                }
                for alarm in response.get("MetricAlarms", [])
            ]

        paginator = source.get_paginator("list_objects_v2")

        for page in paginator.paginate(
            Bucket=AUDIT,
            Prefix="AWSLogs/"
        ):
            for obj in page.get("Contents", []):
                log_key = obj["Key"]

                if (
                    log_key in inspected_logs
                    or "/CloudTrail/" not in log_key
                    or not log_key.endswith(".json.gz")
                ):
                    continue

                records = json.loads(
                    gzip.decompress(
                        read(source, AUDIT, log_key)
                    )
                )

                inspected_logs.add(log_key)

                for event in records.get("Records", []):
                    parameters = event.get(
                        "requestParameters"
                    ) or {}

                    if run_id in str(parameters.get("key", "")):
                        event_id = event.get("eventID")

                        audit_events[event_id] = {
                            "event": event.get("eventName"),
                            "region": event.get("awsRegion"),
                            "time": event.get("eventTime"),
                            "bucket": parameters.get("bucketName"),
                            "error": event.get("errorCode")
                        }

        metric_ready = all(
            metrics.get(name, {}).get("ReplicationLatency")
            for name in ("srr", "crr")
        )

        event_types = {
            event["event"]
            for event in audit_events.values()
            if not event["error"]
        }

        audit_ready = {
            "PutObject", "GetObject", "DeleteObject"
        }.issubset(event_types)

        print(
            f"Metrics ready: {metric_ready} | "
            f"Audit events: {len(audit_events)}"
        )

        if metric_ready and audit_ready:
            break

        if time.monotonic() >= deadline:
            break

        time.sleep(30)

    report["metrics"] = metrics
    report["alarms"] = alarms
    report["audit_events"] = list(audit_events.values())
    report["audit_status"] = "PASS" if audit_ready else "PARTIAL"

    report["monitoring_status"] = (
        "PASS"
        if metric_ready
        and audit_ready
        and report["cloudtrail_logging"]
        and all(len(alarms[name]) == 2 for name in ("srr", "crr"))
        else "PARTIAL"
    )

    report["limitations"] = [
        "Simulated outage, not an actual regional outage.",
        "Replication observation includes polling and API latency.",
        "No guaranteed RPO established.",
        "Recovery time covers 30 manifest objects only.",
        "Alarm state transitions were not deliberately induced.",
        "CloudTrail digest validation was not performed."
    ]

    print("\n=== FINAL VALIDATION SUMMARY ===")
    print("Phase 8 monitoring:", report["monitoring_status"])
    print("Phase 8 audit:", report["audit_status"])
    print("Phase 9 DR:", report["dr_status"])
    print("Recovered objects: 30/30")
    print("SHA-256 validation: PASS")
    print("Recovery duration:", elapsed, "seconds")
    print("Replication observations:", observed)

except Exception as error:
    report["error"] = str(error)
    raise

finally:
    save()
    print(f"Report: {report_path}")
