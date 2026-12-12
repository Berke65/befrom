"""Gölge pozisyon ve mumun ilk görülen kapanış/hacmi.

Revision ID: 0007_shadow
Revises: 0006_slots
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_shadow"
down_revision: str | None = "0006_slots"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("price_history", sa.Column("first_seen_close", sa.Numeric(20, 8), nullable=True))
    op.add_column(
        "price_history", sa.Column("first_seen_volume", sa.Numeric(24, 4), nullable=True)
    )
    op.create_table(
        "paper_positions",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("book", sa.String(16), nullable=False),
        sa.Column("signal_id", sa.BigInteger(), sa.ForeignKey("signals.id"), nullable=True),
        sa.Column("asset_id", sa.BigInteger(), sa.ForeignKey("assets.id"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("quantity", sa.Numeric(20, 8), nullable=False),
        sa.Column("stop_price", sa.Numeric(20, 8), nullable=False),
        sa.Column("signal_date", sa.Date(), nullable=False),
        sa.Column("entry_date", sa.Date(), nullable=True),
        sa.Column("entry_price", sa.Numeric(20, 8), nullable=True),
        sa.Column("exit_date", sa.Date(), nullable=True),
        sa.Column("exit_price", sa.Numeric(20, 8), nullable=True),
        sa.Column("exit_reason", sa.String(16), nullable=True),
        sa.CheckConstraint("book IN ('shadow', 'random')", name="ck_paper_positions_book"),
        sa.CheckConstraint(
            "status IN ('waiting_entry', 'open', 'closed')",
            name="ck_paper_positions_status",
        ),
        sa.CheckConstraint(
            "exit_reason IS NULL OR exit_reason IN ('gap', 'stop', 'horizon')",
            name="ck_paper_positions_exit_reason",
        ),
    )
    op.create_index(
        "uq_paper_book_signal",
        "paper_positions",
        ["book", "signal_id"],
        unique=True,
        postgresql_where=sa.text("signal_id IS NOT NULL"),
    )
    op.create_table(
        "paper_snapshots",
        sa.Column(
            "position_id",
            sa.BigInteger(),
            sa.ForeignKey("paper_positions.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("snapshot_date", sa.Date(), primary_key=True),
        sa.Column("close", sa.Numeric(20, 8), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("paper_snapshots")
    op.drop_index("uq_paper_book_signal", table_name="paper_positions")
    op.drop_table("paper_positions")
    op.drop_column("price_history", "first_seen_volume")
    op.drop_column("price_history", "first_seen_close")
