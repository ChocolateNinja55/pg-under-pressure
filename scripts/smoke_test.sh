#!/usr/bin/env bash
# Minimal end-to-end check of a running stack. Usage: ./scripts/smoke_test.sh
# Runs every dashboard query through Grafana and prints how long it took.
set -euo pipefail
cd "$(dirname "$0")/.."
# Read .env like docker compose does: variables already set in the shell win.
while IFS='=' read -r key value; do
  [[ $key =~ ^[A-Z_]+$ ]] && [ -z "${!key:-}" ] && export "$key=$value"
done < .env

GRAFANA="http://localhost:${GRAFANA_HOST_PORT:-3001}"
NETDATA="http://localhost:${NETDATA_HOST_PORT:-19999}"
fail=0

check() {
  if eval "$2" >/dev/null 2>&1; then echo "OK   $1"; else echo "FAIL $1"; fail=1; fi
}

check "postgres accepts connections" "docker compose exec -T postgres pg_isready -U $POSTGRES_USER -d $POSTGRES_DB"
check "migrations applied (alembic at head)" \
  "docker compose exec -T postgres psql -U $POSTGRES_USER -d $POSTGRES_DB -tAc 'SELECT version_num FROM alembic_version' | grep -q 0002"
rows=$(docker compose exec -T postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc 'SELECT count(*) FROM listings' 2>/dev/null || echo 0)
check "data loaded ($rows listings)" "[ '$rows' -gt 0 ]"
check "worker writes health checks" \
  "docker compose exec -T postgres psql -U $POSTGRES_USER -d $POSTGRES_DB -tAc \"SELECT count(*) FROM health_checks WHERE checked_at > now() - interval '1 minute'\" | grep -qv '^0$'"
check "grafana is up" "curl -sf $GRAFANA/api/health"
check "grafana datasource works" "curl -sf -u admin:admin $GRAFANA/api/datasources/uid/apartments-pg/health"
check "netdata is up" "curl -sf $NETDATA/api/v1/info"
check "netdata collects postgres metrics" "curl -sf '$NETDATA/api/v1/charts' | grep postgres_apartments"

echo
echo "Dashboard queries through Grafana (City = All):"
dashboard=$(curl -sf -u admin:admin "$GRAFANA/api/dashboards/uid/apartments")
cities=$(docker compose exec -T postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc \
  "SELECT string_agg(quote_literal(city), ',') FROM (SELECT DISTINCT city FROM listings) c")
while IFS=$'\t' read -r title sql; do
  body=$(jq -n --arg sql "${sql//\$city/$cities}" \
    '{from: "now-30m", to: "now", queries: [{refId: "A", datasource: {uid: "apartments-pg"}, rawSql: $sql, format: "table"}]}')
  start=$(date +%s%N)
  response=$(curl -s -u admin:admin -H 'Content-Type: application/json' -d "$body" "$GRAFANA/api/ds/query")
  ms=$(( ($(date +%s%N) - start) / 1000000 ))
  error=$(echo "$response" | jq -r '.results.A.error // empty')
  if [ -n "$error" ]; then
    printf 'FAIL %6d ms  %s: %s\n' "$ms" "$title" "$error"; fail=1
  else
    printf 'OK   %6d ms  %s\n' "$ms" "$title"
  fi
done < <(echo "$dashboard" | jq -r '.dashboard.panels[] | select(.targets) | [.title, .targets[0].rawSql] | @tsv' | sed 's/\\n/ /g')

exit $fail
