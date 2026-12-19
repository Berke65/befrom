"""Tek ölçüm tanımı: signal_results, gölge mark alanları, takip view'ı.

Revision ID: 0009_measure
Revises: 0008_benchmarks
Create Date: 2026-12-19

Yalnız ekleme yapar. signal_outcomes (eski tanım) arşiv olarak kalır.
v_signal_report ve v_positions'a sütunlar SONA eklenir; mevcut sütunların adı,
sırası ve tipi değişmez, eski Worker sorguları çalışmaya devam eder.
Hesap Python'dadır (src/evaluation/measure.py); view'lar yalnız okur.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009_measure"
down_revision: str | None = "0008_benchmarks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


TRACKING = """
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

REPORT_V2 = """
CREATE OR REPLACE VIEW v_signal_report AS
SELECT
    COUNT(*)::integer AS total,
    COUNT(*) FILTER (
        WHERE status IN ('bought', 'bought_different')
    )::integer AS bought,
    COUNT(*) FILTER (WHERE status = 'skipped')::integer AS skipped,
    COUNT(*) FILTER (
        WHERE status IN ('pending', 'expired')
    )::integer AS unanswered,
    COUNT(*) FILTER (WHERE status = 'pending')::integer AS pending,
    COUNT(*) FILTER (WHERE status = 'expired')::integer AS expired
FROM signal_decisions
"""

REPORT_V1 = """
CREATE VIEW v_signal_report AS
SELECT
    COUNT(*)::integer AS total,
    COUNT(*) FILTER (
        WHERE status IN ('bought', 'bought_different')
    )::integer AS bought,
    COUNT(*) FILTER (WHERE status = 'skipped')::integer AS skipped,
    COUNT(*) FILTER (
        WHERE status IN ('pending', 'expired')
    )::integer AS unanswered
FROM signal_decisions
"""

_POSITIONS_BODY = """
WITH latest AS (
    SELECT DISTINCT ON (asset_id)
        asset_id,
        qty_after,
        cost_after
    FROM v_trade_ledger
    ORDER BY asset_id, rn DESC
),
open_pos AS (
    SELECT
        asset_id,
        qty_after AS quantity,
        cost_after / qty_after AS avg_cost
    FROM latest
    WHERE qty_after > 0
),
last_close AS (
    SELECT DISTINCT ON (asset_id)
        asset_id,
        close,
        date
    FROM price_history
    ORDER BY asset_id, date DESC
),
valued AS (
    SELECT
        p.asset_id,
        a.symbol,
        a.asset_type::text AS asset_type,
        p.quantity,
        p.avg_cost,
        c.close AS last_close,
        c.date AS last_close_date,
        p.quantity * c.close AS market_value,
        (c.close - p.avg_cost) * p.quantity AS unrealized_pnl,
        CASE
            WHEN p.avg_cost > 0 THEN (c.close / p.avg_cost - 1) * 100
        END AS unrealized_pnl_pct
    FROM open_pos p
    JOIN assets a ON a.id = p.asset_id
    LEFT JOIN last_close c ON c.asset_id = p.asset_id
)
SELECT
    v.asset_id,
    v.symbol,
    v.asset_type,
    v.quantity,
    v.avg_cost,
    v.last_close,
    v.market_value,
    v.unrealized_pnl,
    v.unrealized_pnl_pct,
    CASE
        WHEN COALESCE(SUM(v.market_value) OVER (), 0)
            + COALESCE((SELECT cash FROM v_cash), 0) = 0 THEN NULL
        ELSE v.market_value / (
            COALESCE(SUM(v.market_value) OVER (), 0)
            + COALESCE((SELECT cash FROM v_cash), 0)
        ) * 100
    END AS portfolio_pct{extra}
FROM valued v
"""

POSITIONS_V2 = "CREATE OR REPLACE VIEW v_positions AS" + _POSITIONS_BODY.format(
    extra=",\n    v.last_close_date"
)
POSITIONS_V1 = "CREATE VIEW v_positions AS" + _POSITIONS_BODY.format(extra="")

_PAPER_COLUMNS = (
    ("mark_date", sa.Date()),
    ("mark_price", sa.Numeric(20, 8)),
    ("max_high", sa.Numeric(20, 8)),
    ("min_low", sa.Numeric(20, 8)),
    ("fee_rate", sa.Numeric(8, 6)),
    ("net_return_pct", sa.Numeric(10, 4)),
    ("net_pnl_try", sa.Numeric(18, 2)),
    ("benchmark_return_pct", sa.Numeric(10, 4)),
    ("calc_version", sa.Integer()),
    ("closed_notified_at", sa.DateTime(timezone=True)),
)


def upgrade() -> None:
    op.create_table(
        "signal_results",
        sa.Column(
            "signal_id",
            sa.BigInteger(),
            sa.ForeignKey("signals.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("horizon_days", sa.Integer(), primary_key=True),
        sa.Column("is_final", sa.Boolean(), nullable=False),
        sa.Column("entry_date", sa.Date(), nullable=False),
        sa.Column("entry_price", sa.Numeric(20, 8), nullable=False),
        sa.Column("exit_date", sa.Date(), nullable=False),
        sa.Column("exit_price", sa.Numeric(20, 8), nullable=False),
        sa.Column("exit_reason", sa.String(16), nullable=False),
        sa.Column("gross_return_pct", sa.Numeric(10, 4), nullable=False),
        sa.Column("net_return_pct", sa.Numeric(10, 4), nullable=False),
        sa.Column("net_pnl_try", sa.Numeric(18, 2), nullable=False),
        sa.Column("max_gain_pct", sa.Numeric(10, 4), nullable=False),
        sa.Column("max_drawdown_pct", sa.Numeric(10, 4), nullable=False),
        sa.Column("benchmark_return_pct", sa.Numeric(10, 4), nullable=True),
        sa.Column("deposit_return_pct", sa.Numeric(10, 4), nullable=True),
        sa.Column("is_success", sa.Boolean(), nullable=False),
        sa.Column("fee_rate", sa.Numeric(8, 6), nullable=False),
        sa.Column("calc_version", sa.Integer(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "exit_reason IN ('horizon', 'stop', 'gap')",
            name="ck_signal_results_exit_reason",
        ),
    )
    op.create_index(
        "ix_signal_results_final",
        "signal_results",
        ["signal_id"],
        unique=True,
        postgresql_where=sa.text("is_final"),
    )
    for name, column_type in _PAPER_COLUMNS:
        op.add_column("paper_positions", sa.Column(name, column_type, nullable=True))
    op.add_column("run_logs", sa.Column("notes", postgresql.JSONB(), nullable=True))
    op.execute(TRACKING)
    op.execute(REPORT_V2)
    op.execute(POSITIONS_V2)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS v_positions")
    op.execute(POSITIONS_V1)
    op.execute("DROP VIEW IF EXISTS v_signal_report")
    op.execute(REPORT_V1)
    op.execute("DROP VIEW IF EXISTS v_signal_tracking")
    op.drop_column("run_logs", "notes")
    for name, _column_type in reversed(_PAPER_COLUMNS):
        op.drop_column("paper_positions", name)
    op.drop_index("ix_signal_results_final", table_name="signal_results")
    op.drop_table("signal_results")
