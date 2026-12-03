"""Veri kalitesi uyarıları.

Revision ID: 0002_quality
Revises: 0001_initial
Create Date: 2026-12-03
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_quality"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "data_quality_issues",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("asset_id", sa.BigInteger(), nullable=False),
        sa.Column("issue_date", sa.Date(), nullable=False),
        sa.Column("issue_type", sa.String(length=32), nullable=False),
        sa.Column("details", postgresql.JSONB(), nullable=False),
        sa.Column("excluded_until", sa.Date(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"]),
        sa.UniqueConstraint(
            "asset_id",
            "issue_date",
            "issue_type",
            name="uq_quality_asset_date_type",
        ),
    )
    op.create_index(
        "ix_quality_asset_until",
        "data_quality_issues",
        ["asset_id", "excluded_until"],
    )


def downgrade() -> None:
    op.drop_index("ix_quality_asset_until", table_name="data_quality_issues")
    op.drop_table("data_quality_issues")
