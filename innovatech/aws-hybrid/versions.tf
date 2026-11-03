terraform {
  required_version = ">= 1.5.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.81"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.5"
    }
  }

  backend "s3" {
    bucket         = "innovatech-tfstate-505610409016-eu-central-1"
    key            = "aws-hybrid/terraform.tfstate"
    region         = "eu-central-1"
    dynamodb_table = "innovatech-tflock"
    encrypt        = true
  }
}

provider "aws" {
  region  = var.aws_region
  profile = var.aws_profile

  default_tags {
    tags = {
      Project     = "Innovatech-Hybrid"
      Environment = var.environment
      ManagedBy   = "Terraform"
    }
  }
}
