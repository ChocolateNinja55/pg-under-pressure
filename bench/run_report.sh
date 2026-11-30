#!/usr/bin/env bash
# Runs every series of a series file, then draws the charts.
# Each run writes into a new folder results/<date>_<time>/, with run.log, status.txt and a copy of the series file.
# Older results stay unchanged. A failed series is written to failed.txt, and the next series starts.
# Usage: ./bench/run_report.sh [series-file]      (default: bench/series/lab_report.conf)
#        TIMEOUTS=10 ./bench/run_report.sh         (one short timeout for every series, for a quick check)
#        OUT=results/my_test ./bench/run_report.sh (another output folder)
#        CHART_LANG=both ./bench/run_report.sh     (chart text: en, pl or both; default en)
#        ONLY=name1,name2 ./bench/run_report.sh    (only these series and merge lines of the file;
#                                                  a merge line also needs its series in ONLY)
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
# tee ignores Ctrl+C. The log then keeps the last lines: the interrupt and the restore of postgres.
exec > >(trap '' INT; exec tee -a "$OUT/run.log") 2>&1
# Rich wraps tables at 80 columns when the output goes to a pipe.
export COLUMNS=${COLUMNS:-140}

# A global PYTHONPATH (for example from ROS) can shadow the packages of the Poetry environment.
py() { env -u PYTHONPATH poetry run python "$@"; }
stamp() { date '+%H:%M:%S'; }
status() { echo "$(date '+%Y-%m-%d %H:%M:%S')  $*" > "$OUT/status.txt"; }
started=$SECONDS
elapsed() { printf '%d:%02d:%02d' $(((SECONDS - started) / 3600)) $(((SECONDS - started) % 3600 / 60)) $(((SECONDS - started) % 60)); }

selected() { [[ -z ${ONLY:-} || ,$ONLY, == *,"$1",* ]]; }
total=0
while read -r name _; do
  [[ -z $name || $name == \#* || $name == defaults || $name == merge ]] && continue
  if selected "$name"; then
    total=$((total + 1))
  fi
done < "$SERIES_FILE"
if ((total == 0)); then
  echo "No series in $SERIES_FILE${ONLY:+ with the names $ONLY}" >&2
  exit 2
fi
echo "$(stamp) Run of $total series from $SERIES_FILE"
echo "$(stamp) Output: $OUT"

defaults=()
merges=()
number=0
while read -r name timeouts flags; do
  [[ -z $name || $name == \#* ]] && continue
  if [[ $name == defaults ]]; then
    read -ra defaults <<< "$timeouts $flags"
    continue
  fi
  if [[ $name == merge ]]; then
    if selected "$timeouts"; then
      merges+=("$timeouts $flags")
    fi
    continue
  fi
  selected "$name" || continue
  read -ra series_flags <<< "$flags"
  number=$((number + 1))
  echo
  echo "$(stamp) === series $number/$total: $name (elapsed $(elapsed))"
  status "working  series $number/$total: $name  (elapsed $(elapsed))"
  py load_test.py --yes --out "$OUT" --name "$name" --timeouts "${TIMEOUTS:-$timeouts}" \
    "${defaults[@]}" "${series_flags[@]}" < /dev/null
  code=$?
  if ((code == 130)); then
    status "interrupted  series $number/$total: $name  (elapsed $(elapsed))"
    echo "$(stamp) Interrupted in series $name after $(elapsed). The CSV files keep the rows written so far."
    exit 130
  fi
  if ((code != 0)); then
    echo "$name" >> "$OUT/failed.txt"
    echo "$(stamp) Series $name failed. See the output above."
  fi
done < "$SERIES_FILE"

# A line "merge <name> <series>,<series>" joins measured series into one overview series, after all series ran.
for merge in "${merges[@]}"; do
  read -r merged parts <<< "$merge"
  IFS=, read -ra sources <<< "$parts"
  files=()
  for source in "${sources[@]}"; do
    files+=("$OUT/$source.csv")
  done
  echo "$(stamp) === merge $merged: ${sources[*]}"
  if ! py merge_series.py --out "$OUT/$merged.csv" "${files[@]}"; then
    echo "merge $merged" >> "$OUT/failed.txt"
    echo "$(stamp) Merge $merged failed. See the output above."
  fi
done

echo
echo "$(stamp) === charts (elapsed $(elapsed))"
status "working  charts  (elapsed $(elapsed))"
py plot_results.py --yes --in "$OUT" --lang "${CHART_LANG:-en}"

if [[ -s "$OUT/failed.txt" ]]; then
  status "finished with errors  failed series: $(paste -sd, "$OUT/failed.txt")  (elapsed $(elapsed))"
  echo "$(stamp) Finished after $(elapsed). Failed series:"
  cat "$OUT/failed.txt"
  exit 1
fi
status "finished  $total series  (elapsed $(elapsed))"
echo "$(stamp) Finished after $(elapsed). Results: $OUT"
