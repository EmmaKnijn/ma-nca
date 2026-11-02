#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Rehearse PostgreSQL Migration to Aurora Serverless v2
# ==============================================================================

LAB_PGHOST="${LAB_PGHOST:-192.168.106.201}"
LAB_PGPORT="${LAB_PGPORT:-5432}"
LAB_PGUSER="${LAB_PGUSER:-postgres}"
DB_NAME="${DB_NAME:-grafana}"

AURORA_HOST="${AURORA_HOST:-db.innovatech.internal}"
AURORA_PORT="${AURORA_PORT:-5432}"
AURORA_USER="${AURORA_USER:-postgres}"
APP_USER="${APP_USER:-grafana_app}"

DUMP_FILE="/tmp/grafana_rehearsal_$(date +%Y%m%d_%H%M%S).dump"

echo "=== Step 1: Check Extensions in Lab PostgreSQL ==="
echo "Querying extensions installed on lab database '${DB_NAME}'..."
PGPASSWORD="${LAB_PGPASSWORD}" psql -h "$LAB_PGHOST" -p "$LAB_PGPORT" -U "$LAB_PGUSER" -d "$DB_NAME" -c \
  "SELECT extname, extversion FROM pg_extension;" || {
    echo "Warning: Unable to list extensions directly. Verify lab DB connection."
}

echo "=== Step 2: Dump Lab Database (pg_dump -Fc) ==="
echo "Exporting custom-format archive to ${DUMP_FILE}..."
PGPASSWORD="${LAB_PGPASSWORD}" pg_dump -h "$LAB_PGHOST" -p "$LAB_PGPORT" -U "$LAB_PGUSER" -d "$DB_NAME" \
  -Fc --no-owner --no-privileges -f "$DUMP_FILE"
echo "Dump completed. Size: $(du -h "$DUMP_FILE" | cut -f1)"

echo "=== Step 3: Ensure Database exists on Aurora ==="
PGPASSWORD="${AURORA_PGPASSWORD}" psql "host=$AURORA_HOST port=$AURORA_PORT user=$AURORA_USER dbname=postgres sslmode=verify-full sslrootcert=/etc/ssl/certs/rds-ca-bundle.pem" -c \
  "SELECT 1 FROM pg_database WHERE datname = '${DB_NAME}';" | grep -q 1 || \
PGPASSWORD="${AURORA_PGPASSWORD}" psql "host=$AURORA_HOST port=$AURORA_PORT user=$AURORA_USER dbname=postgres sslmode=verify-full sslrootcert=/etc/ssl/certs/rds-ca-bundle.pem" -c \
  "CREATE DATABASE ${DB_NAME};"

echo "=== Step 4: Restore into Aurora (pg_restore --no-owner) ==="
PGPASSWORD="${AURORA_PGPASSWORD}" pg_restore -h "$AURORA_HOST" -p "$AURORA_PORT" -U "$AURORA_USER" -d "$DB_NAME" \
  --no-owner --clean --if-exists "$DUMP_FILE" || true
echo "Restore completed."

echo "=== Step 5: Configure Application Role & Grants on Aurora ==="
if [ -n "${APP_PASSWORD:-}" ]; then
  PGPASSWORD="${AURORA_PGPASSWORD}" psql "host=$AURORA_HOST port=$AURORA_PORT user=$AURORA_USER dbname=$DB_NAME sslmode=verify-full sslrootcert=/etc/ssl/certs/rds-ca-bundle.pem" <<SQL
    DO \$\$
    BEGIN
      IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '${APP_USER}') THEN
        CREATE ROLE ${APP_USER} WITH LOGIN PASSWORD '${APP_PASSWORD}';
      ELSE
        ALTER ROLE ${APP_USER} WITH PASSWORD '${APP_PASSWORD}';
      END IF;
    END
    \$\$;

    GRANT CONNECT ON DATABASE ${DB_NAME} TO ${APP_USER};
    GRANT USAGE ON SCHEMA public TO ${APP_USER};
    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO ${APP_USER};
    GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO ${APP_USER};
    ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ${APP_USER};
    ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO ${APP_USER};
SQL
  echo "Application role '${APP_USER}' provisioned with least-privilege permissions."
fi

echo "=== Step 6: Verify Table Row Counts & Data Integrity ==="
TABLES=$(PGPASSWORD="${LAB_PGPASSWORD}" psql -h "$LAB_PGHOST" -p "$LAB_PGPORT" -U "$LAB_PGUSER" -d "$DB_NAME" -tAc \
  "SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE' ORDER BY table_name;")

echo "Comparing table row counts..."
printf "%-35s %-15s %-15s %-10s\n" "TABLE" "LAB COUNT" "AURORA COUNT" "STATUS"
printf "%-35s %-15s %-15s %-10s\n" "-----------------------------------" "---------------" "---------------" "----------"

MISMATCH=0
for T in $TABLES; do
  LAB_C=$(PGPASSWORD="${LAB_PGPASSWORD}" psql -h "$LAB_PGHOST" -p "$LAB_PGPORT" -U "$LAB_PGUSER" -d "$DB_NAME" -tAc "SELECT count(*) FROM \"$T\";")
  AURORA_C=$(PGPASSWORD="${AURORA_PGPASSWORD}" psql "host=$AURORA_HOST port=$AURORA_PORT user=$AURORA_USER dbname=$DB_NAME sslmode=verify-full sslrootcert=/etc/ssl/certs/rds-ca-bundle.pem" -tAc "SELECT count(*) FROM \"$T\";")
  
  if [ "$LAB_C" = "$AURORA_C" ]; then
    STATUS="OK"
  else
    STATUS="MISMATCH"
    MISMATCH=$((MISMATCH + 1))
  fi
  printf "%-35s %-15s %-15s %-10s\n" "$T" "$LAB_C" "$AURORA_C" "$STATUS"
done

rm -f "$DUMP_FILE"

if [ "$MISMATCH" -eq 0 ]; then
  echo "Rehearsal verification SUCCESSFUL: All tables match."
else
  echo "Rehearsal verification FAILED: Found $MISMATCH table count mismatches."
  exit 1
fi
