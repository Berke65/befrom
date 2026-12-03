"""Faz 1 tabloları.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-03
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

asset_type = postgresql.ENUM(
    "stock", "crypto", "commodity", name="asset_type", create_type=False
)


def upgrade() -> None:
    bind = op.get_bind()
    postgresql.ENUM("stock", "crypto", "commodity", name="asset_type").create(
        bind, checkfirst=True
    )

    op.create_table(
        "assets",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("asset_type", asset_type, nullable=False),
        sa.Column("is_bist30", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_bist100", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_benchmark", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("symbol", name="uq_assets_symbol"),
    )
    op.create_index("ix_assets_type_active", "assets", ["asset_type", "is_active"])

    op.create_table(
        "price_history",
        sa.Column("asset_id", sa.BigInteger(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("open", sa.Numeric(20, 8), nullable=False),
        sa.Column("high", sa.Numeric(20, 8), nullable=False),
        sa.Column("low", sa.Numeric(20, 8), nullable=False),
        sa.Column("close", sa.Numeric(20, 8), nullable=False),
        sa.Column("volume", sa.Numeric(24, 4), nullable=False),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("asset_id", "date", name="pk_price_history"),
    )

    op.create_table(
        "rule_weights",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("rule_name", sa.String(length=64), nullable=False),
        sa.Column("asset_type", asset_type, nullable=False),
        sa.Column("weight", sa.Numeric(6, 2), nullable=False),
        sa.Column("hit_rate", sa.Numeric(7, 4), nullable=True),
        sa.Column("sample_size", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("rule_name", "asset_type", name="uq_rule_weights_rule_type"),
    )

    op.create_table(
        "signals",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("asset_id", sa.BigInteger(), nullable=False),
        sa.Column("signal_date", sa.Date(), nullable=False),
        sa.Column("price", sa.Numeric(20, 8), nullable=False),
        sa.Column("total_score", sa.Numeric(6, 2), nullable=False),
        sa.Column("triggered_rules", postgresql.JSONB(), nullable=False),
        sa.Column("indicators_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("suggested_amount_try", sa.Numeric(18, 2), nullable=False),
        sa.Column("suggested_quantity", sa.Numeric(20, 8), nullable=False),
        sa.Column("suggested_stop_price", sa.Numeric(20, 8), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"]),
        sa.UniqueConstraint("asset_id", "signal_date", name="uq_signals_asset_date"),
    )

    op.create_table(
        "signal_outcomes",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("signal_id", sa.BigInteger(), nullable=False),
        sa.Column("horizon_days", sa.Integer(), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("price_at_horizon", sa.Numeric(20, 8), nullable=False),
        sa.Column("return_pct", sa.Numeric(10, 4), nullable=False),
        sa.Column("max_gain_pct", sa.Numeric(10, 4), nullable=False),
        sa.Column("max_drawdown_pct", sa.Numeric(10, 4), nullable=False),
        sa.Column("benchmark_return_pct", sa.Numeric(10, 4), nullable=True),
        sa.Column("is_success", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["signal_id"], ["signals.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("signal_id", "horizon_days", name="uq_outcomes_signal_horizon"),
    )

    op.create_table(
        "run_logs",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("run_type", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("assets_scanned", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("signals_created", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "errors",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_table("run_logs")
    op.drop_table("signal_outcomes")
    op.drop_table("signals")
    op.drop_table("rule_weights")
    op.drop_table("price_history")
    op.drop_index("ix_assets_type_active", table_name="assets")
    op.drop_table("assets")
    postgresql.ENUM("stock", "crypto", "commodity", name="asset_type").drop(
        op.get_bind(), checkfirst=True
    )
