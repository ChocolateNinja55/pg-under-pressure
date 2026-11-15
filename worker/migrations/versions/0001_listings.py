"""listings and data_loads

Revision ID: 0001
Revises:
Create Date: 2026-10-12
"""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "listings",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("listing_id", sa.String(length=32), nullable=False),
        sa.Column("offer_type", sa.String(length=4), nullable=False),
        sa.Column("snapshot_month", sa.Date(), nullable=False),
        sa.Column("city", sa.Text(), nullable=False),
        sa.Column("type", sa.Text(), nullable=True),
        sa.Column("square_meters", sa.Float(), nullable=True),
        sa.Column("rooms", sa.SmallInteger(), nullable=True),
        sa.Column("floor", sa.SmallInteger(), nullable=True),
        sa.Column("floor_count", sa.SmallInteger(), nullable=True),
        sa.Column("build_year", sa.SmallInteger(), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("centre_distance", sa.Float(), nullable=True),
        sa.Column("poi_count", sa.SmallInteger(), nullable=True),
        sa.Column("school_distance", sa.Float(), nullable=True),
        sa.Column("clinic_distance", sa.Float(), nullable=True),
        sa.Column("post_office_distance", sa.Float(), nullable=True),
        sa.Column("kindergarten_distance", sa.Float(), nullable=True),
        sa.Column("restaurant_distance", sa.Float(), nullable=True),
        sa.Column("college_distance", sa.Float(), nullable=True),
        sa.Column("pharmacy_distance", sa.Float(), nullable=True),
        sa.Column("ownership", sa.Text(), nullable=True),
        sa.Column("building_material", sa.Text(), nullable=True),
        sa.Column("condition", sa.Text(), nullable=True),
        sa.Column("has_parking_space", sa.Boolean(), nullable=True),
        sa.Column("has_balcony", sa.Boolean(), nullable=True),
        sa.Column("has_elevator", sa.Boolean(), nullable=True),
        sa.Column("has_security", sa.Boolean(), nullable=True),
        sa.Column("has_storage_room", sa.Boolean(), nullable=True),
        sa.Column("price", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_listings_offer_month_city", "listings", ["offer_type", "snapshot_month", "city"])
    op.create_index("ix_listings_listing_id", "listings", ["listing_id"])

    op.create_table(
        "data_loads",
        sa.Column("file_name", sa.Text(), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("loaded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("file_name"),
    )


def downgrade() -> None:
    op.drop_table("data_loads")
    op.drop_index("ix_listings_listing_id", table_name="listings")
    op.drop_index("ix_listings_offer_month_city", table_name="listings")
    op.drop_table("listings")
