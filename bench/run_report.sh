#!/usr/bin/env bash
# Runs every series of a series file, then draws the charts.
# Each run writes into a new folder results/<date>_<time>/, with run.log, status.txt and a copy of the series file.
# Older results stay unchanged. A failed series is written to failed.txt, and the next series starts.
# Usage: ./bench/run_report.sh [series-file]      (default: bench/series/lab_report.conf)
#        TIMEOUTS=10 ./bench/run_report.sh         (one short timeout for every series, for a quick check)
#        OUT=results/my_test ./bench/run_report.sh (another output folder)
# Watch the progress from another terminal: watch cat results/<folder>/status.txt
set -uo pipefail

SERIES_FILE=$(realpath "${1:-$(dirname "$0")/series/lab_report.conf}")
if [[ ! -f $SERIES_FILE ]]; then
  echo "Series file not found: $SERIES_FILE" >&2
  exit 2
fi
OUT=$(realpath -m "${OUT:-$(dirname "$0")/../results/$(date +%Y-%m-%d_%H%M)}")
cd "$(dirname "$0")" || exit 1
mkdir -p "$OUT"
cp "$SERIES_FILE" "$OUT/series.conf"
exec > >(tee -a "$OUT/run.log") 2>&1
# Rich wraps tables at 80 columns when the output goes to a pipe.
export COLUMNS=${COLUMNS:-140}

# A global PYTHONPATH (for example from ROS) can shadow the packages of the Poetry environment.
py() { env -u PYTHONPATH poetry run python "$@"; }
stamp() { date '+%H:%M:%S'; }
status() { echo "$(date '+%Y-%m-%d %H:%M:%S')  $*" > "$OUT/status.txt"; }
started=$SECONDS
elapsed() { printf '%d:%02d:%02d' $(((SECONDS - started) / 3600)) $(((SECONDS - started) % 3600 / 60)) $(((SECONDS - started) % 60)); }

total=$(grep -cvE '^[[:space:]]*(#|$|defaults[[:space:]])' "$SERIES_FILE")
if ((total == 0)); then
  echo "No series in $SERIES_FILE" >&2
  exit 2
fi
echo "$(stamp) Run of $total series from $SERIES_FILE"
echo "$(stamp) Output: $OUT"

defaults=()
number=0
while read -r name timeouts flags; do
  [[ -z $name || $name == \#* ]] && continue
  if [[ $name == defaults ]]; then
    read -ra defaults <<< "$timeouts $flags"
    continue
  fi
  read -ra series_flags <<< "$flags"
  number=$((number + 1))
  echo
  echo "$(stamp) === series $number/$total: $name (elapsed $(elapsed))"
  status "working  series $number/$total: $name  (elapsed $(elapsed))"
  if ! py load_test.py --yes --out "$OUT" --name "$name" --timeouts "${TIMEOUTS:-$timeouts}" \
      "${defaults[@]}" "${series_flags[@]}" < /dev/null; then
    echo "$name" >> "$OUT/failed.txt"
    echo "$(stamp) Series $name failed. See the output above."
  fi
done < "$SERIES_FILE"

echo
echo "$(stamp) === charts (elapsed $(elapsed))"
status "working  charts  (elapsed $(elapsed))"
py plot_results.py --yes --in "$OUT"

if [[ -s "$OUT/failed.txt" ]]; then
  status "finished with errors  failed series: $(paste -sd, "$OUT/failed.txt")  (elapsed $(elapsed))"
  echo "$(stamp) Finished after $(elapsed). Failed series:"
  cat "$OUT/failed.txt"
  exit 1
fi
status "finished  $total series  (elapsed $(elapsed))"
echo "$(stamp) Finished after $(elapsed). Results: $OUT"
