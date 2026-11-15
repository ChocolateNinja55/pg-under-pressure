"""Loads the apartments_*.csv files into the listings table (each file once)."""

import csv
import logging
import re
from datetime import date
from pathlib import Path

import psycopg

log = logging.getLogger("loader")

FILE_PATTERN = re.compile(r"apartments_(?:(?P<rent>rent)_)?pl_(?P<year>\d{4})_(?P<month>\d{2})\.csv$")

# CSV column -> (table column, converter)
COLUMNS = {
    "id": ("listing_id", str),
    "city": ("city", str),
    "type": ("type", str),
    "squareMeters": ("square_meters", float),
    "rooms": ("rooms", "int"),
    "floor": ("floor", "int"),
    "floorCount": ("floor_count", "int"),
    "buildYear": ("build_year", "int"),
    "latitude": ("latitude", float),
    "longitude": ("longitude", float),
    "centreDistance": ("centre_distance", float),
    "poiCount": ("poi_count", "int"),
    "schoolDistance": ("school_distance", float),
    "clinicDistance": ("clinic_distance", float),
    "postOfficeDistance": ("post_office_distance", float),
    "kindergartenDistance": ("kindergarten_distance", float),
    "restaurantDistance": ("restaurant_distance", float),
    "collegeDistance": ("college_distance", float),
    "pharmacyDistance": ("pharmacy_distance", float),
    "ownership": ("ownership", str),
    "buildingMaterial": ("building_material", str),
    "condition": ("condition", str),
    "hasParkingSpace": ("has_parking_space", "bool"),
    "hasBalcony": ("has_balcony", "bool"),
    "hasElevator": ("has_elevator", "bool"),
    "hasSecurity": ("has_security", "bool"),
    "hasStorageRoom": ("has_storage_room", "bool"),
    "price": ("price", "int"),
}

TABLE_COLUMNS = ["offer_type", "snapshot_month"] + [target for target, _ in COLUMNS.values()]


def parse_file_name(name: str) -> tuple[str, date]:
    """'apartments_rent_pl_2024_01.csv' -> ('rent', date(2024, 1, 1))."""
    match = FILE_PATTERN.search(name)
    if not match:
        raise ValueError(f"Unexpected file name: {name}")
    offer_type = "rent" if match["rent"] else "sale"
    return offer_type, date(int(match["year"]), int(match["month"]), 1)


def convert(value: str, kind):
    if value == "":
        return None
    if kind == "int":
        return int(float(value))
    if kind == "bool":
        return value == "yes"
    return kind(value)


def transform_row(row: dict, offer_type: str, month: date) -> tuple:
    values = [convert(row[source], kind) for source, (_, kind) in COLUMNS.items()]
    return (offer_type, month, *values)


def load_file(conn: psycopg.Connection, path: Path) -> int:
    offer_type, month = parse_file_name(path.name)
    count = 0
    with conn.transaction(), conn.cursor() as cur:
        copy_sql = f"COPY listings ({', '.join(TABLE_COLUMNS)}) FROM STDIN"
        with cur.copy(copy_sql) as copy, path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                copy.write_row(transform_row(row, offer_type, month))
                count += 1
        cur.execute("INSERT INTO data_loads (file_name, row_count) VALUES (%s, %s)", (path.name, count))
    return count


def data_files(data_dir: Path) -> list[Path]:
    """CSV files with a name that parse_file_name accepts. Other names are skipped with a warning."""
    files = []
    for path in sorted(data_dir.glob("apartments_*.csv")):
        if FILE_PATTERN.search(path.name):
            files.append(path)
        else:
            log.warning("Skipping %s: unexpected file name", path.name)
    return files


def load_all(conn: psycopg.Connection, data_dir: Path) -> None:
    files = data_files(data_dir)
    if not files:
        log.warning("No CSV files found in %s", data_dir)
        return
    loaded = {name for (name,) in conn.execute("SELECT file_name FROM data_loads").fetchall()}
    for path in files:
        if path.name in loaded:
            continue
        rows = load_file(conn, path)
        log.info("Loaded %s (%d rows)", path.name, rows)
    conn.execute("ANALYZE listings")
    total = conn.execute("SELECT count(*) FROM listings").fetchone()[0]
    log.info("Data ready: %d listings from %d files", total, len(files))
