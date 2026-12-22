resource "aws_s3_bucket_object_lock_configuration" "primary" {
  bucket              = aws_s3_bucket.primary.id
  object_lock_enabled = "Enabled"

  depends_on = [
    aws_s3_bucket_versioning.primary
  ]
}

resource "aws_s3_bucket_object_lock_configuration" "srr" {
  bucket              = aws_s3_bucket.srr.id
  object_lock_enabled = "Enabled"

  depends_on = [
    aws_s3_bucket_versioning.srr
  ]
}

resource "aws_s3_bucket_object_lock_configuration" "dr" {
  provider            = aws.dr
  bucket              = aws_s3_bucket.dr.id
  object_lock_enabled = "Enabled"

  depends_on = [
    aws_s3_bucket_versioning.dr
  ]
}