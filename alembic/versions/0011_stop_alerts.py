"""Gerçek pozisyon stop uyarıları.

Revision ID: 0011_stop_alerts
Revises: 0010_price_scale
Create Date: 2026-12-21

Yalnız ekleme yapar: yeni stop_alerts tablosu. Mevcut tablo ve view'lara
dokunmaz; 0010 Worker'ı geçiş anında "güncelleniyor" der (revizyon koruması),
Python işleri kod head'i ile DB uyuşana kadar atlar (schema_guard).

kind='stop': gönderilmiş uyarı. Aynı varlık için günde (alert_date) ve aynı
mum (candle_date) için en fazla bir satır. kind='no_stop': elle alınan,
sinyale bağlı olmayan pozisyon için dönem başına bir kez "stop yok" notu.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_stop_alerts"
down_revision: str | None = "0010_price_scale"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "stop_alerts",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("asset_id", sa.BigInteger(), sa.ForeignKey("assets.id"), nullable=False),
        sa.Column("episode_tx_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("signal_id", sa.BigInteger(), sa.ForeignKey("signals.id"), nullable=True),
        sa.Column("alert_date", sa.Date(), nullable=False),
        sa.Column("candle_date", sa.Date(), nullable=True),
        sa.Column("stop_price", sa.Numeric(20, 8), nullable=True),
        sa.Column("suggested_stop", sa.Numeric(20, 8), nullable=True),
        sa.Column("scale_factor", sa.Numeric(12, 8), nullable=True),
        sa.Column("low", sa.Numeric(20, 8), nullable=True),
        sa.Column("open", sa.Numeric(20, 8), nullable=True),
        sa.Column("quantity", sa.Numeric(20, 8), nullable=True),
        sa.Column("snoozed_on", sa.Date(), nullable=True),
        sa.Column("snoozed_update_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("kind IN ('stop', 'no_stop')", name="ck_stop_alerts_kind"),
        sa.CheckConstraint(
            "kind <> 'stop' OR (candle_date IS NOT NULL AND low IS NOT NULL AND stop_price IS NOT NULL)",
            name="ck_stop_alerts_stop_fields",
        ),
    )
    op.create_index(
        "ux_stop_alerts_day",
        "stop_alerts",
        ["asset_id", "alert_date"],
        unique=True,
        postgresql_where=sa.text("kind = 'stop'"),
    )
    op.create_index(
        "ux_stop_alerts_candle",
        "stop_alerts",
        ["asset_id", "candle_date"],
        unique=True,
        postgresql_where=sa.text("kind = 'stop'"),
    )
    op.create_index(
        "ux_stop_alerts_no_stop",
        "stop_alerts",
        ["asset_id", "episode_tx_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'no_stop'"),
    )
    op.create_index("ix_stop_alerts_episode", "stop_alerts", ["asset_id", "episode_tx_id", "id"])


def downgrade() -> None:
    op.drop_index("ix_stop_alerts_episode", table_name="stop_alerts")
    op.drop_index("ux_stop_alerts_no_stop", table_name="stop_alerts")
    op.drop_index("ux_stop_alerts_candle", table_name="stop_alerts")
    op.drop_index("ux_stop_alerts_day", table_name="stop_alerts")
    op.drop_table("stop_alerts")
