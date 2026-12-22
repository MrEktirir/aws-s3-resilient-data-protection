output "primary_bucket_name" {
  value = aws_s3_bucket.primary.id
}

output "primary_bucket_arn" {
  value = aws_s3_bucket.primary.arn
}

output "srr_bucket_name" {
  value = aws_s3_bucket.srr.id
}

output "srr_bucket_arn" {
  value = aws_s3_bucket.srr.arn
}

output "dr_bucket_name" {
  value = aws_s3_bucket.dr.id
}

output "dr_bucket_arn" {
  value = aws_s3_bucket.dr.arn
}