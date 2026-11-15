#!/usr/bin/env bash
# Counts data rows in data/apartments_*.csv (the header line is excluded).
# Usage: ./scripts/count_records.sh
set -euo pipefail
cd "$(dirname "$0")/.."

shopt -s nullglob
files=(data/apartments_*.csv)
if ((${#files[@]} == 0)); then
  echo "Brak plików data/apartments_*.csv" >&2
  exit 1
fi

printf '%-36s %10s\n' 'plik' 'wiersze'
printf '%-36s %10s\n' '------------------------------------' '----------'

total=0
sale=0
rent=0
for path in "${files[@]}"; do
  rows=$(($(wc -l < "$path") - 1))
  printf '%-36s %10d\n' "$(basename "$path")" "$rows"
  total=$((total + rows))
  if [[ $(basename "$path") == apartments_rent_* ]]; then
    rent=$((rent + rows))
  else
    sale=$((sale + rows))
  fi
done

read -r original synthetic < <(
  awk -F, 'FNR == 1 { next } $1 ~ /^syn/ { synthetic++ } { total++ }
    END { printf "%d %d\n", total - synthetic, synthetic + 0 }' "${files[@]}"
)

echo
printf '%-12s %10d\n' 'sprzedaż' "$sale"
printf '%-12s %10d\n' 'najem' "$rent"
printf '%-12s %10d\n' 'oryginalne' "$original"
printf '%-12s %10d\n' 'dopisane' "$synthetic"
printf '%-12s %10d\n' 'razem' "$total"
