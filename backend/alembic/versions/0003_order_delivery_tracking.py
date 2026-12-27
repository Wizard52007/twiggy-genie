"""order_delivery_tracking

Revision ID: 0003_order_delivery_tracking
Revises: 0002_conversations_and_messages
Create Date: 2026-12-27 19:45:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0003_order_delivery_tracking"
down_revision: str | Sequence[str] | None = "0002_conversations_and_messages"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _portable_json() -> sa.JSON:
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "order_tracking",
        sa.Column("order_id", sa.String(length=24), nullable=False),
        sa.Column("restaurant_lat", sa.Float(), nullable=False),
        sa.Column("restaurant_lng", sa.Float(), nullable=False),
        sa.Column("destination_lat", sa.Float(), nullable=False),
        sa.Column("destination_lng", sa.Float(), nullable=False),
        sa.Column("rider_lat", sa.Float(), nullable=False),
        sa.Column("rider_lng", sa.Float(), nullable=False),
        sa.Column("heading_deg", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("route_points", _portable_json(), nullable=False),
        sa.Column("route_source", sa.String(length=16), nullable=False, server_default="fallback"),
        sa.Column("osrm_attempted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("distance_km", sa.Numeric(precision=6, scale=2), nullable=False),
        sa.Column("progress", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("eta_minutes", sa.SmallInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "route_source IN ('osrm', 'fallback')",
            name=op.f("ck_order_tracking_route_source_enum"),
        ),
        sa.CheckConstraint(
            "progress >= 0.0 AND progress <= 1.0",
            name=op.f("ck_order_tracking_progress_range"),
        ),
        sa.CheckConstraint(
            "eta_minutes >= 0",
            name=op.f("ck_order_tracking_eta_non_negative"),
        ),
        sa.CheckConstraint(
            "distance_km >= 0",
            name=op.f("ck_order_tracking_distance_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name=op.f("fk_order_tracking_order_id_orders"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("order_id", name=op.f("pk_order_tracking")),
    )


def downgrade() -> None:
    op.drop_table("order_tracking")
