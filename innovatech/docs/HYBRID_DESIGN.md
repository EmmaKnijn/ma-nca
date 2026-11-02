# Innovatech CS2: Hybrid AWS VPC & Aurora PostgreSQL Architecture

## 1. Overview & Architecture
This architecture connects the on-premises Innovatech Kubernetes lab (behind double NAT) to an AWS VPC in `eu-central-1` via a dedicated, persistent WireGuard VPN tunnel, enabling secure migration of application state from a local PostgreSQL StatefulSet to AWS Aurora Serverless v2 (PostgreSQL 16.3).

```
+-----------------------------------------------------------------------------------------+
| ON-PREMISES LAB (Behind Double NAT)                                                     |
|                                                                                         |
|  Kubernetes Nodes (192.168.106.0/24, VLAN 106)                                          |
|  +-----------------------------------+     +-----------------------------------------+  |
|  | ehv2-prod-k8s-0001 (Control Plane)|     | ehv2-prod-k8s-0002 / 0003 (Workers)     |  |
|  |   - WireGuard Peer wg0            |     |   - Static Route:                       |  |
|  |     (10.50.254.2/24)              |     |     10.50.0.0/16 via 192.168.106.201    |  |
|  |   - IP Forwarding = 1             |     |   - Workloads: Grafana HA (monitoring) |  |
|  |   - BIND9 DNS (:53)               |     |     Calico Pod SNAT -> Node IP          |  |
|  +-----------------+-----------------+     +--------------------+--------------------+  |
|                    | (PersistentKeepalive=25)                   |                       |
+--------------------|--------------------------------------------|-----------------------+
                     | Outbound UDP 51820                         |
                     v                                            |
+-----------------------------------------------------------------|-----------------------+
| AWS VPC (10.50.0.0/16, eu-central-1)                            |                       |
|                                                                 |                       |
|  Public Subnet (10.50.1.0/24)                                   |                       |
|  +-----------------------------------------------------------+  |                       |
|  | WireGuard Hub EC2 (t4g.nano, arm64)                       |  |                       |
|  |   - Elastic IP (UDP 51820 only, no SSH, SSM managed)      |  |                       |
|  |   - Interface wg0: 10.50.254.1/24                         |  |                       |
|  |   - source_dest_check = false, ip_forward = 1             |  |                       |
|  +-----------------------------+-----------------------------+  |                       |
|                                |                                |                       |
|  Private Route Table           | (192.168.106.0/24 -> Hub ENI)  |                       |
|                                v                                |                       |
|  Private Subnets (10.50.10.0/24 in 1a, 10.50.11.0/24 in 1b)     |                       |
|  +-----------------------------------------------------------+  |                       |
|  | Aurora PostgreSQL Serverless v2 (16.3)                    |<-+                       |
|  |   - Single Writer Instance (db.serverless, 0 - 1 ACU)     |                          |
|  |   - Auto-pause: seconds_until_auto_pause = 300            |                          |
|  |   - TLS Enforced (rds.force_ssl = 1)                      |                          |
|  |   - Route 53: db.innovatech.internal                      |                          |
|  +-----------------------------------------------------------+                          |
+-----------------------------------------------------------------------------------------+
```

---

## 2. CIDR & Addressing Plan

| Network Segment | CIDR Block | Purpose |
| :--- | :--- | :--- |
| **Lab Node Subnet (VLAN 106)** | `192.168.106.0/24` | Proxmox hypervisor (`.9`), Control-plane (`.201`), Workers (`.202`, `.203`) |
| **Calico Pod CIDR** | `10.244.0.0/16` | Kubernetes pod network (SNATs to Node IP for external egress) |
| **Kubeadm Service CIDR** | `10.96.0.0/12` | In-cluster ClusterIP service allocations |
| **Lab Client Subnet** | `10.1.6.0/24` | Lab administrative and monitoring ingress |
| **AWS VPC** | `10.50.0.0/16` | Non-overlapping cloud address space |
| **AWS Public Subnet** | `10.50.1.0/24` | WireGuard Hub EC2 with Elastic IP |
| **AWS Private Subnet A** | `10.50.10.0/24` | Aurora Serverless v2 writer (eu-central-1a) |
| **AWS Private Subnet B** | `10.50.11.0/24` | Aurora Serverless v2 secondary AZ (eu-central-1b) |
| **WireGuard Point-to-Point** | `10.50.254.0/24` | Hub (`10.50.254.1`), Lab Peer (`10.50.254.2`), MTU `1380` |

---

## 3. Security Group Rules

### WireGuard Hub Security Group (`innovatech-wireguard-hub-sg`)
* **Ingress**:
  * `UDP 51820` from `0.0.0.0/0` (WireGuard tunnel endpoint; lab connects out through NAT).
  * `All Traffic` from `192.168.106.0/24` and `10.50.0.0/16` (tunnel forwarding).
  * *No SSH*: Host access is exclusively via AWS Systems Manager Session Manager.
* **Egress**:
  * `All Traffic` to `0.0.0.0/0` (SSM Agent, package repositories, and tunnel forwarding).

### Aurora PostgreSQL Security Group (`innovatech-aurora-sg`)
* **Ingress**:
  * `TCP 5432` from `192.168.106.0/24` (On-premises lab nodes arriving through WireGuard).
  * `TCP 5432` from `innovatech-wireguard-hub-sg` (Diagnostic/admin access from Hub).
* **Egress**:
  * None.

---

## 4. Secret & Identity Management

1. **Master Database Password**:
   * Managed automatically by RDS via `manage_master_user_password = true`.
   * Stored directly in AWS Secrets Manager under an RDS-managed key; never exposed in Terraform state or git.
2. **Application Role (`grafana_app`)**:
   * Stored in AWS Secrets Manager: `innovatech/aurora/app-credentials`.
   * Contains JSON: `{"engine":"postgres","host":"db.innovatech.internal","port":5432,"dbname":"grafana","username":"grafana_app","password":"..."}`.
   * Ingested by the self-hosted GitHub Actions runner (`arc-runner-set`) inside the cluster to update the Kubernetes `db-secret` object.

---

## 5. DNS Resolution

* **AWS Route 53 Private Hosted Zone**: `innovatech.internal` associated with the VPC.
  * CNAME: `db.innovatech.internal` -> Aurora cluster endpoint (`innovatech-aurora-serverless...`).
* **Lab BIND9 Conditional Forwarder**:
  * Zone `innovatech.internal` forwards to VPC Resolver at `10.50.0.2` (VPC base + 2) across the WireGuard tunnel.
  * CNAME alias in `db.innovatech.arpa`: `aurora.innovatech.arpa` -> `db.innovatech.internal`.

---

## 6. Migration & Cutover Steps

1. **Rehearsal**:
   * Run `scripts/migration/rehearse-migration.sh` to take a `pg_dump -Fc` from the lab PostgreSQL, restore via `pg_restore --no-owner` into Aurora, provision `grafana_app`, and compare table row counts.
2. **Cutover Window (5–10 mins)**:
   * Scale Grafana to 0 (`kubectl scale deployment grafana -n monitoring --replicas=0`).
   * Perform final incremental dump and restore into Aurora.
   * Update Kubernetes `db-secret` with `grafana_app` credentials.
   * Update Grafana deployment with `db.innovatech.internal:5432` and auto-pause connection pool settings (`GF_DATABASE_MAX_IDLE_CONN=0`, `GF_DATABASE_CONN_MAX_LIFETIME=60`).
   * Scale Grafana back to 2 replicas (`kubectl scale deployment grafana -n monitoring --replicas=2`).
   * Lock lab PostgreSQL into read-only mode (`ALTER DATABASE grafana SET default_transaction_read_only = true;`).
3. **Rollback**:
   * If cutover fails, execute `scripts/migration/rollback.sh` to revert `db-secret` and deployment targets to `postgres.production.svc.cluster.local:5432`.

---

## 7. Cost Controls & Hourly Billing Compliance

* **No NAT Gateway**: Routing uses direct Internet Gateway for the hub EC2 and WireGuard for private traffic (saves ~$32.40/month).
* **No VPC Interface Endpoints**: Secrets Manager is queried directly over HTTPS from the lab WAN (saves ~$7.20/month per endpoint).
* **No Route 53 Resolver Endpoints**: Lab BIND9 forwards directly to `10.50.0.2` over WireGuard (saves ~$28.80/month).
* **Aurora Serverless v2 Auto-Pause**: Scales to `min_capacity = 0` after 300 seconds of inactivity (compute drops to $0.00/hour when idle).
* **No Aurora Readers, RDS Proxy, or Performance Insights**: Single writer `db.serverless` instance with baseline monitoring.
* **Hub Instance**: Smallest viable arm64 instance (`t4g.nano`, ~$3.00/month).
