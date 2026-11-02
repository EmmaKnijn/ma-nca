# Ubuntu 24.04 LTS (noble) arm64 official AMI
data "aws_ami" "ubuntu_arm64" {
  most_recent = true
  owners      = ["099720109477"] # Canonical

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-arm64-server-*"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

# Security group: UDP 51820 only from external; no SSH; SSM Session Manager used for admin
resource "aws_security_group" "wireguard_hub" {
  name        = "innovatech-wireguard-hub-sg"
  description = "Security group for WireGuard Hub EC2 (SSM managed, UDP 51820 only)"
  vpc_id      = aws_vpc.main.id

  # WireGuard VPN tunnel ingress
  ingress {
    description = "WireGuard UDP VPN tunnel"
    from_port   = var.wireguard_port
    to_port     = var.wireguard_port
    protocol    = "udp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  # Forwarded traffic from lab nodes across tunnel into VPC
  ingress {
    description = "Forwarded traffic from lab node CIDR"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = [var.lab_node_cidr, var.vpc_cidr]
  }

  # Outbound to everywhere (SSM agent, package updates, forwarding)
  egress {
    description = "Allow all outbound traffic"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name = "innovatech-wireguard-hub-sg"
  }
}

# IAM Role for SSM Session Manager & Parameter Store exchange
resource "aws_iam_role" "wireguard_hub" {
  name = "innovatech-wireguard-hub-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Action = "sts:AssumeRole"
        Effect = "Allow"
        Principal = {
          Service = "ec2.amazonaws.com"
        }
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "ssm_core" {
  role       = aws_iam_role.wireguard_hub.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy" "wireguard_ssm_params" {
  name = "innovatech-wireguard-ssm-params"
  role = aws_iam_role.wireguard_hub.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "ssm:PutParameter",
          "ssm:GetParameter",
          "ssm:GetParameters"
        ]
        Resource = "arn:aws:ssm:${var.aws_region}:*:parameter/innovatech/wireguard/*"
      }
    ]
  })
}

resource "aws_iam_instance_profile" "wireguard_hub" {
  name = "innovatech-wireguard-hub-instance-profile"
  role = aws_iam_role.wireguard_hub.name
}

# Elastic IP for WireGuard Hub
resource "aws_eip" "wireguard_hub" {
  domain = "vpc"

  tags = {
    Name = "innovatech-wireguard-hub-eip"
  }
}

# WireGuard Hub EC2 Instance
resource "aws_instance" "wireguard_hub" {
  ami                  = data.aws_ami.ubuntu_arm64.id
  instance_type        = "t4g.nano"
  subnet_id            = aws_subnet.public_hub.id
  iam_instance_profile = aws_iam_instance_profile.wireguard_hub.name

  # CRITICAL for network routing/forwarding
  source_dest_check = false

  vpc_security_group_ids = [aws_security_group.wireguard_hub.id]

  root_block_device {
    volume_type           = "gp3"
    volume_size           = 10
    encrypted             = true
    delete_on_termination = true
  }

  user_data = <<-EOF
    #!/bin/bash
    set -euo pipefail

    # 1. Enable IPv4 forwarding in kernel
    cat <<'SYSCTL' > /etc/sysctl.d/99-wireguard.conf
    net.ipv4.ip_forward = 1
    net.ipv4.conf.all.forwarding = 1
    SYSCTL
    sysctl --system

    # 2. Install WireGuard and AWS CLI
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y wireguard wireguard-tools awscli

    # 3. Setup WireGuard keys
    mkdir -p /etc/wireguard
    chmod 700 /etc/wireguard

    if [ ! -f /etc/wireguard/private.key ]; then
        wg genkey | tee /etc/wireguard/private.key | wg pubkey > /etc/wireguard/public.key
        chmod 600 /etc/wireguard/private.key /etc/wireguard/public.key
    fi

    HUB_PUBKEY=$(cat /etc/wireguard/public.key)
    HUB_PRIVKEY=$(cat /etc/wireguard/private.key)

    # 4. Publish Hub public key to AWS SSM Parameter Store
    aws ssm put-parameter \
        --name "/innovatech/wireguard/hub_public_key" \
        --type "String" \
        --value "$HUB_PUBKEY" \
        --overwrite \
        --region ${var.aws_region}

    # 5. Build wg0.conf
    cat <<WGCONF > /etc/wireguard/wg0.conf
    [Interface]
    Address = ${var.tunnel_hub_ip}/24
    ListenPort = ${var.wireguard_port}
    PrivateKey = $HUB_PRIVKEY
    MTU = ${var.wireguard_mtu}

    WGCONF

    # 6. Add peer if known at apply time
    if [ -n "${var.lab_peer_public_key}" ]; then
        cat <<WGPEER >> /etc/wireguard/wg0.conf
    [Peer]
    PublicKey = ${var.lab_peer_public_key}
    AllowedIPs = ${var.lab_node_cidr}, ${var.tunnel_lab_ip}/32
    WGPEER
    fi

    # 7. Add helper script to sync lab peer from SSM parameter dynamically
    cat <<'SYNC' > /usr/local/bin/sync-lab-peer.sh
    #!/bin/bash
    set -euo pipefail
    LAB_PUBKEY=$(aws ssm get-parameter --name "/innovatech/wireguard/lab_public_key" --region ${var.aws_region} --query "Parameter.Value" --output text 2>/dev/null || true)
    if [ -n "$LAB_PUBKEY" ]; then
        echo "Configuring lab peer: $LAB_PUBKEY"
        wg set wg0 peer "$LAB_PUBKEY" allowed-ips "${var.lab_node_cidr},${var.tunnel_lab_ip}/32"
        wg-quick save wg0 || true
    fi
    SYNC
    chmod +x /usr/local/bin/sync-lab-peer.sh

    # 8. Start and enable WireGuard
    systemctl enable wg-quick@wg0
    systemctl restart wg-quick@wg0
  EOF

  tags = {
    Name = "innovatech-wireguard-hub"
    Role = "WireGuard-Hub"
  }
}

resource "aws_eip_association" "wireguard_hub" {
  instance_id   = aws_instance.wireguard_hub.id
  allocation_id = aws_eip.wireguard_hub.id
}
