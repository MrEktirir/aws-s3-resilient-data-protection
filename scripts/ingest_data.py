import hashlib
import json
import subprocess
from pathlib import Path

import boto3

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
INFRA_DIR = ROOT_DIR / "infrastructure"

PROFILE = "s3-resilient"
REGION = "eu-central-1"


def get_bucket_name():
    return subprocess.check_output(
        ["terraform", "output", "-raw", "primary_bucket_name"],
        cwd=INFRA_DIR,
        text=True,
    ).strip()


def load_manifest():
    return json.loads(
        (DATA_DIR / "manifest.json").read_text(
            encoding="utf-8"
        )
    )


def upload_object(s3, bucket, item):
    file_path = DATA_DIR / item["key"]
    content = file_path.read_bytes()

    checksum = hashlib.sha256(content).hexdigest()

    if checksum != item["sha256"]:
        raise ValueError(
            f"Checksum mismatch: {item['key']}"
        )

    s3.put_object(
        Bucket=bucket,
        Key=item["key"],
        Body=content,
        ContentType="application/json",
        Metadata={
            "sha256": checksum,
        },
    )

    print(f"[UPLOADED] {item['key']}")


def main():
    bucket = get_bucket_name()
    manifest = load_manifest()

    session = boto3.Session(profile_name=PROFILE)

    s3 = session.client(
        "s3",
        region_name=REGION,
    )

    print(f"Target bucket: {bucket}\n")

    for item in manifest:
        upload_object(s3, bucket, item)

    print(f"\nTotal uploaded: {len(manifest)}")


if __name__ == "__main__":
    main()