"""Schema definition. Alembic compares it with the database for `alembic revision --autogenerate`."""

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    Index,
    Integer,
    MetaData,
    SmallInteger,
    String,
    Table,
    Text,
    func,
)

metadata = MetaData()

listings = Table(
    "listings",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("listing_id", String(32), nullable=False),
    Column("offer_type", String(4), nullable=False),  # 'sale' or 'rent'
    Column("snapshot_month", Date, nullable=False),
    Column("city", Text, nullable=False),
    Column("type", Text),
    Column("square_meters", Float),
    Column("rooms", SmallInteger),
    Column("floor", SmallInteger),
    Column("floor_count", SmallInteger),
    Column("build_year", SmallInteger),
    Column("latitude", Float),
    Column("longitude", Float),
    Column("centre_distance", Float),
    Column("poi_count", SmallInteger),
    Column("school_distance", Float),
    Column("clinic_distance", Float),
    Column("post_office_distance", Float),
    Column("kindergarten_distance", Float),
    Column("restaurant_distance", Float),
    Column("college_distance", Float),
    Column("pharmacy_distance", Float),
    Column("ownership", Text),
    Column("building_material", Text),
    Column("condition", Text),
    Column("has_parking_space", Boolean),
    Column("has_balcony", Boolean),
    Column("has_elevator", Boolean),
    Column("has_security", Boolean),
    Column("has_storage_room", Boolean),
    Column("price", Integer, nullable=False),
    Index("ix_listings_offer_month_city", "offer_type", "snapshot_month", "city"),
    Index("ix_listings_listing_id", "listing_id"),
)

data_loads = Table(
    "data_loads",
    metadata,
    Column("file_name", Text, primary_key=True),
    Column("row_count", Integer, nullable=False),
    Column("loaded_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

health_checks = Table(
    "health_checks",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("checked_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("latency_ms", Float, nullable=False),
    Column("active_connections", Integer, nullable=False),
    Index("ix_health_checks_checked_at", "checked_at"),
)

downtime_events = Table(
    "downtime_events",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("ended_at", DateTime(timezone=True), nullable=False),
    Column("duration_seconds", Float, nullable=False),
    Column("error", Text),
)
