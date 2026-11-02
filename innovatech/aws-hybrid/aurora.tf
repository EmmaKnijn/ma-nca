# DB Subnet Group across 2 private subnets in distinct AZs
resource "aws_db_subnet_group" "aurora" {
  name        = "innovatech-aurora-subnet-group"
  description = "Aurora Serverless v2 subnet group (private subnets only)"
  subnet_ids  = [aws_subnet.private_a.id, aws_subnet.private_b.id]

  tags = {
    Name = "innovatech-aurora-subnet-group"
  }
}

# Custom Cluster Parameter Group enforcing TLS / SSL
resource "aws_rds_cluster_parameter_group" "aurora_pg" {
  name        = "innovatech-aurora-pg16-params"
  family      = "aurora-postgresql16"
  description = "Aurora PostgreSQL 16 cluster parameter group enforcing TLS"

  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }

  tags = {
    Name = "innovatech-aurora-pg16-params"
  }
}

# Security Group: Port 5432 ingress only from lab node CIDR (via WireGuard) and Hub SG
resource "aws_security_group" "aurora" {
  name        = "innovatech-aurora-sg"
  description = "Security group for Aurora PostgreSQL Serverless v2"
  vpc_id      = aws_vpc.main.id

  ingress {
    description = "PostgreSQL ingress from on-premises lab node CIDR via WireGuard"
    from_port   = 5432
    to_port     = 5432
    protocol    = "tcp"
    cidr_blocks = [var.lab_node_cidr]
  }

  ingress {
    description     = "PostgreSQL ingress from WireGuard Hub EC2 (admin/diagnostic access)"
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.wireguard_hub.id]
  }

  tags = {
    Name = "innovatech-aurora-sg"
  }
}

# Aurora PostgreSQL Serverless v2 Cluster
resource "aws_rds_cluster" "aurora" {
  cluster_identifier = "innovatech-aurora-serverless"
  engine             = "aurora-postgresql"
  engine_mode        = "provisioned"
  engine_version     = var.aurora_engine_version
  database_name      = "grafana"

  # Master password managed by AWS Secrets Manager (never in state)
  master_username             = "postgres"
  manage_master_user_password = true

  db_subnet_group_name            = aws_db_subnet_group.aurora.name
  db_cluster_parameter_group_name = aws_rds_cluster_parameter_group.aurora_pg.name
  vpc_security_group_ids          = [aws_security_group.aurora.id]

  storage_encrypted         = true
  backup_retention_period   = var.backup_retention_period
  deletion_protection       = var.deletion_protection
  skip_final_snapshot       = var.skip_final_snapshot
  final_snapshot_identifier = var.skip_final_snapshot ? null : "innovatech-aurora-final-snapshot"

  serverlessv2_scaling_configuration {
    min_capacity             = var.aurora_min_capacity
    max_capacity             = var.aurora_max_capacity
    seconds_until_auto_pause = var.seconds_until_auto_pause
  }

  enabled_cloudwatch_logs_exports = var.enabled_cloudwatch_logs_exports

  # Cost controls: strictly avoid hourly addons
  copy_tags_to_snapshot = true

  tags = {
    Name = "innovatech-aurora-serverless"
  }
}

# Single Writer Instance (No readers for cost efficiency)
resource "aws_rds_cluster_instance" "writer" {
  identifier         = "innovatech-aurora-writer"
  cluster_identifier = aws_rds_cluster.aurora.id
  instance_class     = "db.serverless"
  engine             = aws_rds_cluster.aurora.engine
  engine_version     = aws_rds_cluster.aurora.engine_version

  publicly_accessible        = false
  db_subnet_group_name       = aws_db_subnet_group.aurora.name
  auto_minor_version_upgrade = true

  # Cost controls: no Performance Insights or Enhanced Monitoring
  performance_insights_enabled = false
  monitoring_interval          = 0

  tags = {
    Name = "innovatech-aurora-writer"
  }
}
