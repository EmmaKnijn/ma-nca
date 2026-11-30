# Innovatech HR Portal & FreeIPA Operations Guide

**Requirements:** REQ-NCA-P3-01..13  
**Domain / Realm:** `ipa.innovatech.internal` / `IPA.INNOVATECH.INTERNAL`  
**FreeIPA Servers:**
- Primary: `https://ehv2-prod-ipa-0001.ipa.innovatech.internal` (`192.168.106.211`)
- Replica: `https://ehv2-prod-ipa-0002.ipa.innovatech.internal` (`192.168.106.212`)

> **Scope note:** This branch implements the **FreeIPA identity foundation, employee workstation enrolment, Kubernetes namespaces/NetworkPolicies (`identity`, `hr-portal`), and Keycloak LDAP federation design**. The HR Portal frontend/backend application and the Keycloak deployment manifests are not built in this repository yet — this guide documents how to use the live FreeIPA identity layer today and how the HR Portal connects to it once deployed.

---

## 1. Prerequisites for Accessing the FreeIPA Web UI

FreeIPA requires clients to reach it by **FQDN** (not raw IP) over HTTPS using the FreeIPA CA certificate:

1. **DNS:** Point your machine's DNS to `192.168.106.211` / `192.168.106.212` (or `192.168.106.201` while transitional `bind9` forwarding is active), or add to `/etc/hosts`:
   ```text
   192.168.106.211 ehv2-prod-ipa-0001.ipa.innovatech.internal
   192.168.106.212 ehv2-prod-ipa-0002.ipa.innovatech.internal
   ```
2. **CA Certificate (optional, removes browser TLS warning):** Copy `/etc/ipa/ca.crt` from `ehv2-prod-ipa-0001` and import it as a trusted root CA in your OS/browser.
3. **Web UI URL:** Open `https://ehv2-prod-ipa-0001.ipa.innovatech.internal/ipa/ui/` (or `.0002` for the replica).

> **Secrets policy:** Credentials are stored out-of-band and are **never committed to Git**. Obtain passwords from your operator password manager / out-of-band lab secrets store.

---

## 2. Accounts, Groups, and Roles

### Built-in & Service Accounts

| Account | Purpose | Auth Method | Rights |
|---------|---------|-------------|--------|
| `admin` | Break-glass IT administration | Password / Kerberos | Full FreeIPA admin (`admins` group, `allow_admins_all` HBAC) |
| `svc-portal` | HR Portal backend API | Password to JSON-RPC session endpoint (no OTP) | Add/modify/disable/remove users, manage passwords, and manage membership in **`employees` and `role-*` groups only**. Cannot modify `admins`, hosts, or HBAC/sudo rules. |
| `svc-provisioner` | Workstation provisioning workflow | Password / Kerberos (no OTP) | Add/modify/remove hosts, generate host OTPs, manage per-employee HBAC rules. Cannot create/modify users. |
| `keycloak-ldap` | Keycloak LDAP User Federation | Simple LDAPS bind (TCP 636) | Strictly **read-only** LDAP sysaccount (`uid=keycloak-ldap,cn=sysaccounts,cn=etc,dc=ipa,dc=innovatech,dc=internal`). |

### Core Groups

- `employees` — All active Innovatech employees
- `hr-staff` — HR Portal standard staff
- `hr-admin` — HR Portal administrators
- `it-admin` — IT administrators (mapped into Keycloak OIDC `groups` claim)
- `service-accounts` — Non-interactive service accounts (separate 365-day password policy)
- `role-<name>` — Per-role groups managed in Git via `innovatech/ansible/group_vars/freeipa.yml`

---

## 3. Day-to-Day Employee Lifecycle Workflows

### 3.1 Onboarding an Employee (HR Portal / `svc-portal`)

Employee logins follow the format `emp-<first 8 hex chars of employee UUID>` (e.g. `emp-a1b2c3d4`).

#### Via FreeIPA Web UI (manual / IT admin)
1. Log in to `https://ehv2-prod-ipa-0001.ipa.innovatech.internal/ipa/ui/`.
2. Go to **Identity → Users → Add**.
3. Enter `User login` (`emp-...`), first name, last name, and a temporary initial password (FreeIPA automatically marks admin-set passwords as expired so the employee must change it on first login).
4. Under **User Groups**, add the user to `employees` and any applicable `role-<name>` group.

#### Via FreeIPA JSON-RPC API (how the HR Portal backend authenticates as `svc-portal`)
```bash
# 1. Authenticate svc-portal to the FreeIPA JSON-RPC session endpoint
curl -sS --cacert /path/to/ipa-ca.crt -c cookies.txt \
  -H "Referer: https://ehv2-prod-ipa-0001.ipa.innovatech.internal/ipa" \
  -H "Content-Type: application/x-www-form-urlencoded" \
  --data-urlencode "user=svc-portal" \
  --data-urlencode "password=${SVC_PORTAL_PASSWORD}" \
  https://ehv2-prod-ipa-0001.ipa.innovatech.internal/ipa/session/login_password

# 2. Create an employee user (example JSON-RPC call)
curl -sS --cacert /path/to/ipa-ca.crt -b cookies.txt \
  -H "Referer: https://ehv2-prod-ipa-0001.ipa.innovatech.internal/ipa" \
  -H "Content-Type: application/json" \
  -d '{
    "method": "user_add",
    "params": [["emp-12345678"], {"givenname": "Jane", "sn": "Doe", "userpassword": "<TEMP_PASSWORD>"}],
    "id": 1
  }' \
  https://ehv2-prod-ipa-0001.ipa.innovatech.internal/ipa/session/json

# 3. Assign the employee to the employees group (and role-* groups)
curl -sS --cacert /path/to/ipa-ca.crt -b cookies.txt \
  -H "Referer: https://ehv2-prod-ipa-0001.ipa.innovatech.internal/ipa" \
  -H "Content-Type: application/json" \
  -d '{
    "method": "group_add_member",
    "params": [["employees"], {"user": ["emp-12345678"]}],
    "id": 2
  }' \
  https://ehv2-prod-ipa-0001.ipa.innovatech.internal/ipa/session/json
```

### 3.2 First-Time Employee Login & OTP Setup

1. **Change the temporary password:**
   - Open `https://ehv2-prod-ipa-0001.ipa.innovatech.internal/ipa/ui/` and sign in with `emp-...` and the temporary password — FreeIPA redirects to the password-change screen (`/ipa/session/change_password`).
   - Password policy requires **at least 12 characters** and **3 character classes** (90-day max lifetime, 5-password history).
2. **Enroll a TOTP second factor (D6):**
   - In the FreeIPA Web UI, go to **Authentication → OTP Tokens → Add**, choose **Time-based (TOTP)**, and scan the QR code with an authenticator app.
   - Once an OTP token is enrolled, authenticate by entering `<password><6-digit-code>` concatenated in the password field (both in FreeIPA and in Keycloak once deployed).

### 3.3 Provisioning & Logging Into an Employee Workstation (`svc-provisioner`)

Workstations use the Fedora 45 KDE cloud-init template (`VM 9002`, `innovatech/lab/templates/employee-vm-init.yaml.tftpl`) and a **separate per-employee Terraform stack** (see `innovatech/workstations/test-emp/` for the reference stack).

1. **Pre-create the host and per-employee HBAC rule as `svc-provisioner`:**
   ```bash
   kinit svc-provisioner
   ipa host-add emp-a1b2c3d4-ws01.ipa.innovatech.internal --random
   # Capture the generated OTP securely (never commit to Git)

   ipa hbacrule-add hbac-emp-a1b2c3d4-ws01
   ipa hbacrule-add-user hbac-emp-a1b2c3d4-ws01 --users=emp-a1b2c3d4
   ipa hbacrule-add-host hbac-emp-a1b2c3d4-ws01 --hosts=emp-a1b2c3d4-ws01.ipa.innovatech.internal
   ipa hbacrule-add-service hbac-emp-a1b2c3d4-ws01 --hbacsvcs=sshd --hbacsvcs=plasmalogin --hbacsvcs=sddm --hbacsvcs=systemd-user
   ```
2. **Deploy the VM** with `TF_VAR_ipa_otp` passed via environment variable. Cloud-init enrols the VM automatically, shreds `/run/ipa-otp`, and starts KDE Plasma (`display-manager.service`).
3. **Employee login:**
   - **Graphical console (Proxmox noVNC / SPICE):** Log in at the Plasma login screen with `emp-a1b2c3d4` and the employee's FreeIPA password (or password+OTP).
   - **SSH:** `ssh emp-a1b2c3d4@<workstation-ip-or-fqdn>` — home directory `/home/emp-a1b2c3d4` is created automatically (`--mkhomedir`). Other employees are denied by HBAC (`allow_all` is disabled).

### 3.4 Offboarding an Employee

1. **Disable the account in FreeIPA** (via HR Portal `svc-portal` JSON-RPC `user_disable` or Web UI **Identity → Users → Disable**):
   - Immediately revokes Kerberos authentication and workstation access.
2. **Revoke active Keycloak SSO sessions** (once Keycloak is deployed):
   - Call `POST /admin/realms/innovatech/users/{id}/logout` using the `portal-backend-admin` client (see `innovatech/docs/keycloak-ldap-federation.md`, Check 1).
3. **Decommission the employee workstation** (via `svc-provisioner`):
   - Destroy the employee's Terraform stack, then delete the per-employee HBAC rule (`ipa hbacrule-del hbac-<hostname>`) and FreeIPA host entry (`ipa host-del <fqdn>`).

---

## 4. Managing Roles & Sudo Rules via Git (FR-09)

Role definitions live in `innovatech/ansible/group_vars/freeipa.yml` under `freeipa_roles`:

```yaml
freeipa_roles:
  - name: developer
    group: role-developer
    description: "Software developer workstations"
    sudo_commands:
      - /usr/bin/systemctl restart docker
```

1. Open a PR editing `freeipa_roles` in `innovatech/ansible/group_vars/freeipa.yml` (Ansible Play 4 validates that every entry defines `name`, `group: role-<name>`, and a `sudo_commands` list).
2. After merging to `main`, trigger the **Ansible Deployment** GitHub Actions workflow manually via `workflow_dispatch` with `playbook: freeipa.yml` and `check_mode: false` (it never auto-runs on push).

---

## 5. Related Documentation

- `innovatech/docs/keycloak-ldap-federation.md` — Keycloak read-only LDAPS federation config, OIDC clients (`hr-portal`, `portal-backend-admin`), out-of-band Secrets, and failover checks.
- `innovatech/docs/freeipa-verification.md` — Perimeter firewall matrix, live verification procedures, and recorded test results.
