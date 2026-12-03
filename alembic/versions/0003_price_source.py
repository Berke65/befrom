"""Mumun hangi kaynaktan geldiği.

Revision ID: 0003_source
Revises: 0002_quality
Create Date: 2026-12-03
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_source"
down_revision: Union[str, None] = "0002_quality"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("price_history", sa.Column("source", sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column("price_history", "source")
