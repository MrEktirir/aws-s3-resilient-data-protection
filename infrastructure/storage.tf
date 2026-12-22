resource "random_id" "bucket_suffix" {
  byte_length = 4
}

resource "aws_s3_bucket" "primary" {
  bucket = "resilient-primary-${random_id.bucket_suffix.hex}"

  tags = {
    Name        = "Primary Data Storage"
    Project     = "S3 Resilient Data Protection"
    Environment = "Development"
  }
}

resource "aws_s3_bucket" "srr" {
  bucket = "resilient-srr-${random_id.bucket_suffix.hex}"

  tags = {
    Name        = "Same Region Replica"
    Project     = "S3 Resilient Data Protection"
    Environment = "Development"
  }
}

resource "aws_s3_bucket" "dr" {
  provider = aws.dr

  bucket = "resilient-dr-${random_id.bucket_suffix.hex}"

  tags = {
    Name        = "Disaster Recovery Storage"
    Project     = "S3 Resilient Data Protection"
    Environment = "Development"
  }
}