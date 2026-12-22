# AWS S3 Resilient Data Protection & Disaster Recovery

An infrastructure-as-code project demonstrating versioned,
immutable, replicated, and recoverable enterprise data
storage using Amazon S3, Terraform, and Python.

## Business Problem

Enterprise data platforms must protect critical business
records against:

- Accidental object deletion
- Corrupted data caused by faulty processing pipelines
- Permanent deletion of historical object versions
- Unauthorized modification of protected records
- Regional infrastructure disruptions
- Undetected replication failures

This project implements and experimentally evaluates
a multi-region data protection architecture.

## Architecture

```mermaid
flowchart TD
    A[Python Data Generator] --> B[Boto3 Ingestion]
    B --> C

    subgraph Frankfurt["Frankfurt - eu-central-1"]
        C[Primary S3 Bucket]
        D[Same-Region Replica]
        C -->|SRR| D
    end

    subgraph Ireland["Ireland - eu-west-1"]
        E[Disaster Recovery Bucket]
    end

    C -->|CRR| E

    C --> F[Versioning and Object Lock]
    D --> G[Versioning and Object Lock]
    E --> H[Versioning and Object Lock]

    C --> I[CloudWatch Replication Metrics]
    D --> I
    E --> I

    C --> J[CloudTrail Data Events]
    D --> J
    E --> J
    J --> K[Audit S3 Bucket]

    E --> L[Python Recovery and Integrity Validation]
    L -->|Restore| C
```

## Technology Stack

| Technology | Purpose |
|---|---|
| Amazon S3 | Primary and replicated object storage |
| S3 Versioning | Historical object recovery |
| S3 Object Lock | Retention and legal hold protection |
| S3 SRR | Same-region replication |
| S3 CRR | Cross-region replication |
| AWS IAM | Replication and deployment authorization |
| AWS IAM Identity Center | Temporary developer credentials |
| Amazon CloudWatch | Replication monitoring |
| AWS CloudTrail | Object-level auditing |
| Terraform | Infrastructure provisioning and teardown |
| Python and Boto3 | Ingestion, testing, recovery and cleanup |
| SHA-256 | Data integrity verification |
| GitHub Codespaces | Development environment |

## Data Protection Features

### Versioning

- Historical object versions
- Recovery from corrupted overwrites
- Delete Marker recovery
- Version-specific object retrieval
- Permanent version deletion experiments

### Object Lock

- Governance retention
- Compliance retention
- Legal Hold
- Governance bypass authorization
- Replication of retention and Legal Hold metadata

### Replication

- Same-region replication in Frankfurt
- Cross-region replication from Frankfurt to Ireland
- Replication status validation
- Existing-object backfill through controlled rewriting
- SHA-256 checksum validation
- Different Delete Marker replication policies

## Delete Marker Strategy

| Destination | Delete Marker Replication |
|---|---|
| Same-region replica | Enabled |
| Cross-region DR replica | Disabled |

This configuration was tested to demonstrate how
a source deletion can hide an object in the primary
and same-region replica while preserving current
read access in the disaster recovery bucket.

## Experimental Results

### Replication Latency

Ten sequential 1 MiB objects were replicated to
both destinations.

| Measurement | SRR | CRR |
|---|---:|---:|
| Minimum | 21.517 s | 21.693 s |
| Maximum | 22.586 s | 22.771 s |
| Mean | 21.746 s | 22.024 s |
| Median | 21.587 s | 21.767 s |

All 20 destination replication validations passed.

These measurements include client-side polling,
upload and API overhead.

### Multi-Region Data Integrity

| Measurement | Result |
|---|---:|
| Business objects | 30 |
| Storage locations | 3 |
| Object validations | 90/90 |
| Individual validation checks | 630/630 |

### Final Disaster Recovery Experiment

| Measurement | Result |
|---|---|
| SRR observation time | 23.233 s |
| CRR observation time | 23.262 s |
| Recovered business objects | 30/30 |
| Recovered bytes | 3,496 |
| Missing manifest objects | 0 |
| Observed recovery duration | 1.147 s |
| SHA-256 validation | PASS |
| Delete Marker isolation | PASS |
| Permanent deletion isolation | PASS |
| Primary restoration | PASS |
| CloudTrail audit validation | PASS |
| Monitoring validation | PASS |

The recovery experiment downloaded and verified
all manifest objects directly from the Ireland
replica without reading the primary bucket.

### CloudWatch Alarm Observations

| Alarm | Observed State |
|---|---|
| SRR latency | OK |
| CRR latency | OK |
| SRR replication failures | INSUFFICIENT_DATA |
| CRR replication failures | INSUFFICIENT_DATA |

Failure alarm transitions were not deliberately induced.

## Infrastructure Security

- S3 Block Public Access
- Bucket Owner Enforced object ownership
- SSE-S3 encryption
- Versioning on all three data buckets
- Object Lock on all three data buckets
- Dedicated S3 replication IAM role
- Scoped replication permissions
- Temporary IAM Identity Center credentials
- Dedicated CloudTrail audit bucket

## Repository Structure

- infrastructure/: Terraform infrastructure definitions
- scripts/: Data generation, ingestion and validation
- data/: Locally generated synthetic datasets
- reports/: Locally generated experimental reports
- requirements.txt: Python dependencies

Generated datasets, raw reports, credentials,
and Terraform state are excluded from version control.

## Getting Started

### Prerequisites

- AWS account
- AWS CLI v2
- Terraform
- Python
- Appropriate IAM permissions
- IAM Identity Center access

### Authentication

```bash
aws configure sso --profile s3-resilient --use-device-code
aws sso login --profile s3-resilient --use-device-code
```

### Install Dependencies

```bash
pip install -r requirements.txt
```

### Provision Infrastructure

Review the Terraform configuration and required
IAM permissions before deployment.

```bash
cd infrastructure
terraform init
terraform validate
terraform plan
terraform apply
```

### Generate and Ingest Data

```bash
cd ..
python scripts/generate_data.py
python scripts/ingest_data.py
```

The original experiment enabled versioning,
Object Lock and replication incrementally.

Deploying the final Terraform configuration
does not reproduce the original experimental
sequence automatically.

Review the scripts, bucket references and
required manifest files before running
individual validation experiments.

## Cleanup

The original deployment was successfully removed.

| Cleanup measurement | Result |
|---|---:|
| Terraform resources destroyed | 32 |
| S3 buckets removed | 4 |
| Objects and object versions removed | 196 |
| Delete Markers removed | 6 |
| Legal Holds removed | 2 |
| Remaining Terraform state resources | 0 |

Object Lock retention must be checked before cleanup.

Active Compliance retention cannot be bypassed.
Legal Holds require explicit removal before
protected versions can be deleted.

The cleanup script permanently deletes project
objects and historical versions. Review it before use.

Temporary project-specific IAM permissions were
restored to their previous configuration.

## Limitations

- The regional outage was simulated.
- All buckets were deployed within one AWS account.
- Cross-account disaster recovery was not implemented.
- No guaranteed RPO was established.
- Recovery duration covers only 30 small manifest objects.
- Production-scale RTO was not measured.
- S3 Replication Time Control was not enabled.
- Existing-object backfill was implemented through
  controlled rewriting rather than S3 Batch Replication.
- Replication failure alarm transitions were not tested.
- CloudTrail digest validation was not performed.
- Some experimental scripts require environment-specific
  bucket references and generated reports.
- Final AWS billing was not independently verified.

## Key Learning Outcomes

- Object versioning and historical recovery
- Immutable storage and retention policies
- Delete Marker semantics
- Same-region and cross-region replication
- Replication IAM authorization
- Replication monitoring and object-level auditing
- Manifest-driven disaster recovery
- Cryptographic data integrity validation
- Safe infrastructure teardown

## License

MIT
