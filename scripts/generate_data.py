import hashlib
import json
import random
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"

random.seed(42)

DATASETS = {
    "sales": 10,
    "finance": 10,
    "operations": 10,
}


def generate_record(category, index):
    return {
        "record_id": f"{category}-{index:03d}",
        "category": category,
        "amount": round(random.uniform(100, 10000), 2),
        "status": "active",
        "version": 1,
    }


def calculate_checksum(content):
    return hashlib.sha256(content).hexdigest()


def main():
    manifest = []

    for category, count in DATASETS.items():
        category_dir = DATA_DIR / category
        category_dir.mkdir(parents=True, exist_ok=True)

        for index in range(1, count + 1):
            record = generate_record(category, index)

            file_path = category_dir / f"record_{index:03d}.json"

            content = json.dumps(
                record,
                indent=2
            ).encode("utf-8")

            file_path.write_bytes(content)

            manifest.append({
                "key": file_path.relative_to(DATA_DIR).as_posix(),
                "sha256": calculate_checksum(content),
                "size_bytes": len(content),
            })

        print(f"{category}: {count} objects generated")

    manifest_path = DATA_DIR / "manifest.json"

    manifest_path.write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8",
    )

    print(f"\nTotal objects: {len(manifest)}")
    print(f"Total bytes: {sum(item['size_bytes'] for item in manifest)}")
    print(f"Manifest: {manifest_path}")


if __name__ == "__main__":
    main()