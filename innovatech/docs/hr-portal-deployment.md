# Keycloak & HR Portal Deployment Guide

**Requirements:** REQ-NCA-P3-01..13 (FR-02..15, NFR-01..09)  
**Namespaces:** `identity` (Keycloak 26, 2 HA replicas) and `hr-portal` (FastAPI backend, React SPA frontend, dedicated Postgres 16 StatefulSet)  
**URLs:**
- Keycloak SSO: `https://keycloak.innovatech.arpa`
- HR Portal: `https://hr.innovatech.arpa`

---

## 1. Prerequisites

1. FreeIPA primary (`192.168.106.211`) and replica (`192.168.106.212`) are deployed and healthy (see `innovatech/docs/freeipa-verification.md`).
2. Copy `/etc/ipa/ca.crt` from `ehv2-prod-ipa-0001` to your operator workstation (e.g., `/tmp/ipa-ca.crt`).
3. Create the `keycloak` database and dedicated DB user inside the existing `production` Postgres StatefulSet (`postgres-db-0`):

```bash
kubectl exec -it -n production postgres-db-0 -- psql -U postgres -c "
  CREATE USER keycloak WITH PASSWORD '<KEYCLOAK_DB_PASSWORD>';
  CREATE DATABASE keycloak OWNER keycloak;
"
```

---

## 2. Create Out-of-Band Kubernetes Secrets (Never Commit to Git)

### 2.1 Namespace `identity` (Keycloak)

```bash
kubectl apply -f innovatech/k8s/base/identity-namespace.yaml

kubectl create secret generic freeipa-ca -n identity \
  --from-file=ca.crt=/tmp/ipa-ca.crt

kubectl create secret generic keycloak-ldap-bind -n identity \
  --from-literal=bind_dn='uid=keycloak-ldap,cn=sysaccounts,cn=etc,dc=ipa,dc=innovatech,dc=internal' \
  --from-literal=bind_password='<KEYCLOAK_LDAP_PASSWORD>'

kubectl create secret generic keycloak-db-secret -n identity \
  --from-literal=username='keycloak' \
  --from-literal=password='<KEYCLOAK_DB_PASSWORD>'

kubectl create secret generic keycloak-bootstrap-admin -n identity \
  --from-literal=username='kc-admin' \
  --from-literal=password='<KEYCLOAK_ADMIN_PASSWORD>'

kubectl create secret generic keycloak-admin-clients -n identity \
  --from-literal=portal_backend_admin_secret='<PORTAL_BACKEND_ADMIN_SECRET>'
```

### 2.2 Namespace `hr-portal` (HR Portal + Dedicated Postgres)

```bash
kubectl apply -f innovatech/k8s/base/hr-portal-namespace.yaml

# Optional if GHCR packages are private:
kubectl create secret docker-registry ghcr-pull-secret -n hr-portal \
  --docker-server=ghcr.io \
  --docker-username='<GITHUB_USERNAME>' \
  --docker-password='<GHCR_READ_PAT>'

kubectl create secret generic hr-portal-db-secret -n hr-portal \
  --from-literal=username='hr_portal' \
  --from-literal=password='<HR_PORTAL_DB_PASSWORD>' \
  --from-literal=database_url='postgresql+psycopg://hr_portal:<HR_PORTAL_DB_PASSWORD>@hr-portal-postgres:5432/hr_portal'

kubectl create secret generic svc-portal-freeipa -n hr-portal \
  --from-literal=username='svc-portal' \
  --from-literal=password='<SVC_PORTAL_PASSWORD>' \
  --from-file=ca.crt=/tmp/ipa-ca.crt

kubectl create secret generic hr-portal-keycloak-admin -n hr-portal \
  --from-literal=client_secret='<PORTAL_BACKEND_ADMIN_SECRET>'

# Optional: enables "Provision / Decommission Workstation" workflow dispatch from the portal
kubectl create secret generic hr-portal-github-provisioner -n hr-portal \
  --from-literal=token='<GITHUB_FINE_GRAINED_PAT_ACTIONS_WRITE>'
```

### 2.3 GitHub Repository Secrets (for Workstation Provisioning Workflow)

Add these secrets in GitHub Settings → Secrets and variables → Actions if not already set:
- `FREEIPA_SVC_PROVISIONER_PASSWORD` — password of `svc-provisioner`
- `FREEIPA_CA_CERT_B64` — `base64 -w0 /tmp/ipa-ca.crt`

---

## 3. Deploy Manifests

```bash
# 1. Production Postgres NetworkPolicy update (allows Keycloak -> Postgres)
kubectl apply -f innovatech/k8s/base/production-network-policy.yaml

# 2. Keycloak in namespace `identity`
kubectl apply \
  -f innovatech/k8s/base/identity-network-policy.yaml \
  -f innovatech/k8s/base/keycloak-realm-configmap.yaml \
  -f innovatech/k8s/base/keycloak-deployment.yaml \
  -f innovatech/k8s/base/keycloak-ingress.yaml

kubectl rollout status -n identity deployment/keycloak --timeout=300s

# 3. HR Portal + dedicated Postgres in namespace `hr-portal`
kubectl apply \
  -f innovatech/k8s/base/hr-portal-network-policy.yaml \
  -f innovatech/k8s/base/hr-portal-postgres-deployment.yaml \
  -f innovatech/k8s/base/hr-portal-deployment.yaml \
  -f innovatech/k8s/base/hr-portal-ingress.yaml

kubectl rollout status -n hr-portal statefulset/hr-portal-postgres --timeout=180s
kubectl rollout status -n hr-portal deployment/hr-portal-backend --timeout=180s
kubectl rollout status -n hr-portal deployment/hr-portal-frontend --timeout=180s
```

---

## 4. Post-Deployment Verification (Checks 8 & 9)

1. Confirm Keycloak imported realm `innovatech` and synced FreeIPA groups (`hr-staff`, `hr-admin`, `it-admin`, `employees`, `role-*`).
2. Add an HR admin user to `hr-admin` in FreeIPA (`ipa group-add-member hr-admin --users=<uid>`) and sign in at `https://hr.innovatech.arpa` via Keycloak SSO.
3. Onboard a test employee via the HR Portal UI and verify:
   - The one-time initial password is displayed once and never persisted in Postgres (`SELECT * FROM employees;` has no password column).
   - The user appears in FreeIPA under `employees` and assigned `role-*` groups.
4. Execute **Check 1** (offboarding + immediate Keycloak session revocation), **Check 2** (expired password rejection), and **Check 3** (primary FreeIPA down -> 5 consecutive logins succeed with zero HTTP 500) from `innovatech/docs/keycloak-ldap-federation.md`, and record results in `innovatech/docs/freeipa-verification.md`.
