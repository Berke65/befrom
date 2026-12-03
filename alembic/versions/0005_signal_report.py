"""Karne sayıları: geç karar güncel durumu kullanır.

Revision ID: 0005_report
Revises: 0004_portfolio
Create Date: 2026-12-04
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005_report"
down_revision: str | None = "0004_portfolio"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


REPORT = """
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


def upgrade() -> None:
    op.execute(REPORT)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS v_signal_report")
