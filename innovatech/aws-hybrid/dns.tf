# Route 53 Private Hosted Zone attached to VPC
resource "aws_route53_zone" "private" {
  name    = "innovatech.internal"
  comment = "Private DNS zone for Innovatech hybrid cloud services"

  vpc {
    vpc_id = aws_vpc.main.id
  }

  tags = {
    Name = "innovatech-private-zone"
  }
}

# Stable CNAME record pointing to Aurora cluster endpoint
resource "aws_route53_record" "aurora" {
  zone_id = aws_route53_zone.private.zone_id
  name    = "db.innovatech.internal"
  type    = "CNAME"
  ttl     = 60
  records = [aws_rds_cluster.aurora.endpoint]
}
