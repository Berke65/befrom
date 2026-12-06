"""Planlanan tarama slotu. Aynı slot ikinci kez mesaj göndermesin.

Revision ID: 0006_slots
Revises: 0005_report
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_slots"
down_revision: str | None = "0005_report"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "run_slots",
        sa.Column("slot_key", sa.Text(), primary_key=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "status IN ('dispatched', 'running', 'waiting', 'done', 'failed')",
            name="ck_run_slots_status",
        ),
    )


def downgrade() -> None:
    op.drop_table("run_slots")
