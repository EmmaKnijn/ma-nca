# FreeIPA Deployment & Verification Checklist

**Requirements:** REQ-NCA-P3-01..13  
**Domain / Realm:** `ipa.innovatech.internal` / `IPA.INNOVATECH.INTERNAL`  
**Servers:**
- Primary: `ehv2-prod-ipa-0001.ipa.innovatech.internal` (`192.168.106.211`, VLAN 106, Rocky Linux 9)
- Replica: `ehv2-prod-ipa-0002.ipa.innovatech.internal` (`192.168.106.212`, VLAN 106, Rocky Linux 9)

Agents cannot execute live Terraform applies or Ansible runs against the lab. Run the manual checks below after CI deploys the VMs and you trigger the `freeipa.yml` workflow via `workflow_dispatch`.

---

## 0. External Firewall & Prerequisites (MikroTik / Out-of-Repo)

Host firewalls (`firewalld`) are configured by Ansible Play 1. Configure these perimeter/inter-VLAN rules on the MikroTik router outside this repository:

| Source | Destination | Ports / Protocol | Purpose |
|--------|-------------|------------------|---------|
| K8s nodes (`192.168.106.201-203`) | `192.168.106.211`, `.212` | TCP `636`, `443`, `53`; UDP `53` | Keycloak LDAPS, `svc-portal` JSON-RPC API, `bind9`/CoreDNS DNS forwarding |
| ARC runner / CI (`192.168.106.201-203`) | `192.168.106.211`, `.212` | TCP `22`, `443` | Ansible SSH management & `svc-provisioner` FreeIPA API |
| Employee VMs (`10.106.2.0/24`) | `192.168.106.211`, `.212` | TCP `53`, `80`, `88`, `389`, `443`, `464`, `636`; UDP `53`, `88`, `464` | `ipa-client-install`, Kerberos, SSSD, DNS |
| `192.168.106.211` <-> `.212` | Peer FreeIPA server | TCP `53`, `80`, `88`, `389`, `443`, `464`, `636`; UDP `53`, `88`, `464` | FreeIPA replication |
| WAN / untrusted VLANs | `192.168.106.211`, `.212` | **DENY ALL** | FreeIPA must never be exposed publicly |

### Pre-Flight: Verify Built-In Permission Names on Rocky Linux 9 (Spec 5.2)

After Plays 1–3 complete on `ehv2-prod-ipa-0001`, verify the exact permission names listed in `innovatech/ansible/group_vars/freeipa.yml` and quote the output in the PR description:

```bash
ssh user@192.168.106.211
kinit admin
ipa permission-find --raw | grep -E "cn:" | sort
ipa privilege-find --raw | grep -E "cn:" | sort
```

Play 5 will automatically fail fast if any configured permission name in `group_vars/freeipa.yml` does not exist on the running server.

---

## 1. Human Verification Checklist (Spec Section 8)

### Check 1 — Primary installation & healthcheck
Run on `ehv2-prod-ipa-0001`:
```bash
sudo ipactl status
sudo ipa-healthcheck --failures-only
```
- **Expected:** All FreeIPA services (`dirsrv`, `krb5kdc`, `kadmin`, `named`, `httpd`, `ipa-custodia`, `pki-tomcatd`, `ipa-otpd`, `ipa-dnskeysyncd`) are `RUNNING`; `ipa-healthcheck` returns `[]` (no errors).
- **DNS check:** Verify forward, reverse, and SRV records resolve from both servers:
  ```bash
  dig @192.168.106.211 ehv2-prod-ipa-0001.ipa.innovatech.internal +short
  dig @192.168.106.211 -x 192.168.106.211 +short
  dig @192.168.106.211 _kerberos._udp.ipa.innovatech.internal SRV +short
  dig @192.168.106.211 _kerberos.ipa.innovatech.internal TXT +short
  ```

### Check 2 — Replica joined & replicating
Run on `ehv2-prod-ipa-0001`:
```bash
kinit admin
ipa-replica-manage list
ipa topologysegment-find domain
ipa topologysegment-find ca
```
- **Expected:** Both `ehv2-prod-ipa-0001.ipa.innovatech.internal` and `ehv2-prod-ipa-0002.ipa.innovatech.internal` appear as masters with active domain and CA replication segments.

### Check 3 — Failover when primary is stopped
1. Stop FreeIPA on `ehv2-prod-ipa-0001`:
   ```bash
   sudo ipactl stop
   ```
2. From `ehv2-prod-ipa-0002` (or an enrolled client):
   ```bash
   kinit admin
   ldapsearch -H ldaps://ehv2-prod-ipa-0002.ipa.innovatech.internal:636 \
     -D "uid=keycloak-ldap,cn=sysaccounts,cn=etc,dc=ipa,dc=innovatech,dc=internal" \
     -W -b "cn=users,cn=accounts,dc=ipa,dc=innovatech,dc=internal" "(uid=admin)" dn
   ```
3. Restart primary:
   ```bash
   sudo ipactl start
   ```
- **Expected:** Both `kinit` and LDAPS bind succeed against the replica while the primary is stopped.

### Check 4 — Least-privilege RBAC for `svc-portal` and `svc-provisioner`
Run on `ehv2-prod-ipa-0001`:
```bash
kinit admin
ipa role-show svc-portal-role --all
ipa role-show svc-provisioner-role --all

# Negative test 1: svc-portal MUST NOT be able to add hosts
kinit svc-portal
ipa host-add forbidden-test.ipa.innovatech.internal --force
# Expected: Insufficient access error

# Negative test 2: svc-provisioner MUST NOT be able to add users
kinit svc-provisioner
ipa user-add emp-99999999 --first=Forbidden --last=User
# Expected: Insufficient access error
```
- **Expected:** Each role lists only its intended privilege; both cross-scope negative tests are rejected with `Insufficient access`.

### Check 5 — `keycloak-ldap` is strictly read-only
```bash
# Read succeeds:
ldapsearch -H ldaps://ehv2-prod-ipa-0001.ipa.innovatech.internal:636 \
  -D "uid=keycloak-ldap,cn=sysaccounts,cn=etc,dc=ipa,dc=innovatech,dc=internal" \
  -W -b "cn=groups,cn=accounts,dc=ipa,dc=innovatech,dc=internal" "(cn=employees)" cn

# Write MUST be refused:
ldapmodify -H ldaps://ehv2-prod-ipa-0001.ipa.innovatech.internal:636 \
  -D "uid=keycloak-ldap,cn=sysaccounts,cn=etc,dc=ipa,dc=innovatech,dc=internal" -W <<'EOF'
dn: cn=employees,cn=groups,cn=accounts,dc=ipa,dc=innovatech,dc=internal
changetype: modify
replace: description
description: unauthorized-change
EOF
```
- **Expected:** `ldapsearch` succeeds; `ldapmodify` fails with `Insufficient access (50)`.

### Check 6 — Test employee account (`emp-...`) & forced password change
```bash
kinit admin
ipa user-add emp-a1b2c3d4 --first=Test --last=Employee --password
ipa group-add-member employees --users=emp-a1b2c3d4
kinit emp-a1b2c3d4
```
- **Expected:** First `kinit emp-a1b2c3d4` immediately prompts to change the initial password. (Enroll a TOTP token via FreeIPA Web UI or `ipa otptoken-add` to validate D6 OTP login.)

### Check 7 — Employee VM enrolment & per-employee HBAC enforcement
1. As `svc-provisioner`, pre-create the test host with a random OTP and per-employee HBAC rule:
   ```bash
   kinit svc-provisioner
   ipa host-add emp-a1b2c3d4-ws01.ipa.innovatech.internal --ip-address=10.106.2.50 --random
   ipa hbacrule-add hbac-emp-a1b2c3d4-ws01
   ipa hbacrule-add-user hbac-emp-a1b2c3d4-ws01 --users=emp-a1b2c3d4
   ipa hbacrule-add-host hbac-emp-a1b2c3d4-ws01 --hosts=emp-a1b2c3d4-ws01.ipa.innovatech.internal
   ipa hbacrule-add-service hbac-emp-a1b2c3d4-ws01 --hbacsvcs=sshd
   ```
2. Boot a Fedora 45 KDE test VM (template VM `9002`, `innovatech/lab/workstation-template.tf`) rendered with `innovatech/lab/templates/employee-vm-init.yaml.tftpl` using the generated OTP (via the separate stack `innovatech/workstations/test-emp`).
3. Verify SSH:
   - `ssh emp-a1b2c3d4@emp-a1b2c3d4-ws01.ipa.innovatech.internal` -> **Allowed** (home dir auto-created via `--mkhomedir`).
   - `ssh <other-employee>@emp-a1b2c3d4-ws01.ipa.innovatech.internal` -> **Denied** by HBAC (`allow_all` is disabled).
   - Verify `/run/ipa-otp` and `/usr/local/sbin/enrol-freeipa.sh` no longer exist on the VM and no OTP appears in `/var/log/cloud-init*.log`.

### Check 8 — Offboarding revocation (`ipa user-disable` + Keycloak session end)
```bash
kinit admin
ipa user-disable emp-a1b2c3d4
kinit emp-a1b2c3d4
# Expected: Clients credentials have been revoked
```
Then execute **Check 1** in `innovatech/docs/keycloak-ldap-federation.md` to confirm Keycloak active session termination via `portal-backend-admin` and old token rejection.

### Check 9 — Keycloak failover under primary 443/636 block (pooling check)
Execute **Check 3** in `innovatech/docs/keycloak-ldap-federation.md` (block TCP 636/443 on `ehv2-prod-ipa-0001`, verify 5 consecutive Keycloak logins succeed without HTTP 500).

### Check 10 — Ansible idempotency (second run)
Re-run `freeipa.yml` via `workflow_dispatch` (`check_mode: false`) after the initial deployment completes.
- **Expected:** Playbook finishes with `changed=0` and `failed=0` across both hosts.

---

## 2. Transitional `bind9` Decommissioning Notes (D2)

`innovatech/k8s/base/bind9-deployment.yaml` currently forwards `ipa.innovatech.internal` and `106.168.192.in-addr.arpa` to `192.168.106.211` and `192.168.106.212`. Once FreeIPA DNS is verified:
1. Migrate any remaining internal DNS records (e.g. `grafana`, `victoriametrics`, `chat`) into FreeIPA DNS zones.
2. Update DHCP/router DNS and Kubernetes CoreDNS upstream forwarders to `192.168.106.211` and `192.168.106.212`.
3. Remove `bind9-deployment.yaml` and the `allow-ingress-to-bind9` / `allow-egress-from-bind9-to-freeipa` policies from `production-network-policy.yaml`.

---

## 3. Verification Results Log

Lab verification results recorded on `2026-11-26` against Rocky Linux 9.6 (`ipa-server-4.13.4-1.el9_9.1`, `krb5-server-1.21.1-10.el9_9.2`) and Fedora 45 KDE test workstation VM `106` (`192.168.106.53`):

| Check | Status | Date | Verified By | Notes / Output |
|-------|--------|------|-------------|----------------|
| Pre-flight permission names | **PASS** | 2026-11-26 | Lab run | Verified all 16 built-in permissions via `ipa permission-find --sizelimit=0 --raw` on `ehv2-prod-ipa-0001` (including `System: Read UPG Definition` required for `svc-portal` `ipa user-add`); Play 5 pre-flight assertions passed for all 16 permissions. |
| 1. Primary `ipactl` & `ipa-healthcheck` | **PASS** | 2026-11-26 | Lab run | All 9 FreeIPA services `RUNNING`; `ipa-healthcheck --failures-only` returned `[]`; forward A, reverse PTR, `_kerberos._udp` SRV, and `_kerberos` TXT records resolved cleanly. Transitional `bind9` forwarding from K8s (`192.168.106.201`) also verified for A/PTR/SRV after adding `allow-egress-from-bind9-to-freeipa`. |
| 2. Replica joined (`ipa-replica-manage list`) | **PASS** | 2026-11-26 | Lab run | Both `ehv2-prod-ipa-0001` and `ehv2-prod-ipa-0002` active masters with bidirectional `domain` and `ca` topology segments. |
| 3. Primary stopped -> replica `kinit` + LDAPS | **PASS** | 2026-11-26 | Lab run | With `ehv2-prod-ipa-0001` stopped (`Directory Service: STOPPED`), replica `ehv2-prod-ipa-0002` served `kinit admin` (`rc=0`) and CA-verified LDAPS `ldapsearch` as `keycloak-ldap` (`cn: employees` found). Primary restarted cleanly (`ipa-healthcheck` -> `[]`). |
| 4. RBAC `svc-portal` / `svc-provisioner` negative tests | **PASS** | 2026-11-26 | Lab run | `svc-portal` created `emp-a1b2c3d4`/`emp-deadbeef` and added them to `employees`, and was denied adding to `admins` and `ipa host-add`. `svc-provisioner` created host `emp-a1b2c3d4-ws01` + OTP + HBAC rule, and was denied `ipa user-add`. |
| 5. `keycloak-ldap` read-only (`ldapmodify` refused) | **PASS** | 2026-11-26 | Lab run | CA-verified LDAPS `ldapsearch` succeeded; `ldapmodify` refused with `Insufficient access (50)`. |
| 6. Test user `emp-...` forced password change + OTP | **PASS** | 2026-11-26 | Lab run | Newly created `emp-a1b2c3d4` password was immediately expired (`Password has expired`); rotated via FreeIPA self-service `/ipa/session/change_password` (`X-IPA-Pwchange-Result: ok`), after which `kinit emp-a1b2c3d4` succeeded. Global default auth type set to `otp` (D6). *(Note: on `ipa-server-4.13.4` / `krb5-server-1.21.1`, direct CLI `kinit`/`kpasswd` returned `CLIENT KEY EXPIRED` on `kadmin/changepw`; FreeIPA HTTPS `/ipa/session/change_password` works cleanly.)* |
| 7. Employee VM enrolment + HBAC allow/deny | **PASS** | 2026-11-26 | Lab run | Fedora 45 KDE VM `106` (`192.168.106.53`, `emp-a1b2c3d4-ws01.ipa.innovatech.internal`) enrolled automatically via cloud-init; `/run/ipa-otp` and `/usr/local/sbin/enrol-freeipa.sh` removed with zero OTP in `/var/log/cloud-init*.log`; `display-manager.service` active; real SSH login as `emp-a1b2c3d4` succeeded and auto-created `/home/emp-a1b2c3d4` (`0700`); active non-assigned employee `emp-deadbeef` (with valid Kerberos creds) was denied SSH (`Permission denied`) by HBAC (`allow_all` disabled). |
| 8. `ipa user-disable` + Keycloak session revocation | **Partial (FreeIPA PASS; Keycloak N/A)** | 2026-11-26 | Lab run | `svc-portal` disabled `emp-deadbeef` (`rc=0`); `kinit emp-deadbeef` rejected immediately (`Client's credentials have been revoked`). Keycloak Admin API logout step pending Keycloak deployment (out of scope for this PR). |
| 9. Primary 443/636 blocked -> Keycloak login failover | **Deferred (Keycloak out of scope)** | — | — | Run once Keycloak is deployed in namespace `identity` per `innovatech/docs/keycloak-ldap-federation.md` Check 3. |
| 10. Second Ansible run `changed=0` | **PASS** | 2026-11-26 | Lab run | Full 5-play `freeipa.yml` re-run completed with `ehv2-prod-ipa-0001: ok=44 changed=0 failed=0` and `ehv2-prod-ipa-0002: ok=14 changed=0 failed=0`. |

### Verified Built-In Permission Names (Rocky Linux 9.6 / FreeIPA 4.13.4 — Spec 5.2)

Verified on `ehv2-prod-ipa-0001.ipa.innovatech.internal` and configured in `innovatech/ansible/group_vars/freeipa.yml`:

```text
# svc-portal (plus custom scoped permission "Portal Manage Employee Group Membership")
System: Add Users
System: Add User to default group
System: Modify Users
System: Remove Users
System: Read UPG Definition
System: Read User Kerberos Login Attributes
System: Change User password
System: Unlock User

# svc-provisioner
System: Add Hosts
System: Modify Hosts
System: Remove Hosts
System: Manage Host Enrollment Password
System: Add HBAC Rule
System: Modify HBAC Rule
System: Delete HBAC Rule
System: Manage HBAC Rule Membership
```
