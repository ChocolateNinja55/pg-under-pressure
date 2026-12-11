import csv
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import augment_to_million as aug  # noqa: E402

HEADER = (
    "id,city,type,squareMeters,rooms,floor,floorCount,buildYear,latitude,longitude,centreDistance,"
    "poiCount,schoolDistance,clinicDistance,postOfficeDistance,kindergartenDistance,restaurantDistance,"
    "collegeDistance,pharmacyDistance,ownership,buildingMaterial,condition,hasParkingSpace,hasBalcony,"
    "hasElevator,hasSecurity,hasStorageRoom,price"
)
SALE_ROWS = [
    "f8524536d4b09a0c8ccc0197ec9d7bde,szczecin,blockOfFlats,63.0,3.0,4.0,10.0,1980.0,53.3789332,14.6252957,"
    "6.53,9.0,0.118,1.389,0.628,0.105,1.652,,0.413,condominium,concreteSlab,,yes,yes,yes,no,yes,415000",
    "a0000000000000000000000000000001,krakow,,40.0,2.0,,4.0,,50.0155153,19.9243023,"
    "3.85,5.0,0.417,0.214,0.386,0.389,0.484,2.325,0.155,condominium,brick,low,yes,no,no,no,yes,300000",
]
RENT_ROWS = [
    "b0000000000000000000000000000001,warszawa,apartmentBuilding,33.95,1.0,1.0,2.0,2004.0,52.323515,"
    "21.0567734,10.38,13.0,0.42,4.42,0.165,0.192,0.162,3.954,0.173,condominium,brick,,yes,yes,yes,no,no,2209",
]


def write_csv(path: Path, rows: list[str]) -> None:
    path.write_text("\n".join([HEADER, *rows]) + "\n", encoding="utf-8")


def read_rows(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    write_csv(tmp_path / "apartments_pl_2024_01.csv", SALE_ROWS)
    write_csv(tmp_path / "apartments_rent_pl_2024_01.csv", RENT_ROWS)
    return tmp_path


def all_rows(data_dir: Path) -> list[dict]:
    return [r for p in sorted(data_dir.glob("apartments_*.csv")) for r in read_rows(p)]


def test_reaches_target_and_splits_in_proportion(data_dir: Path) -> None:
    report = aug.augment(data_dir, target=300, seed=42)

    assert sum(total for _, _, total in report) == 300
    assert len(all_rows(data_dir)) == 300
    assert dict((name, total) for name, _, total in report) == {
        "apartments_pl_2024_01.csv": 200,
        "apartments_rent_pl_2024_01.csv": 100,
    }


def test_keeps_originals_unchanged_and_first(data_dir: Path) -> None:
    before = read_rows(data_dir / "apartments_pl_2024_01.csv")
    aug.augment(data_dir, target=300, seed=42)
    after = read_rows(data_dir / "apartments_pl_2024_01.csv")

    assert after[: len(before)] == before


def test_synthetic_ids_are_new_unique_and_md5_length(data_dir: Path) -> None:
    aug.augment(data_dir, target=300, seed=42)
    rows = all_rows(data_dir)
    synthetic = [r["id"] for r in rows if r["id"].startswith("syn")]

    assert len(synthetic) == 297
    assert len({r["id"] for r in rows}) == 300
    assert all(len(i) == 32 for i in synthetic)


def test_same_seed_gives_same_files_and_rerun_is_stable(data_dir: Path, tmp_path_factory) -> None:
    other = tmp_path_factory.mktemp("other")
    for p in data_dir.glob("*.csv"):
        shutil.copy(p, other / p.name)

    aug.augment(data_dir, target=300, seed=42)
    first = {p.name: p.read_bytes() for p in data_dir.glob("*.csv")}
    aug.augment(data_dir, target=300, seed=42)  # files now already hold synthetic rows
    aug.augment(other, target=300, seed=42)

    assert {p.name: p.read_bytes() for p in data_dir.glob("*.csv")} == first
    assert {p.name: p.read_bytes() for p in other.glob("*.csv")} == first


def test_target_below_originals_strips_synthetic_rows(data_dir: Path) -> None:
    aug.augment(data_dir, target=300, seed=42)
    aug.augment(data_dir, target=0, seed=42)

    assert [r["id"] for r in all_rows(data_dir)] == [
        "f8524536d4b09a0c8ccc0197ec9d7bde",
        "a0000000000000000000000000000001",
        "b0000000000000000000000000000001",
    ]


def test_synthetic_values_stay_in_bounds(data_dir: Path) -> None:
    aug.augment(data_dir, target=3000, seed=7)
    sale = read_rows(data_dir / "apartments_pl_2024_01.csv")
    originals = {r["id"]: r for r in sale if not r["id"].startswith("syn")}
    synthetic = [r for r in sale if r["id"].startswith("syn")]

    for r in synthetic:
        assert 300000 <= int(r["price"]) <= 415000
        assert 25.0 <= float(r["squareMeters"]) <= 150.0
        assert r["city"] in {"szczecin", "krakow"}
        assert r["collegeDistance"] == "" or r["city"] == "krakow"
        if r["floor"] and r["floorCount"]:
            assert float(r["floor"]) <= float(r["floorCount"])
    # Empty source fields stay empty: krakow row has no floor and no buildYear.
    assert all(r["floor"] == "" and r["buildYear"] == "" for r in synthetic if r["city"] == "krakow")
    assert len(originals) == 2


def test_coordinates_move_a_few_hundred_metres(data_dir: Path) -> None:
    aug.augment(data_dir, target=1000, seed=1)
    rent = read_rows(data_dir / "apartments_rent_pl_2024_01.csv")

    for r in rent[1:]:
        assert abs(float(r["latitude"]) - 52.323515) <= aug.LAT_SHIFT_DEG
        assert abs(float(r["longitude"]) - 21.0567734) <= aug.LON_SHIFT_DEG
    assert len({r["latitude"] for r in rent}) > 1


def test_main_fails_without_files(tmp_path: Path, capsys) -> None:
    assert aug.main(["--data-dir", str(tmp_path)]) == 1
    assert "no apartments_*.csv files" in capsys.readouterr().err


def test_split_target_uses_largest_remainder() -> None:
    assert aug.split_target([1, 1, 1], 10) == [4, 3, 3]
    assert aug.split_target([5, 5], 4) == [5, 5]
