variable "aws_region" {
  description = "AWS region for resources"
  type        = string
  default     = "eu-central-1"
}

variable "aws_profile" {
  description = "AWS CLI profile name (null uses default credential chain or IAM role)"
  type        = string
  default     = "awsuser"
}

variable "environment" {
  description = "Deployment environment"
  type        = string
  default     = "lab"
}

variable "vpc_cidr" {
  description = "CIDR block for AWS VPC (non-overlapping with lab subnets)"
  type        = string
  default     = "10.50.0.0/16"
}

variable "public_subnet_cidr" {
  description = "CIDR block for public subnet hosting WireGuard hub"
  type        = string
  default     = "10.50.1.0/24"
}

variable "private_subnet_a_cidr" {
  description = "CIDR block for Aurora private subnet in AZ a"
  type        = string
  default     = "10.50.10.0/24"
}

variable "private_subnet_b_cidr" {
  description = "CIDR block for Aurora private subnet in AZ b"
  type        = string
  default     = "10.50.11.0/24"
}

variable "lab_node_cidr" {
  description = "CIDR block of the on-premises lab node subnet"
  type        = string
  default     = "192.168.106.0/24"
}

variable "tunnel_hub_ip" {
  description = "WireGuard tunnel point-to-point IP for the AWS Hub"
  type        = string
  default     = "10.50.254.1"
}

variable "tunnel_lab_ip" {
  description = "WireGuard tunnel point-to-point IP for the Lab Peer"
  type        = string
  default     = "10.50.254.2"
}

variable "wireguard_port" {
  description = "UDP port for WireGuard VPN tunnel"
  type        = number
  default     = 51820
}

variable "wireguard_mtu" {
  description = "MTU for WireGuard interface to prevent packet fragmentation"
  type        = number
  default     = 1380
}

variable "lab_peer_public_key" {
  description = "WireGuard public key of the lab peer node (ehv2-prod-k8s-0001)"
  type        = string
  default     = ""
}

variable "aurora_engine_version" {
  description = "PostgreSQL engine version for Aurora Serverless v2 (must support auto-pause, >= 16.3)"
  type        = string
  default     = "16.8"
}

variable "aurora_min_capacity" {
  description = "Minimum ACU for Aurora Serverless v2 (0 enables auto-pause/scale-to-zero)"
  type        = number
  default     = 0.0
}

variable "aurora_max_capacity" {
  description = "Maximum ACU for Aurora Serverless v2"
  type        = number
  default     = 1.0
}

variable "seconds_until_auto_pause" {
  description = "Idle time in seconds before Aurora Serverless v2 pauses (min 300, max 86400)"
  type        = number
  default     = 300
}

variable "deletion_protection" {
  description = "Enable deletion protection on Aurora cluster (set false for teardown)"
  type        = bool
  default     = true
}

variable "skip_final_snapshot" {
  description = "Skip final snapshot when destroying the Aurora cluster (set true for teardown)"
  type        = bool
  default     = false
}

variable "backup_retention_period" {
  description = "Automated backup retention days (minimum 7)"
  type        = number
  default     = 7
}

variable "enabled_cloudwatch_logs_exports" {
  description = "Aurora PostgreSQL log exports to CloudWatch (empty by default to avoid hourly ingestion costs)"
  type        = list(string)
  default     = []
}
