output "vpc_id" {
  description = "ID of the AWS VPC"
  value       = aws_vpc.main.id
}

output "wireguard_hub_public_ip" {
  description = "Elastic IP of the WireGuard Hub EC2 (endpoint for lab peer)"
  value       = aws_eip.wireguard_hub.public_ip
}

output "wireguard_hub_instance_id" {
  description = "EC2 Instance ID of the WireGuard Hub"
  value       = aws_instance.wireguard_hub.id
}

output "wireguard_tunnel_hub_ip" {
  description = "Point-to-point tunnel IP of the AWS Hub"
  value       = var.tunnel_hub_ip
}

output "wireguard_tunnel_lab_ip" {
  description = "Point-to-point tunnel IP of the Lab Peer"
  value       = var.tunnel_lab_ip
}

output "aurora_cluster_endpoint" {
  description = "Writer endpoint for Aurora Serverless v2 PostgreSQL cluster"
  value       = aws_rds_cluster.aurora.endpoint
}

output "aurora_database_name" {
  description = "Default database name created in Aurora"
  value       = aws_rds_cluster.aurora.database_name
}

output "aurora_master_secret_arn" {
  description = "Secrets Manager ARN for RDS-managed master user credentials"
  value       = try(aws_rds_cluster.aurora.master_user_secret[0].secret_arn, null)
}

output "aurora_app_secret_arn" {
  description = "Secrets Manager ARN for application role (grafana_app) credentials"
  value       = aws_secretsmanager_secret.app_credentials.arn
}

output "route53_private_fqdn" {
  description = "Internal FQDN for the database in Route 53 private hosted zone"
  value       = aws_route53_record.aurora.fqdn
}

output "vpc_dns_resolver_ip" {
  description = "Amazon Route 53 Resolver IP in VPC (VPC CIDR base + 2)"
  value       = cidrhost(var.vpc_cidr, 2)
}
