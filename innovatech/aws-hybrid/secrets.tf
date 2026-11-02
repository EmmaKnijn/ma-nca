# Random password for the application-level role (least privilege)
resource "random_password" "app_password" {
  length           = 32
  special          = true
  override_special = "!#$%&*()-_=+[]{}<>:?"
}

# AWS Secrets Manager Secret for Application Role (Grafana)
resource "aws_secretsmanager_secret" "app_credentials" {
  name                    = "innovatech/aurora/app-credentials"
  description             = "Least-privilege application credentials for Grafana on Aurora PostgreSQL"
  recovery_window_in_days = 0

  tags = {
    Name = "innovatech-aurora-app-credentials"
    Role = "Application"
  }
}

resource "aws_secretsmanager_secret_version" "app_credentials" {
  secret_id = aws_secretsmanager_secret.app_credentials.id
  secret_string = jsonencode({
    engine   = "postgres"
    host     = aws_route53_record.aurora.fqdn
    port     = 5432
    dbname   = "grafana"
    username = "grafana_app"
    password = random_password.app_password.result
  })
}
