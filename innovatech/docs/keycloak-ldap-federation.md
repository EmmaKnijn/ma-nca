# Keycloak FreeIPA LDAP Federation & Client Design

**Requirements:** REQ-NCA-P3-05, FR-05, FR-13, FR-15, NFR-01, NFR-02, NFR-06, NFR-07, NFR-09  
**Decisions applied:** D1 (`ipa.innovatech.internal` / `IPA.INNOVATECH.INTERNAL`), D4 (`192.168.106.211`, `.212`), D6 (FreeIPA OTP), D7 (out-of-band secrets), D9 (`identity` & `hr-portal` namespaces, Keycloak DB in `production` Postgres), D11 (`svc-portal` JSON-RPC password auth).

> **Scope note:** Keycloak workload manifests (Deployment/StatefulSet, 2 replicas in namespace `identity`) are out of scope for this PR. This document defines the LDAP user federation settings, group mapper, OIDC clients, out-of-band Secret references, and runnable tests for known Keycloak LDAP edge cases.

---

## 1. Out-of-Band Secrets (Never Commit to Git)

Per D7 and `.gitignore` (`*secret*.yaml`), create these Secrets out-of-band before deploying Keycloak or the HR Portal backend:

| Secret Name | Namespace | Keys | Source |
|-------------|-----------|------|--------|
| `freeipa-ca` | `identity` | `ca.crt` | Copied from `/etc/ipa/ca.crt` on `ehv2-prod-ipa-0001` (imported into Keycloak Java truststore) |
| `keycloak-ldap-bind` | `identity` | `bind_dn`, `bind_password` | Read-only FreeIPA sysaccount `keycloak-ldap` |
| `svc-portal-freeipa` | `hr-portal` | `username`, `password`, `ca.crt` | `svc-portal` password for FreeIPA JSON-RPC session auth (D11) + FreeIPA CA |

Example out-of-band creation commands (run from an operator workstation, never stored in Git):

```bash
# 1. FreeIPA CA bundle (verify TLS — never disable certificate verification)
kubectl create secret generic freeipa-ca \
  -n identity \
  --from-file=ca.crt=/path/to/ipa-ca.crt

# 2. Read-only LDAP bind credentials for Keycloak
kubectl create secret generic keycloak-ldap-bind \
  -n identity \
  --from-literal=bind_dn='uid=keycloak-ldap,cn=sysaccounts,cn=etc,dc=ipa,dc=innovatech,dc=internal' \
  --from-literal=bind_password='<REDACTED>'
```

---

## 2. LDAP User Federation Settings

FreeIPA is the **single source of truth** for identity. Keycloak MUST be strictly **read-only** against FreeIPA over **LDAPS (TCP 636)** with TLS certificate verification against `freeipa-ca`.

| Setting | Value | Rationale |
|---------|-------|-----------|
| Vendor | `Red Hat Directory Server` (`rhds`) | Matches FreeIPA's 389 Directory Server |
| Connection URL | `ldaps://ehv2-prod-ipa-0001.ipa.innovatech.internal:636 ldaps://ehv2-prod-ipa-0002.ipa.innovatech.internal:636` | Both FreeIPA servers listed for HA failover (NFR-06) |
| Use Truststore SPI | `Only for ldaps` (`ldapsOnly`) | Verifies FreeIPA CA via mounted `freeipa-ca` truststore (NFR-02; never `never`/`insecure`) |
| Connection Pooling | **`OFF` (`false`)** | Prevents stale pooled connections returning HTTP 500 when the primary server goes down |
| Connection Timeout | `5000` (ms) | Fast failover to replica if primary is unreachable |
| Read Timeout | `10000` (ms) | Avoids hung logins on network partition |
| Bind Type | `simple` | Authenticated bind via dedicated read-only sysaccount |
| Bind DN | `uid=keycloak-ldap,cn=sysaccounts,cn=etc,dc=ipa,dc=innovatech,dc=internal` | Read-only `sysaccount` created in Play 5 |
| Bind Credential | `${vault.keycloak_ldap_bind_password}` (from Secret `keycloak-ldap-bind`) | Never stored in realm JSON or Git |
| Edit Mode | **`READ_ONLY`** | All identity writes go to FreeIPA API via `svc-portal` |
| Import Users | **`ON` (`true`)** | Enables Keycloak session management and role mapping |
| Sync Registrations | **`OFF` (`false`)** | Keycloak never creates users in FreeIPA |
| Users DN | `cn=users,cn=accounts,dc=ipa,dc=innovatech,dc=internal` | Standard FreeIPA user subtree |
| Username LDAP attribute | `uid` | Matches `emp-<8 hex chars>` login format (D10) |
| RDN LDAP attribute | `uid` | Standard FreeIPA RDN |
| UUID LDAP attribute | `ipaUniqueID` | Immutable FreeIPA entry UUID |
| User Object Classes | `inetOrgPerson, organizationalPerson, person, top` | Standard FreeIPA user classes |
| Custom User LDAP Filter | `(!(nsAccountLock=TRUE))` | Excludes disabled FreeIPA users from sync and login lookups |
| Cache Policy | `NO_CACHE` (or short `MAX_LIFESPAN` <= 60s) | Minimizes stale user state after disable/offboarding |
| Periodic Changed Users Sync | Enabled (every 300s) | Picks up group and attribute updates |

### Second Factor (D6 — FreeIPA OTP)

- Human users authenticate with **FreeIPA OTP** (password + 6-digit TOTP token concatenated in the password field).
- Keycloak delegates password+OTP verification directly to FreeIPA via LDAP simple bind over LDAPS.
- **Do NOT** enable a separate Keycloak OTP required action for federated users, as that would force double-OTP entry.

### Group Mapper (`freeipa-groups`)

Configure an LDAP `group-ldap-mapper` under the FreeIPA provider so FreeIPA groups (`hr-staff`, `hr-admin`, `it-admin`, `employees`, `role-*`) map into Keycloak groups and are emitted in OIDC tokens (satisfies FR-15 for `it-admin`):

| Setting | Value |
|---------|-------|
| Mapper Type | `group-ldap-mapper` |
| LDAP Groups DN | `cn=groups,cn=accounts,dc=ipa,dc=innovatech,dc=internal` |
| Group Name LDAP Attribute | `cn` |
| Group Object Classes | `ipausergroup, groupOfNames` |
| Membership LDAP Attribute | `member` |
| Membership Attribute Type | `DN` |
| Membership User LDAP Attribute | `uid` |
| Mode | **`READ_ONLY`** |
| User Groups Retrieve Strategy | `LOAD_GROUPS_BY_MEMBER_ATTRIBUTE` |
| Drop non-existing groups during sync | `ON` |

Add a realm-level **Group Membership** protocol mapper (`oidc-group-membership-mapper`) emitting claim `groups` (full group path = `false`, included in ID token, access token, and userinfo).

---

## 3. Secret-Free Realm Federation Fragment (Reference)

Importable JSON fragment for the `components` section of the Keycloak realm (placeholder secret reference only):

```json
{
  "org.keycloak.storage.UserStorageProvider": [
    {
      "name": "freeipa-ldap",
      "providerId": "ldap",
      "config": {
        "enabled": ["true"],
        "priority": ["0"],
        "vendor": ["rhds"],
        "connectionUrl": [
          "ldaps://ehv2-prod-ipa-0001.ipa.innovatech.internal:636 ldaps://ehv2-prod-ipa-0002.ipa.innovatech.internal:636"
        ],
        "useTruststoreSpi": ["ldapsOnly"],
        "connectionPooling": ["false"],
        "connectionTimeout": ["5000"],
        "readTimeout": ["10000"],
        "authType": ["simple"],
        "bindDn": [
          "uid=keycloak-ldap,cn=sysaccounts,cn=etc,dc=ipa,dc=innovatech,dc=internal"
        ],
        "bindCredential": ["${KEYCLOAK_LDAP_BIND_PASSWORD}"],
        "editMode": ["READ_ONLY"],
        "importEnabled": ["true"],
        "syncRegistrations": ["false"],
        "usersDn": ["cn=users,cn=accounts,dc=ipa,dc=innovatech,dc=internal"],
        "usernameLDAPAttribute": ["uid"],
        "rdnLDAPAttribute": ["uid"],
        "uuidLDAPAttribute": ["ipaUniqueID"],
        "userObjectClasses": ["inetOrgPerson, organizationalPerson, person, top"],
        "customUserSearchFilter": ["(!(nsAccountLock=TRUE))"],
        "cachePolicy": ["NO_CACHE"],
        "searchScope": ["1"],
        "pagination": ["true"],
        "batchSizeForSync": ["1000"],
        "changedSyncPeriod": ["300"],
        "fullSyncPeriod": ["86400"]
      },
      "subComponents": {
        "org.keycloak.storage.ldap.mappers.LDAPStorageMapper": [
          {
            "name": "freeipa-groups",
            "providerId": "group-ldap-mapper",
            "config": {
              "groups.dn": ["cn=groups,cn=accounts,dc=ipa,dc=innovatech,dc=internal"],
              "group.name.ldap.attribute": ["cn"],
              "group.object.classes": ["ipausergroup, groupOfNames"],
              "membership.ldap.attribute": ["member"],
              "membership.attribute.type": ["DN"],
              "membership.user.ldap.attribute": ["uid"],
              "mode": ["READ_ONLY"],
              "user.roles.retrieve.strategy": ["LOAD_GROUPS_BY_MEMBER_ATTRIBUTE"],
              "drop.non.existing.groups.during.sync": ["true"],
              "preserve.group.inheritance": ["false"]
            }
          }
        ]
      }
    }
  ]
}
```

---

## 4. OIDC Clients (Described — No Secrets Committed)

### 4.1 `hr-portal` (End-User Login)

| Property | Value |
|----------|-------|
| Client ID | `hr-portal` |
| Client Type | Public (`publicClient: true`, no client secret) |
| Flow | Standard Flow (Authorization Code) + **PKCE (`S256` enforced)** |
| Direct Access Grants / Implicit Flow | **Disabled** |
| Access Token Lifespan | Short (e.g. `300s` / 5 min) so revoked sessions cannot reuse tokens long |
| Protocol Mappers | Audience mapper targeting `hr-portal-backend`; Group Membership mapper (`groups` claim carrying `hr-staff`, `hr-admin`, `it-admin`, `employees`, `role-*`) |

### 4.2 `portal-backend-admin` (Session Revocation Only)

| Property | Value |
|----------|-------|
| Client ID | `portal-backend-admin` |
| Client Type | Confidential (`serviceAccountsEnabled: true`; secret stored out-of-band in `hr-portal` namespace) |
| Standard Flow / Implicit / Direct Grant | **Disabled** (Client Credentials only) |
| Service Account Roles | Minimal `realm-management` permission required to terminate user sessions (`POST /admin/realms/<realm>/users/{id}/logout`) — **not** full `realm-admin` |
| Network Path | `hr-portal` (`app: hr-portal-backend`) -> `identity` (`app: keycloak`:8080/8443), explicitly allowed in `identity-network-policy.yaml` and `hr-portal-network-policy.yaml` |

---

## 5. Runnable Verification Checks for Known Keycloak LDAP Defaults

The source design identifies three Keycloak LDAP default behaviours that MUST be explicitly verified after deployment.

### Check 1 — Disabled FreeIPA user keeps an active Keycloak session

**Risk:** Running `ipa user-disable <uid>` prevents *new* logins, but Keycloak keeps existing SSO sessions alive until explicitly revoked.

```bash
# 1. Log in as test user emp-00000001 via OIDC and save the access token & refresh token.
# 2. Disable the user in FreeIPA (on ehv2-prod-ipa-0001):
ipa user-disable emp-00000001

# 3. Verify new password+OTP login via Keycloak is rejected (custom filter !(nsAccountLock=TRUE) + bind fail).
# 4. Call Keycloak Admin API as portal-backend-admin to revoke active sessions:
KC_URL="https://keycloak.innovatech.arpa"
REALM="innovatech"
ADMIN_TOKEN=$(curl -sf -X POST "${KC_URL}/realms/${REALM}/protocol/openid-connect/token" \
  -d "grant_type=client_credentials" \
  -d "client_id=portal-backend-admin" \
  -d "client_secret=${PORTAL_BACKEND_ADMIN_SECRET}" | jq -r .access_token)

USER_ID=$(curl -sf -H "Authorization: Bearer ${ADMIN_TOKEN}" \
  "${KC_URL}/admin/realms/${REALM}/users?username=emp-00000001&exact=true" | jq -r '.[0].id')

curl -sf -X POST -H "Authorization: Bearer ${ADMIN_TOKEN}" \
  "${KC_URL}/admin/realms/${REALM}/users/${USER_ID}/logout"

# 5. Expected: refreshing the old token returns HTTP 400 (invalid_grant) and
#    calling the backend with the revoked/expired session is rejected (HTTP 401).
```

### Check 2 — Expired FreeIPA password login behaviour

**Risk:** Depending on LDAP password-policy enforcement and bind controls, a user with an expired FreeIPA password may unexpectedly authenticate via Keycloak instead of being forced to change it.

```bash
# 1. On ehv2-prod-ipa-0001, create a fresh test user (initial admin-set passwords in FreeIPA
#    are immediately expired by default) or expire an existing test user's password:
ipa user-add emp-00000002 --first=Expired --last=Test --password

# 2. Attempt to log in as emp-00000002 through Keycloak.
# 3. Expected: login is rejected until the password is changed in FreeIPA (via kinit/FreeIPA self-service),
#    because FreeIPA rejects expired-password binds and Keycloak Edit Mode is READ_ONLY.
#    If login unexpectedly succeeds, verify FreeIPA's krbPasswordExpiration enforcement and
#    389-ds password policy settings before go-live.
```

### Check 3 — Primary FreeIPA server down (connection pooling / HTTP 500 check)

**Risk:** With `connectionPooling = true`, Keycloak reuses dead sockets to `ehv2-prod-ipa-0001` and returns **HTTP 500** instead of failing over to `ehv2-prod-ipa-0002`.

```bash
# 1. Confirm connectionPooling is false in Keycloak LDAP federation config.
# 2. Simulate primary outage on ehv2-prod-ipa-0001 (block LDAPS 636 & HTTPS 443 from VLAN 106 or stop ipactl):
sudo firewall-cmd --add-rich-rule='rule family="ipv4" source address="192.168.106.0/24" port port="636" protocol="tcp" reject'
sudo firewall-cmd --add-rich-rule='rule family="ipv4" source address="192.168.106.0/24" port port="443" protocol="tcp" reject'

# 3. Immediately perform 5 consecutive logins to Keycloak as an active test user.
# 4. Expected: every login succeeds (HTTP 200/302, zero HTTP 500) via failover to
#    ehv2-prod-ipa-0002.ipa.innovatech.internal within connectionTimeout (5000ms).

# 5. Restore firewall rules on ehv2-prod-ipa-0001:
sudo firewall-cmd --remove-rich-rule='rule family="ipv4" source address="192.168.106.0/24" port port="636" protocol="tcp" reject'
sudo firewall-cmd --remove-rich-rule='rule family="ipv4" source address="192.168.106.0/24" port port="443" protocol="tcp" reject'
```
