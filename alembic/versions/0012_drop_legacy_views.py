"""Eski view artıklarını kaldırır (g2).

Revision ID: 0012_drop_legacy_views
Revises: 0011_stop_alerts
Create Date: 2026-12-23

- v_missed_signals silinir: a2'den (fe74fca, 19.12) beri ne Worker ne Python okuyor.
- v_signal_report'tan eski "unanswered" kolonu çıkar; view kalır (Worker Karne
  total, bought, skipped, pending, expired okur). Postgres CREATE OR REPLACE ile
  view'dan kolon silinemediği için DROP + CREATE.
- CASCADE yok: bu view'lara bağlı nesne varsa migration durur, sessiz silme olmaz.
- signal_outcomes silinmez (arşiv).

downgrade son tanımları kurar: v_missed_signals 0004 (MISSED; sonraki migration'lar
yeniden tanımlamadı), v_signal_report 0009 (REPORT_V2; 0010/0011 dokunmadı).
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012_drop_legacy_views"
down_revision: str | None = "0011_stop_alerts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


REPORT_V3 = """
CREATE VIEW v_signal_report AS
SELECT
    COUNT(*)::integer AS total,
    COUNT(*) FILTER (
        WHERE status IN ('bought', 'bought_different')
    )::integer AS bought,
    COUNT(*) FILTER (WHERE status = 'skipped')::integer AS skipped,
    COUNT(*) FILTER (WHERE status = 'pending')::integer AS pending,
    COUNT(*) FILTER (WHERE status = 'expired')::integer AS expired
FROM signal_decisions
"""

# 0009_measure.REPORT_V2 (unanswered dahil, aynı kolon sırası).
REPORT_V2 = """
CREATE VIEW v_signal_report AS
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

# 0004_portfolio.MISSED, birebir.
MISSED = """
CREATE VIEW v_missed_signals AS
SELECT
    s.id AS signal_id,
    a.symbol,
    a.asset_type::text AS asset_type,
    s.signal_date,
    s.price AS entry_price,
    s.suggested_quantity,
    s.suggested_stop_price,
    last_close.close AS last_close,
    (last_close.close - s.price) * s.suggested_quantity AS missed_pnl,
    CASE
        WHEN s.price > 0 THEN (last_close.close / s.price - 1) * 100
    END AS missed_pnl_pct,
    extremes.min_close,
    extremes.max_close,
    COALESCE(extremes.min_close < s.suggested_stop_price, false) AS hit_stop
FROM signal_decisions d
JOIN signals s ON s.id = d.signal_id
JOIN assets a ON a.id = s.asset_id
LEFT JOIN LATERAL (
    SELECT ph.close
    FROM price_history ph
    WHERE ph.asset_id = s.asset_id
    ORDER BY ph.date DESC
    LIMIT 1
) last_close ON true
LEFT JOIN LATERAL (
    SELECT MIN(ph.close) AS min_close, MAX(ph.close) AS max_close
    FROM price_history ph
    WHERE ph.asset_id = s.asset_id
      AND ph.date > s.signal_date
) extremes ON true
WHERE d.status IN ('skipped', 'expired')
"""


def upgrade() -> None:
    op.execute("DROP VIEW v_missed_signals")
    op.execute("DROP VIEW v_signal_report")
    op.execute(REPORT_V3)


def downgrade() -> None:
    op.execute("DROP VIEW v_signal_report")
    op.execute(REPORT_V2)
    op.execute(MISSED)
