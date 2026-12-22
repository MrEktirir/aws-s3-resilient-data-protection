resource "aws_s3_bucket_replication_configuration" "primary" {
  bucket = aws_s3_bucket.primary.id
  role   = aws_iam_role.replication.arn

  rule {
    id       = "same-region-replication"
    priority = 10
    status   = "Enabled"

    filter {}

    delete_marker_replication {
      status = "Enabled"
    }

    destination {
      bucket        = aws_s3_bucket.srr.arn
      storage_class = "STANDARD"

      metrics {
        status = "Enabled"
      }
    }
  }

  rule {
    id       = "cross-region-replication"
    priority = 20
    status   = "Enabled"

    filter {}

    delete_marker_replication {
      status = "Disabled"
    }

    destination {
      bucket        = aws_s3_bucket.dr.arn
      storage_class = "STANDARD"

      metrics {
        status = "Enabled"
      }
    }
  }

  depends_on = [
    aws_s3_bucket_versioning.primary,
    aws_s3_bucket_versioning.srr,
    aws_s3_bucket_versioning.dr,
    aws_s3_bucket_object_lock_configuration.primary,
    aws_s3_bucket_object_lock_configuration.srr,
    aws_s3_bucket_object_lock_configuration.dr,
    aws_iam_role_policy.replication
  ]
}