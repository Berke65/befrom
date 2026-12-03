"""Portföy tabloları ve hesap view'ları.

Revision ID: 0004_portfolio
Revises: 0003_source
Create Date: 2026-12-04

Ortalama maliyet, pozisyon sıfıra indikten sonraki alışlardan kurulur.
Alış komisyonu maliyete girer. Satış eldeki miktarı aşarsa fazlası yok sayılır.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_portfolio"
down_revision: Union[str, None] = "0003_source"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


LEDGER = """
CREATE VIEW v_trade_ledger AS
WITH RECURSIVE ordered AS (
    SELECT
        t.id,
        t.asset_id,
        t.tx_type,
        t.quantity::numeric AS quantity,
        COALESCE(t.price, 0)::numeric AS price,
        COALESCE(t.fee, 0)::numeric AS fee,
        t.tx_date,
        t.created_at,
        ROW_NUMBER() OVER (
            PARTITION BY t.asset_id
            ORDER BY t.tx_date, t.created_at, t.id
        ) AS rn
    FROM transactions t
    WHERE t.is_cancelled = false
      AND t.asset_id IS NOT NULL
      AND t.tx_type IN ('buy', 'sell')
),
walk AS (
    SELECT
        o.id,
        o.asset_id,
        o.tx_type,
        o.quantity,
        o.price,
        o.fee,
        o.tx_date,
        o.created_at,
        o.rn,
        CASE WHEN o.tx_type = 'buy' THEN o.quantity ELSE 0::numeric END AS qty_after,
        CASE
            WHEN o.tx_type = 'buy' THEN o.quantity * o.price + o.fee
            ELSE 0::numeric
        END AS cost_after,
        0::numeric AS sold_qty,
        0::numeric AS avg_cost
    FROM ordered o
    WHERE o.rn = 1
    UNION ALL
    SELECT
        o.id,
        o.asset_id,
        o.tx_type,
        o.quantity,
        o.price,
        o.fee,
        o.tx_date,
        o.created_at,
        o.rn,
        CASE
            WHEN o.tx_type = 'buy' THEN w.qty_after + o.quantity
            ELSE w.qty_after - LEAST(o.quantity, w.qty_after)
        END AS qty_after,
        CASE
            WHEN o.tx_type = 'buy' THEN w.cost_after + o.quantity * o.price + o.fee
            WHEN w.qty_after <= LEAST(o.quantity, w.qty_after) THEN 0::numeric
            ELSE w.cost_after - (
                w.cost_after / w.qty_after
            ) * LEAST(o.quantity, w.qty_after)
        END AS cost_after,
        CASE
            WHEN o.tx_type = 'sell' THEN LEAST(o.quantity, w.qty_after)
            ELSE 0::numeric
        END AS sold_qty,
        CASE
            WHEN o.tx_type = 'sell' AND w.qty_after > 0 THEN w.cost_after / w.qty_after
            ELSE 0::numeric
        END AS avg_cost
    FROM ordered o
    JOIN walk w ON w.asset_id = o.asset_id AND o.rn = w.rn + 1
)
SELECT
    id,
    asset_id,
    tx_type,
    quantity,
    price,
    fee,
    tx_date,
    created_at,
    rn,
    qty_after,
    cost_after,
    sold_qty,
    avg_cost
FROM walk
"""

CASH = """
CREATE VIEW v_cash AS
SELECT (
    COALESCE((
        SELECT SUM(quantity * COALESCE(price, 1))
        FROM transactions
        WHERE is_cancelled = false AND tx_type = 'deposit'
    ), 0)
    - COALESCE((
        SELECT SUM(quantity * COALESCE(price, 1))
        FROM transactions
        WHERE is_cancelled = false AND tx_type = 'withdraw'
    ), 0)
    - COALESCE((
        SELECT SUM(quantity * COALESCE(price, 0) + COALESCE(fee, 0))
        FROM transactions
        WHERE is_cancelled = false AND tx_type = 'buy'
    ), 0)
    + COALESCE((
        SELECT SUM(
            sold_qty * price
            - CASE
                WHEN quantity > 0 THEN fee * sold_qty / quantity
                ELSE 0
            END
        )
        FROM v_trade_ledger
        WHERE tx_type = 'sell' AND sold_qty > 0
    ), 0)
) AS cash
WHERE EXISTS (
    SELECT 1
    FROM transactions
    WHERE is_cancelled = false
      AND tx_type IN ('deposit', 'withdraw')
)
"""

REALIZED = """
CREATE VIEW v_realized_pnl AS
SELECT
    l.id AS transaction_id,
    l.asset_id,
    a.symbol,
    l.tx_date,
    l.sold_qty AS quantity,
    l.price,
    l.avg_cost,
    (l.price - l.avg_cost) * l.sold_qty
        - CASE
            WHEN l.quantity > 0 THEN l.fee * l.sold_qty / l.quantity
            ELSE 0
        END AS realized_pnl
FROM v_trade_ledger l
JOIN assets a ON a.id = l.asset_id
WHERE l.tx_type = 'sell' AND l.sold_qty > 0
"""

POSITIONS = """
CREATE VIEW v_positions AS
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
        close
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
    END AS portfolio_pct
FROM valued v
"""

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
    op.create_table(
        "transactions",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("tx_type", sa.String(length=16), nullable=False),
        sa.Column("asset_id", sa.BigInteger(), nullable=True),
        sa.Column("quantity", sa.Numeric(20, 8), nullable=False),
        sa.Column("price", sa.Numeric(20, 8), nullable=True),
        sa.Column("fee", sa.Numeric(18, 2), nullable=False, server_default=sa.text("0")),
        sa.Column("tx_date", sa.Date(), nullable=False),
        sa.Column("signal_id", sa.BigInteger(), nullable=True),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("is_cancelled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.CheckConstraint(
            "tx_type IN ('buy', 'sell', 'deposit', 'withdraw')",
            name="ck_transactions_tx_type",
        ),
        sa.CheckConstraint("source IN ('button', 'manual')", name="ck_transactions_source"),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"]),
        sa.ForeignKeyConstraint(["signal_id"], ["signals.id"]),
    )
    op.create_index(
        "ix_transactions_asset_date",
        "transactions",
        ["asset_id", "tx_date", "created_at"],
    )

    op.create_table(
        "signal_decisions",
        sa.Column("signal_id", sa.BigInteger(), primary_key=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("quantity", sa.Numeric(20, 8), nullable=True),
        sa.Column("price", sa.Numeric(20, 8), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reminder_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("telegram_message_id", sa.BigInteger(), nullable=True),
        sa.Column("transaction_id", sa.BigInteger(), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'bought', 'bought_different', 'skipped', 'expired')",
            name="ck_signal_decisions_status",
        ),
        sa.ForeignKeyConstraint(["signal_id"], ["signals.id"]),
        sa.ForeignKeyConstraint(["transaction_id"], ["transactions.id"]),
    )

    op.create_table(
        "chat_state",
        sa.Column("chat_id", sa.BigInteger(), primary_key=True),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "processed_updates",
        sa.Column("update_id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "processed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    op.execute(LEDGER)
    op.execute(CASH)
    op.execute(REALIZED)
    op.execute(POSITIONS)
    op.execute(MISSED)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS v_missed_signals")
    op.execute("DROP VIEW IF EXISTS v_positions")
    op.execute("DROP VIEW IF EXISTS v_realized_pnl")
    op.execute("DROP VIEW IF EXISTS v_cash")
    op.execute("DROP VIEW IF EXISTS v_trade_ledger")
    op.drop_table("processed_updates")
    op.drop_table("chat_state")
    op.drop_table("signal_decisions")
    op.drop_index("ix_transactions_asset_date", table_name="transactions")
    op.drop_table("transactions")
