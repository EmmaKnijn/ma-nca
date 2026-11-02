#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Emergency Rollback: Revert Grafana to Local Lab PostgreSQL
# ==============================================================================

KUBECONFIG="${KUBECONFIG:-/home/emma/Documents/GitHub/ma-nca/innovatech/ansible/kubeconfig}"
export KUBECONFIG

echo "=== Step 1: Pausing Writes - Scaling Grafana to 0 Replicas ==="
kubectl scale deployment grafana -n monitoring --replicas=0
kubectl rollout status deployment grafana -n monitoring --timeout=60s

echo "=== Step 2: Restore Original Lab Database Password in db-secret ==="
if [ -n "${LAB_PGPASSWORD:-}" ]; then
  kubectl create secret generic db-secret \
    --namespace=monitoring \
    --from-literal=password="${LAB_PGPASSWORD}" \
    --dry-run=client -o yaml | kubectl apply -f -

  kubectl create secret generic db-secret \
    --namespace=production \
    --from-literal=password="${LAB_PGPASSWORD}" \
    --dry-run=client -o yaml | kubectl apply -f -
fi

echo "=== Step 3: Re-enable Read-Write on Lab PostgreSQL ==="
PGPASSWORD="${LAB_PGPASSWORD}" psql -h "${LAB_PGHOST:-192.168.106.201}" -U "${LAB_PGUSER:-postgres}" -d postgres -c \
  "ALTER DATABASE grafana SET default_transaction_read_only = false;"

echo "=== Step 4: Revert Grafana Deployment to Local Lab Service ==="
kubectl patch deployment grafana -n monitoring --type='json' -p='[
  {"op": "replace", "path": "/spec/template/spec/containers/0/env/6/value", "value": "postgres.production.svc.cluster.local:5432"},
  {"op": "replace", "path": "/spec/template/spec/containers/0/env/8/value", "value": "postgres"}
]'

echo "=== Step 5: Restart Grafana (Scaling back to 2 Replicas) ==="
kubectl scale deployment grafana -n monitoring --replicas=2
kubectl rollout status deployment grafana -n monitoring --timeout=180s

echo "Rollback complete! Local lab PostgreSQL is active."
