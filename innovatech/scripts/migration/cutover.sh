#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Production Cutover: Lab PostgreSQL -> AWS Aurora Serverless v2
# ==============================================================================

KUBECONFIG="${KUBECONFIG:-/home/emma/Documents/GitHub/ma-nca/innovatech/ansible/kubeconfig}"
export KUBECONFIG

echo "=== Step 1: Pausing Writes - Scaling Grafana to 0 Replicas ==="
kubectl scale deployment grafana -n monitoring --replicas=0
kubectl rollout status deployment grafana -n monitoring --timeout=60s

echo "=== Step 2: Final Data Sync (Dump & Restore) ==="
"$(dirname "$0")/rehearse-migration.sh"

echo "=== Step 3: Update Kubernetes db-secret in monitoring and production namespaces ==="
if [ -n "${APP_PASSWORD:-}" ]; then
  kubectl create secret generic db-secret \
    --namespace=monitoring \
    --from-literal=password="${APP_PASSWORD}" \
    --dry-run=client -o yaml | kubectl apply -f -

  kubectl create secret generic db-secret \
    --namespace=production \
    --from-literal=password="${APP_PASSWORD}" \
    --dry-run=client -o yaml | kubectl apply -f -
fi

echo "=== Step 4: Patch Grafana Deployment to target Aurora with Auto-Pause Tuning ==="
kubectl patch deployment grafana -n monitoring --type='json' -p='[
  {"op": "replace", "path": "/spec/template/spec/containers/0/env/6/value", "value": "db.innovatech.internal:5432"},
  {"op": "replace", "path": "/spec/template/spec/containers/0/env/8/value", "value": "grafana_app"}
]'

# Add auto-pause pool tuning environment variables if not present
kubectl set env deployment/grafana -n monitoring \
  GF_DATABASE_MAX_IDLE_CONN="0" \
  GF_DATABASE_CONN_MAX_LIFETIME="60" \
  GF_DATABASE_CONNECTION_RETRIES="5" \
  GF_DATABASE_CONNECTION_RETRY_INTERVAL="5" \
  GF_DATABASE_QUERY_TIMEOUT="60"

echo "=== Step 5: Resume Grafana (Scaling back to 2 Replicas) ==="
kubectl scale deployment grafana -n monitoring --replicas=2
kubectl rollout status deployment grafana -n monitoring --timeout=180s

echo "=== Step 6: Mark Old Lab Database as Read-Only ==="
PGPASSWORD="${LAB_PGPASSWORD}" psql -h "${LAB_PGHOST:-192.168.106.201}" -U "${LAB_PGUSER:-postgres}" -d postgres -c \
  "ALTER DATABASE grafana SET default_transaction_read_only = true;"

echo "=== Step 7: Verify Application Health ==="
kubectl get pods -n monitoring -l app=grafana
echo "Cutover complete! Monitor logs with: kubectl logs -n monitoring -l app=grafana -f"
