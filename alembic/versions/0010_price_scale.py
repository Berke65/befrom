"""Öneri ölçeği: çapa kapanışları ve uygulanan ölçek çarpanı.

Revision ID: 0010_price_scale
Revises: 0009_measure
Create Date: 2026-12-19

Yalnız ekleme yapar: üç nullable sütun ve v_signal_tracking'in SONUNA üç sütun
(scale_factor, last_raw_close, last_raw_close_date). Mevcut sütunların adı, sırası
ve tipi değişmez; 0009 Worker'ı çalışmaya devam eder. Hesap Python'dadır
(src/evaluation/scale.py); view yalnız okur.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010_price_scale"
down_revision: str | None = "0009_measure"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


TRACKING_V2 = """
CREATE OR REPLACE VIEW v_signal_tracking AS
SELECT
    s.id AS signal_id,
    a.symbol,
    a.asset_type::text AS asset_type,
    s.signal_date,
    s.price AS signal_price,
    s.suggested_quantity,
    s.suggested_stop_price,
    d.status AS decision_status,
    p.id AS position_id,
    p.status AS shadow_status,
    p.entry_date,
    p.entry_price,
    p.exit_date,
    p.exit_price,
    p.exit_reason,
    p.mark_date,
    p.mark_price,
    p.max_high,
    p.min_low,
    p.fee_rate,
    p.net_return_pct,
    p.net_pnl_try,
    p.benchmark_return_pct,
    CASE
        WHEN p.status = 'open' AND p.mark_price > 0
            THEN (p.mark_price - p.stop_price) / p.mark_price * 100
    END AS stop_distance_pct,
    p.closed_notified_at,
    p.scale_factor,
    lr.close AS last_raw_close,
    lr.date AS last_raw_close_date
FROM signals s
JOIN assets a ON a.id = s.asset_id
LEFT JOIN signal_decisions d ON d.signal_id = s.id
LEFT JOIN paper_positions p ON p.book = 'shadow' AND p.signal_id = s.id
LEFT JOIN LATERAL (
    SELECT ph.close, ph.date
    FROM price_history ph
    WHERE ph.asset_id = s.asset_id
    ORDER BY ph.date DESC
    LIMIT 1
) lr ON TRUE
"""

# 0009_measure'daki tanımın birebir kopyası (downgrade için).
TRACKING_V1 = """
CREATE VIEW v_signal_tracking AS
SELECT
    s.id AS signal_id,
    a.symbol,
    a.asset_type::text AS asset_type,
    s.signal_date,
    s.price AS signal_price,
    s.suggested_quantity,
    s.suggested_stop_price,
    d.status AS decision_status,
    p.id AS position_id,
    p.status AS shadow_status,
    p.entry_date,
    p.entry_price,
    p.exit_date,
    p.exit_price,
    p.exit_reason,
    p.mark_date,
    p.mark_price,
    p.max_high,
    p.min_low,
    p.fee_rate,
    p.net_return_pct,
    p.net_pnl_try,
    p.benchmark_return_pct,
    CASE
        WHEN p.status = 'open' AND p.mark_price > 0
            THEN (p.mark_price - p.stop_price) / p.mark_price * 100
    END AS stop_distance_pct,
    p.closed_notified_at
FROM signals s
JOIN assets a ON a.id = s.asset_id
LEFT JOIN signal_decisions d ON d.signal_id = s.id
LEFT JOIN paper_positions p ON p.book = 'shadow' AND p.signal_id = s.id
"""


def upgrade() -> None:
    op.add_column("signals", sa.Column("scale_anchor", postgresql.JSONB(), nullable=True))
    op.add_column(
        "paper_positions", sa.Column("scale_anchor", postgresql.JSONB(), nullable=True)
    )
    op.add_column(
        "paper_positions", sa.Column("scale_factor", sa.Numeric(12, 8), nullable=True)
    )
    op.execute(TRACKING_V2)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS v_signal_tracking")
    op.execute(TRACKING_V1)
    op.drop_column("paper_positions", "scale_factor")
    op.drop_column("paper_positions", "scale_anchor")
    op.drop_column("signals", "scale_anchor")
