"""Merge the CSV files of several series into one series, for an overview chart.

Changes: writes one new CSV file (--out). It refuses to overwrite an existing file. The input files stay unchanged.
The steps are sorted from the highest memory limit to the lowest, then from the highest CPU limit.
If two files have the same memory and CPU pair, the rows of the later file win.
"""

import argparse
import csv
import sys
from pathlib import Path

from load_test import CSV_COLUMNS


def kind_of(pairs: list[tuple[int, float]]) -> str:
    """What changes in the merged steps: one CPU value means memory, one memory value means CPU."""
    if len({cpus for _, cpus in pairs}) == 1:
        return "memory"
    if len({memory for memory, _ in pairs}) == 1:
        return "cpu"
    return "both"


def merge_rows(row_lists: list[list[dict]], name: str) -> list[dict]:
    pairs: dict[tuple[int, float], list[dict]] = {}
    for rows in row_lists:
        by_pair: dict[tuple[int, float], list[dict]] = {}
        for row in rows:
            by_pair.setdefault((int(row["memory_mb"]), float(row["cpus"])), []).append(row)
        pairs.update(by_pair)
    lowered = kind_of(list(pairs))
    return [{**row, "series": name, "step": str(step), "lowered": lowered}
            for step, pair in enumerate(sorted(pairs, reverse=True), start=1) for row in pairs[pair]]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("csv", nargs="+", type=Path, help="CSV files of load_test.py, in order: a later file wins")
    parser.add_argument("--out", required=True, type=Path, help="the new CSV file; its name is the series name")
    args = parser.parse_args()

    if args.out.exists():
        print(f"{args.out} exists. Give another --out.", file=sys.stderr)
        return 1
    missing = [str(p) for p in args.csv if not p.is_file()]
    if missing:
        print(f"Missing CSV files: {', '.join(missing)}", file=sys.stderr)
        return 1
    row_lists = []
    for path in args.csv:
        with path.open(newline="", encoding="utf-8") as f:
            row_lists.append(list(csv.DictReader(f)))
    merged = merge_rows(row_lists, args.out.stem)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(merged)
    print(f"{args.out}: {len(merged)} rows, {len({r['step'] for r in merged})} steps")
    return 0


if __name__ == "__main__":
    sys.exit(main())
