# HR Portal & Keycloak Quick Test Guide

**URLs:**
- **HR Portal:** `http://hr.innovatech.arpa` (or `https://hr.innovatech.arpa` once TLS is enabled on Ingress)
- **Keycloak Admin Console:** `http://keycloak.innovatech.arpa/admin`
- **FreeIPA Web UI:** `https://ehv2-prod-ipa-0001.ipa.innovatech.internal/ipa/ui/`

---

## 0. Client DNS Prerequisite

Point your workstation's DNS to `192.168.106.201` (cluster `bind9`, which resolves `*.innovatech.arpa` and forwards `ipa.innovatech.internal`), **or** add these entries to `/etc/hosts`:

```text
192.168.106.201 hr.innovatech.arpa keycloak.innovatech.arpa
192.168.106.211 ehv2-prod-ipa-0001.ipa.innovatech.internal
192.168.106.212 ehv2-prod-ipa-0002.ipa.innovatech.internal
```

---

## 1. Cluster Health Check

```bash
kubectl get pods -n identity -n hr-portal
```

Expected:
- `identity`: `keycloak-*` pods `1/1 Running`
- `hr-portal`: `hr-portal-postgres-0`, `hr-portal-backend-*`, and `hr-portal-frontend-*` all `1/1 Running`

Quick API reachability check (unauthenticated request should return `401 Unauthorized`):
```bash
curl -i http://hr.innovatech.arpa/api/me
```

---

## 2. Test 1 — Keycloak SSO Login (FreeIPA Federation)

1. Ensure you have a test HR admin user in FreeIPA (member of `hr-admin` and `employees`):
   ```bash
   # On ehv2-prod-ipa-0001
   kinit admin
   ipa group-add-member hr-admin --users=<your-test-uid>
   ```
2. Open `http://hr.innovatech.arpa` in your browser and click **Sign in with Keycloak SSO**.
3. Log in with your FreeIPA username and `<password>` (or `<password><6-digit-TOTP>` if OTP is enrolled).
4. **Expected:**
   - Redirected back to the HR Portal dashboard.
   - Top-right badge shows your FreeIPA username and `hr-admin` group.
   - **Negative check:** Sign in as a regular `employees`-only user (not in `hr-staff`/`hr-admin`/`it-admin`) -> API returns `403 Forbidden`.

---

## 3. Test 2 — Onboard an Employee (End-to-End FreeIPA Sync)

1. Click **+ Onboard Employee**.
2. Fill in first name, last name, email, department, job title, and optionally select any `role-*` group.
3. Click **Onboard Employee**.
4. **Expected:**
   - A modal displays the generated FreeIPA UID (`emp-<8 hex chars>`) and a **one-time temporary password**.
   - On `ehv2-prod-ipa-0001`, verify the user and group membership exist:
     ```bash
     ipa user-show emp-<8hex>
     ipa group-show employees | grep emp-<8hex>
     ```
   - Verify **zero passwords** are stored in the HR Portal database:
     ```bash
     kubectl exec -n hr-portal hr-portal-postgres-0 -- \
       psql -U hr_portal -d hr_portal -c "\d employees"
     ```
   - Open the **Audit Log** tab and confirm an `employee.onboard` entry was recorded with no password present.

---

## 4. Test 3 — First-Time Employee Password Change

1. Open `https://ehv2-prod-ipa-0001.ipa.innovatech.internal/ipa/ui/` and sign in with the newly created `emp-<8hex>` and its temporary password.
2. **Expected:** FreeIPA immediately forces a password change (min 12 chars, 3 character classes). After rotating the password, the employee can enroll a TOTP token under **Authentication → OTP Tokens → Add**.

---

## 5. Test 4 — Edit Profile & Role Groups

1. In the HR Portal, click **Manage** on the test employee.
2. Change the department/title or toggle a `role-*` group and click **Save Changes**.
3. **Expected:**
   - Updated in the Employee Directory and reflected in FreeIPA (`ipa user-show emp-<8hex>`).
   - `employee.update` entry appears in the **Audit Log** tab.

---

## 6. Test 5 — Offboard Employee & Immediate Session Revocation (Check 8)

1. Log in as the test employee in a separate private/incognito browser window via Keycloak (`http://keycloak.innovatech.arpa/realms/innovatech/account`) so an active SSO session exists.
2. In the HR Portal (as `hr-admin`), click **Manage** on that employee → enter a reason → **Confirm Offboarding**.
3. **Expected:**
   - Portal reports `FreeIPA disabled (true)` and `Keycloak sessions revoked (true)`.
   - Refreshing the employee's incognito window forces re-authentication, and logging in again is **rejected**.
   - On `ehv2-prod-ipa-0001`, `kinit emp-<8hex>` fails with `Client's credentials have been revoked`.
   - `employee.offboard` entry appears in the **Audit Log** tab.

---

## 7. Test 6 — FreeIPA Primary Failover (Check 9)

1. Stop FreeIPA on the primary server (`ehv2-prod-ipa-0001`):
   ```bash
   sudo ipactl stop
   ```
2. Immediately sign in to the HR Portal (`http://hr.innovatech.arpa`) 5 times in a row.
3. **Expected:** All 5 logins succeed via `ehv2-prod-ipa-0002` with zero HTTP 500 errors (`connectionPooling: false`).
4. Restart the primary server:
   ```bash
   sudo ipactl start
   ```
