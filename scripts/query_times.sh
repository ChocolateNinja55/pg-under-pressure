#!/usr/bin/env bash
# Prints how long each dashboard query took the last time PostgreSQL finished it.
# Durations come from the postgres log. Only statements of at least 1 s are logged
# (log_min_duration_statement=1000 in docker-compose.limited.yml).
# Usage: ./scripts/query_times.sh
set -euo pipefail
cd "$(dirname "$0")/.."

# Read .env written on Windows (CRLF) or without a newline after the last line.
if [[ -f .env ]]; then
  while IFS='=' read -r key value || [[ -n $key ]]; do
    value=${value%$'\r'}
    [[ $key =~ ^[A-Z_]+$ ]] && [ -z "${!key:-}" ] && export "$key=$value"
  done < .env
fi

python3 - <<'PY'
import re
import subprocess
import sys
from collections import defaultdict

logs = subprocess.run(
    ["docker", "compose", "logs", "postgres", "--no-color"],
    check=False,
    capture_output=True,
    text=True,
)
if logs.returncode != 0:
    sys.exit(f"docker compose logs postgres failed: {logs.stderr.strip()}")
text = re.sub(r"\x1b\[[0-9;]*m", "", logs.stdout + logs.stderr)
if not text.strip():
    sys.exit("The postgres log is empty. Start the stack first.")
entries = []
current = []

def is_new_record(body: str) -> bool:
    return bool(re.match(r"\d{4}-\d{2}-\d{2} ", body))

for raw in text.splitlines():
    body = raw.split("|", 1)[1].strip() if "|" in raw else raw.strip()
    if not body:
        continue
    if is_new_record(body):
        if current:
            entries.append("\n".join(current))
        current = [body]
    elif current:
        current.append(body)
if current:
    entries.append("\n".join(current))

duration_re = re.compile(r"duration: ([\d.]+) ms\s+statement:\s*(.*)", re.S)
finished = []
for entry in entries:
    match = duration_re.search(entry)
    if match:
        finished.append((float(match.group(1)), match.group(2)))

PANELS = [
    ("Listings in database", ("as listings from listings",)),
    ("Last health check", ("latency_ms from health_checks order by checked_at desc",)),
    ("Health check latency", ("latency_ms as",)),
    ("Active queries", ("active_connections",)),
    ("Downtime events", ("from downtime_events",)),
    ("Median sale price per m² by month", ("as warszawa",)),
    ("Gross rental yield by city", ("with sale as", "12 * rent.price")),
    ("Similar listing pairs, last month", ("similar pairs",)),
    ("Sale listings within ~200 m", ("avg neighbours",)),
    ("Biggest price drops of the same listing", ("previous_price", "lag(price)")),
    ("Median price per m² by distance to centre", ("centre_distance", "sale pln/m")),
]

def matches(sql: str, needles: tuple[str, ...]) -> bool:
    folded = " ".join(sql.lower().split())
    return any(needle in folded for needle in needles)

by_panel = defaultdict(list)
for ms, sql in finished:
    folded_start = " ".join(sql.lower().split())
    if not folded_start.startswith(("select", "with")):
        continue
    for title, needles in PANELS:
        if matches(sql, needles):
            by_panel[title].append(ms)
            break

def fmt(ms: float) -> str:
    if ms >= 1000:
        return f"{ms / 1000:.1f} s"
    return f"{ms:.0f} ms"

print("Czas ukończonych zapytań z dashboardu (log PostgreSQL, próg 1 s)")
print(f"{'zapytanie':<48} {'ostatnio':>10} {'razy':>6} {'najdłużej':>10}")
print(f"{'-' * 48} {'-' * 10} {'-' * 6} {'-' * 10}")
for title, _needles in PANELS:
    times = by_panel[title]
    if not times:
        print(f"{title:<48} {'brak ≥ 1 s':>10} {'0':>6} {'—':>10}")
        continue
    print(f"{title:<48} {fmt(times[-1]):>10} {len(times):>6} {fmt(max(times)):>10}")
PY

echo
echo "Zapytania liczone w tej chwili:"
running=$(docker compose exec -T postgres psql -U "${POSTGRES_USER:-app}" -d "${POSTGRES_DB:-apartments}" -v ON_ERROR_STOP=1 -tA <<'SQL'
SELECT COALESCE(now() - query_start, interval '0') || E'\t' || left(regexp_replace(query, '\s+', ' ', 'g'), 90)
FROM pg_stat_activity
WHERE datname = current_database()
  AND state = 'active'
  AND query NOT ILIKE '%pg_stat_activity%'
ORDER BY query_start;
SQL
)
if [ -z "$running" ]; then
  echo "(brak)"
else
  printf '%s\n' "$running"
fi
