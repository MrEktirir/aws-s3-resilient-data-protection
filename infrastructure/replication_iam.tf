resource "aws_iam_role" "replication" {
  name = "s3-resilient-replication-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"

    Statement = [
      {
        Effect = "Allow"

        Principal = {
          Service = "s3.amazonaws.com"
        }

        Action = "sts:AssumeRole"
      }
    ]
  })

  tags = {
    Name        = "S3 Replication Role"
    Project     = "S3 Resilient Data Protection"
    Environment = "Development"
  }
}

resource "aws_iam_role_policy" "replication" {
  name = "s3-resilient-replication-policy"
  role = aws_iam_role.replication.id

  policy = jsonencode({
    Version = "2012-10-17"

    Statement = [
      {
        Sid    = "ReadSourceBucketConfiguration"
        Effect = "Allow"

        Action = [
          "s3:GetReplicationConfiguration",
          "s3:ListBucket"
        ]

        Resource = aws_s3_bucket.primary.arn
      },
      {
        Sid    = "ReadSourceObjectVersions"
        Effect = "Allow"

        Action = [
          "s3:GetObjectVersionForReplication",
          "s3:GetObjectVersionAcl",
          "s3:GetObjectVersionTagging",
          "s3:GetObjectRetention",
          "s3:GetObjectLegalHold"
        ]

        Resource = "${aws_s3_bucket.primary.arn}/*"
      },
      {
        Sid    = "ReplicateObjectsToDestinations"
        Effect = "Allow"

        Action = [
          "s3:ReplicateObject",
          "s3:ReplicateDelete",
          "s3:ReplicateTags"
        ]

        Resource = [
          "${aws_s3_bucket.srr.arn}/*",
          "${aws_s3_bucket.dr.arn}/*"
        ]
      }
    ]
  })
}
