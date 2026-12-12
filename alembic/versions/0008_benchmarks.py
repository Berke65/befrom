"""Kıyas ayarları, mevduat oranı ve rastgele gün tekilliği.

Revision ID: 0008_benchmarks
Revises: 0007_shadow
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_benchmarks"
down_revision: str | None = "0007_shadow"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "settings",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", sa.Text(), nullable=False),
    )
    op.create_table(
        "benchmark_rates",
        sa.Column("series", sa.String(32), primary_key=True),
        sa.Column("observed_on", sa.Date(), primary_key=True),
        sa.Column("annual_rate", sa.Numeric(12, 6), nullable=False),
    )
    op.create_index(
        "uq_paper_random_day",
        "paper_positions",
        ["book", "asset_id", "signal_date"],
        unique=True,
        postgresql_where=sa.text("book = 'random'"),
    )


def downgrade() -> None:
    op.drop_index("uq_paper_random_day", table_name="paper_positions")
    op.drop_table("benchmark_rates")
    op.drop_table("settings")
