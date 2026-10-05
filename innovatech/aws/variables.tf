variable "aws_region" {
  description = "AWS region for resources"
  type        = string
  default     = "eu-central-1"
}

variable "aws_profile" {
  description = "AWS CLI profile name (null uses default credential chain)"
  type        = string
  default     = "awsuser"
}

variable "notification_email" {
  description = "Email address for SNS alert subscriptions"
  type        = string
}

variable "environment" {
  description = "Deployment environment"
  type        = string
  default     = "lab"
}

variable "event_ttl_days" {
  description = "Number of days before DynamoDB TTL expires audit events"
  type        = number
  default     = 30
}
