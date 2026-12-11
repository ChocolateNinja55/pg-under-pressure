#!/usr/bin/env python3
"""Add synthetic rows to data/apartments_*.csv until the files hold a target row count.

Each synthetic row is a changed copy of a random original row from the same file,
so the offer type and the month stay the same. Its id starts with "syn".
The script first drops the synthetic rows that a file already has, so a second run
gives the same files as the first. Standard library only.

    python3 scripts/augment_to_million.py              # 1,000,000 rows, seed 42
    python3 scripts/augment_to_million.py --target 0   # originals only
"""

import argparse
import csv
import os
import random
import sys
import tempfile
from pathlib import Path

SYN_PREFIX = "syn"
ID_LENGTH = 32  # same length as the MD5 ids of the source data
DEFAULT_TARGET = 1_000_000
DEFAULT_SEED = 42

PRICE_FACTOR = (0.85, 1.15)
AREA_FACTOR = (0.95, 1.05)
AREA_SHIFT_M2 = (-2.0, 2.0)
AREA_RANGE_M2 = (25.0, 150.0)
# About 330 m north-south and 300 m east-west at Polish latitudes.
LAT_SHIFT_DEG = 0.003
LON_SHIFT_DEG = 0.0045
DISTANCE_FACTOR = (0.9, 1.1)
# Share of rows in which a discrete field (rooms, floor, a yes/no flag ...) changes.
DISCRETE_CHANGE_SHARE = 0.2

DISTANCE_COLUMNS = (
    "centreDistance",
    "schoolDistance",
    "clinicDistance",
    "postOfficeDistance",
    "kindergartenDistance",
    "restaurantDistance",
    "collegeDistance",
    "pharmacyDistance",
)
STEP_COLUMNS = {"rooms": 1, "floor": 1, "floorCount": 1, "buildYear": 5, "poiCount": 2}
FLAG_COLUMNS = ("hasParkingSpace", "hasBalcony", "hasElevator", "hasSecurity", "hasStorageRoom")
CATEGORY_COLUMNS = ("type", "ownership", "buildingMaterial", "condition")


def is_synthetic(row: dict) -> bool:
    return row["id"].startswith(SYN_PREFIX)


def decimals(text: str) -> int:
    return len(text.split(".", 1)[1]) if "." in text else 0


def fmt(value: float, like: str) -> str:
    """Format value with the number of decimals of the source text."""
    places = decimals(like)
    return f"{value:.{places}f}" if places else str(round(value))


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


class FileStats:
    """Observed ranges and category values of the original rows of one file."""

    def __init__(self, rows: list[dict]):
        self.ranges: dict[str, tuple[float, float]] = {}
        for column in ("price", "latitude", "longitude", *DISTANCE_COLUMNS, *STEP_COLUMNS):
            values = [float(r[column]) for r in rows if r[column]]
            if values:
                self.ranges[column] = (min(values), max(values))
        self.categories = {
            column: sorted({r[column] for r in rows if r[column]}) for column in CATEGORY_COLUMNS
        }


def new_id(rng: random.Random, used: set[str]) -> str:
    while True:
        candidate = SYN_PREFIX + f"{rng.getrandbits(4 * (ID_LENGTH - len(SYN_PREFIX))):0{ID_LENGTH - len(SYN_PREFIX)}x}"
        if candidate not in used:
            used.add(candidate)
            return candidate


def perturb(row: dict, stats: FileStats, rng: random.Random, used_ids: set[str]) -> dict:
    """Return a changed copy of row. Empty fields stay empty."""
    out = dict(row)
    out["id"] = new_id(rng, used_ids)

    def scaled(column: str, factor: tuple[float, float]) -> None:
        if out[column] and column in stats.ranges:
            value = float(out[column]) * rng.uniform(*factor)
            out[column] = fmt(clamp(value, *stats.ranges[column]), row[column])

    scaled("price", PRICE_FACTOR)

    area = float(row["squareMeters"]) * rng.uniform(*AREA_FACTOR) + rng.uniform(*AREA_SHIFT_M2)
    out["squareMeters"] = f"{clamp(area, *AREA_RANGE_M2):.2f}"

    for column, shift in (("latitude", LAT_SHIFT_DEG), ("longitude", LON_SHIFT_DEG)):
        if out[column]:
            out[column] = fmt(float(row[column]) + rng.uniform(-shift, shift), row[column])

    for column in DISTANCE_COLUMNS:
        scaled(column, DISTANCE_FACTOR)

    for column, step in STEP_COLUMNS.items():
        if out[column] and column in stats.ranges and rng.random() < DISCRETE_CHANGE_SHARE:
            value = float(row[column]) + rng.randint(-step, step)
            out[column] = fmt(clamp(value, *stats.ranges[column]), row[column])
    if out["floor"] and out["floorCount"] and float(out["floor"]) > float(out["floorCount"]):
        out["floor"] = out["floorCount"]

    for column in FLAG_COLUMNS:
        if out[column] in ("yes", "no") and rng.random() < DISCRETE_CHANGE_SHARE:
            out[column] = "no" if out[column] == "yes" else "yes"

    for column in CATEGORY_COLUMNS:
        if out[column] and stats.categories[column] and rng.random() < DISCRETE_CHANGE_SHARE:
            out[column] = rng.choice(stats.categories[column])

    return out


def read_originals(path: Path) -> tuple[list[str], list[dict]]:
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        return list(reader.fieldnames or []), [r for r in reader if not is_synthetic(r)]


def split_target(sizes: list[int], target: int) -> list[int]:
    """Split target rows over files in proportion to their original sizes (largest remainder)."""
    total = sum(sizes)
    if target <= total:
        return list(sizes)
    exact = [s * target / total for s in sizes]
    counts = [int(x) for x in exact]
    by_remainder = sorted(range(len(sizes)), key=lambda i: exact[i] - counts[i], reverse=True)
    for i in by_remainder[: target - sum(counts)]:
        counts[i] += 1
    return counts


def write_atomic(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def augment(data_dir: Path, target: int, seed: int) -> list[tuple[str, int, int]]:
    """Rewrite every apartments_*.csv file in data_dir. Return (name, originals, total) per file."""
    paths = sorted(data_dir.glob("apartments_*.csv"))
    if not paths:
        raise FileNotFoundError(f"no apartments_*.csv files in {data_dir}")
    files = [(path, *read_originals(path)) for path in paths]
    totals = split_target([len(rows) for _, _, rows in files], target)

    rng = random.Random(seed)
    used_ids = {r["id"] for _, _, rows in files for r in rows}
    report = []
    for (path, fieldnames, originals), total in zip(files, totals):
        if not originals:
            raise ValueError(f"{path.name} has no original rows")
        stats = FileStats(originals)
        synthetic = [
            perturb(rng.choice(originals), stats, rng, used_ids) for _ in range(total - len(originals))
        ]
        write_atomic(path, fieldnames, originals + synthetic)
        report.append((path.name, len(originals), total))
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parent.parent / "data")
    parser.add_argument("--target", type=int, default=DEFAULT_TARGET,
                        help="total rows in all files; at or below the original count, only originals are kept")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args(argv)
    if args.target < 0:
        parser.error("--target must be 0 or more")

    try:
        report = augment(args.data_dir, args.target, args.seed)
    except (FileNotFoundError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    for name, originals, total in report:
        print(f"{name}: {originals} original, {total} total")
    print(f"all files: {sum(o for _, o, _ in report)} original, {sum(t for _, _, t in report)} total")
    return 0


if __name__ == "__main__":
    sys.exit(main())
