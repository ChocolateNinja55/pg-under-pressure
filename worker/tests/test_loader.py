from datetime import date

import pytest

from app.loader import TABLE_COLUMNS, data_files, parse_file_name, transform_row

HEADER = (
    "id,city,type,squareMeters,rooms,floor,floorCount,buildYear,latitude,longitude,centreDistance,poiCount,"
    "schoolDistance,clinicDistance,postOfficeDistance,kindergartenDistance,restaurantDistance,collegeDistance,"
    "pharmacyDistance,ownership,buildingMaterial,condition,hasParkingSpace,hasBalcony,hasElevator,hasSecurity,"
    "hasStorageRoom,price"
).split(",")
ROW = (
    "f8524536d4b09a0c8ccc0197ec9d7bde,szczecin,blockOfFlats,63.0,3.0,4.0,10.0,,53.3789332,14.6252957,6.53,9.0,"
    "0.118,1.389,0.628,0.105,1.652,,0.413,condominium,concreteSlab,,yes,yes,yes,no,yes,415000"
).split(",")


def test_parse_sale_file_name():
    assert parse_file_name("apartments_pl_2023_08.csv") == ("sale", date(2023, 8, 1))


def test_parse_rent_file_name():
    assert parse_file_name("/data/apartments_rent_pl_2024_06.csv") == ("rent", date(2024, 6, 1))


def test_parse_unknown_file_name():
    with pytest.raises(ValueError):
        parse_file_name("something.csv")


def test_data_files_skips_unexpected_names(tmp_path):
    for name in ["apartments_pl_2023_08.csv", "apartments_rent_pl_2024_06.csv", "apartments_pl_2023_08 (1).csv"]:
        (tmp_path / name).write_text("")
    assert [p.name for p in data_files(tmp_path)] == ["apartments_pl_2023_08.csv", "apartments_rent_pl_2024_06.csv"]


def test_transform_row():
    values = dict(zip(TABLE_COLUMNS, transform_row(dict(zip(HEADER, ROW)), "sale", date(2023, 8, 1))))
    assert values["offer_type"] == "sale"
    assert values["listing_id"] == "f8524536d4b09a0c8ccc0197ec9d7bde"
    assert values["rooms"] == 3
    assert values["square_meters"] == 63.0
    assert values["build_year"] is None
    assert values["condition"] is None
    assert values["has_parking_space"] is True
    assert values["has_security"] is False
    assert values["price"] == 415000
