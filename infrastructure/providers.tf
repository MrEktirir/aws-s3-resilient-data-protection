terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }

    random = {
      source = "hashicorp/random"
    }
  }
}

provider "aws" {
  region  = "eu-central-1"
  profile = "s3-resilient"
}

provider "aws" {
  alias   = "dr"
  region  = "eu-west-1"
  profile = "s3-resilient"
}