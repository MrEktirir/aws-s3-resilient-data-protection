data "aws_caller_identity" "monitoring" {}

locals {
  replication_destinations = {
    srr = {
      bucket = aws_s3_bucket.srr.id
      rule   = "same-region-replication"
    }
    crr = {
      bucket = aws_s3_bucket.dr.id
      rule   = "cross-region-replication"
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "replication_latency" {
  for_each = { srr = local.replication_destinations.srr }

  alarm_name          = "s3-resilient-${each.key}-latency"
  alarm_description   = "Replication latency exceeds 60 seconds"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  threshold           = 60
  period              = 60
  statistic           = "Maximum"
  namespace           = "AWS/S3"
  metric_name         = "ReplicationLatency"
  treat_missing_data  = "missing"

  dimensions = {
    SourceBucket      = aws_s3_bucket.primary.id
    DestinationBucket = each.value.bucket
    RuleId            = each.value.rule
  }
}

resource "aws_cloudwatch_metric_alarm" "replication_latency_dr" {
  provider = aws.dr
  for_each = { crr = local.replication_destinations.crr }

  alarm_name          = "s3-resilient-${each.key}-latency"
  alarm_description   = "Replication latency exceeds 60 seconds"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  threshold           = 60
  period              = 60
  statistic           = "Maximum"
  namespace           = "AWS/S3"
  metric_name         = "ReplicationLatency"
  treat_missing_data  = "missing"

  dimensions = {
    SourceBucket      = aws_s3_bucket.primary.id
    DestinationBucket = each.value.bucket
    RuleId            = each.value.rule
  }
}

resource "aws_cloudwatch_metric_alarm" "replication_failures" {
  for_each = { srr = local.replication_destinations.srr }

  alarm_name          = "s3-resilient-${each.key}-failures"
  alarm_description   = "Failed S3 replication operations"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  threshold           = 0
  period              = 60
  statistic           = "Sum"
  namespace           = "AWS/S3"
  metric_name         = "OperationsFailedReplication"
  treat_missing_data  = "missing"

  dimensions = {
    SourceBucket      = aws_s3_bucket.primary.id
    DestinationBucket = each.value.bucket
    RuleId            = each.value.rule
  }
}

resource "aws_cloudwatch_metric_alarm" "replication_failures_dr" {
  provider = aws.dr
  for_each = { crr = local.replication_destinations.crr }

  alarm_name          = "s3-resilient-${each.key}-failures"
  alarm_description   = "Failed S3 replication operations"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  threshold           = 0
  period              = 60
  statistic           = "Sum"
  namespace           = "AWS/S3"
  metric_name         = "OperationsFailedReplication"
  treat_missing_data  = "missing"

  dimensions = {
    SourceBucket      = aws_s3_bucket.primary.id
    DestinationBucket = each.value.bucket
    RuleId            = each.value.rule
  }
}

resource "aws_s3_bucket" "audit" {
  bucket = "resilient-audit-${random_id.bucket_suffix.hex}"

  tags = {
    Project     = "S3 Resilient Data Protection"
    Environment = "Development"
  }
}

resource "aws_s3_bucket_public_access_block" "audit" {
  bucket = aws_s3_bucket.audit.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "audit" {
  bucket = aws_s3_bucket.audit.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "audit" {
  bucket = aws_s3_bucket.audit.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

locals {
  trail_name = "s3-resilient-audit"
  trail_arn  = "arn:aws:cloudtrail:eu-central-1:${data.aws_caller_identity.monitoring.account_id}:trail/${local.trail_name}"
}

resource "aws_s3_bucket_policy" "audit" {
  bucket = aws_s3_bucket.audit.id

  policy = jsonencode({
    Version = "2012-10-17"

    Statement = [
      {
        Sid       = "CloudTrailAclCheck"
        Effect    = "Allow"
        Principal = { Service = "cloudtrail.amazonaws.com" }
        Action    = "s3:GetBucketAcl"
        Resource  = aws_s3_bucket.audit.arn

        Condition = {
          StringEquals = {
            "aws:SourceArn" = local.trail_arn
          }
        }
      },
      {
        Sid       = "CloudTrailWrite"
        Effect    = "Allow"
        Principal = { Service = "cloudtrail.amazonaws.com" }
        Action    = "s3:PutObject"
        Resource  = "${aws_s3_bucket.audit.arn}/AWSLogs/${data.aws_caller_identity.monitoring.account_id}/*"

        Condition = {
          StringEquals = {
            "aws:SourceArn" = local.trail_arn
            "s3:x-amz-acl"  = "bucket-owner-full-control"
          }
        }
      }
    ]
  })
}

resource "aws_cloudtrail" "audit" {
  name                          = local.trail_name
  s3_bucket_name                = aws_s3_bucket.audit.id
  include_global_service_events = true
  is_multi_region_trail         = true
  enable_log_file_validation    = true
  enable_logging                = true

  advanced_event_selector {
    name = "Resilient S3 Object Events"

    field_selector {
      field  = "eventCategory"
      equals = ["Data"]
    }

    field_selector {
      field  = "resources.type"
      equals = ["AWS::S3::Object"]
    }

    field_selector {
      field = "resources.ARN"

      starts_with = [
        "${aws_s3_bucket.primary.arn}/",
        "${aws_s3_bucket.srr.arn}/",
        "${aws_s3_bucket.dr.arn}/"
      ]
    }
  }

  depends_on = [aws_s3_bucket_policy.audit]
}

output "audit_bucket_name" {
  value = aws_s3_bucket.audit.id
}
