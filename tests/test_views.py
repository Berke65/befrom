"""Portföy view'ları gerçek Postgres üzerinde."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from src.data.types import Candle
from src.db.repository import Repository

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="TEST_DATABASE_URL yok",
)


def _url() -> str:
    return os.environ["TEST_DATABASE_URL"]


@pytest.fixture(scope="module")
def engine():
    os.environ["DATABASE_URL"] = _url()
    from alembic import command
    from alembic.config import Config

    target = create_engine(_url())
    command.upgrade(Config("alembic.ini"), "head")
    return target


@pytest.fixture
def db(engine):
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                TRUNCATE TABLE
                    benchmark_rates,
                    settings,
                    paper_snapshots,
                    paper_positions,
                    signal_decisions,
                    transactions,
                    chat_state,
                    processed_updates,
                    signal_outcomes,
                    signals,
                    price_history,
                    data_quality_issues,
                    rule_weights,
                    run_logs,
                    run_slots,
                    assets
                RESTART IDENTITY CASCADE
                """
            )
        )
    return engine


def _asset(conn, symbol: str) -> int:
    return conn.execute(
        text(
            """
            INSERT INTO assets (symbol, name, asset_type, created_at)
            VALUES (:symbol, :symbol, 'stock', now())
            RETURNING id
            """
        ),
        {"symbol": symbol},
    ).scalar_one()


def _tx(conn, asset_id: int, tx_type: str, quantity: str, price: str, when: str, fee: str = "0") -> None:
    conn.execute(
        text(
            """
            INSERT INTO transactions (
                tx_type, asset_id, quantity, price, fee, tx_date, source, created_at
            )
            VALUES (
                :tx_type, :asset_id, :quantity, :price, :fee, DATE '2026-12-01',
                'manual', :created_at
            )
            """
        ),
        {
            "tx_type": tx_type,
            "asset_id": asset_id,
            "quantity": quantity,
            "price": price,
            "fee": fee,
            "created_at": datetime.fromisoformat(when).replace(tzinfo=UTC),
        },
    )


def _close(conn, asset_id: int, close: str) -> None:
    conn.execute(
        text(
            """
            INSERT INTO price_history (asset_id, date, open, high, low, close, volume)
            VALUES (:asset_id, DATE '2026-12-03', :close, :close, :close, :close, 1)
            """
        ),
        {"asset_id": asset_id, "close": close},
    )


def _money(value) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"))


def test_average_cost_restarts_after_the_position_goes_flat(db) -> None:
    with db.begin() as conn:
        asset_id = _asset(conn, "RESET.IS")
        _tx(conn, asset_id, "buy", "100", "10", "2026-12-01T10:00:00")
        _tx(conn, asset_id, "sell", "100", "11", "2026-12-01T11:00:00")
        _tx(conn, asset_id, "buy", "100", "20", "2026-12-01T12:00:00")
        _close(conn, asset_id, "20")
        row = conn.execute(
            text("SELECT quantity, avg_cost FROM v_positions WHERE asset_id = :id"),
            {"id": asset_id},
        ).one()
    assert _money(row.quantity) == Decimal("100.00")
    assert _money(row.avg_cost) == Decimal("20.00")


def test_buy_fee_is_part_of_average_cost(db) -> None:
    with db.begin() as conn:
        asset_id = _asset(conn, "FEE.IS")
        _tx(conn, asset_id, "buy", "100", "10", "2026-12-01T10:00:00", fee="100")
        _close(conn, asset_id, "11")
        avg = conn.execute(
            text("SELECT avg_cost FROM v_positions WHERE asset_id = :id"),
            {"id": asset_id},
        ).scalar_one()
    assert _money(avg) == Decimal("11.00")


def test_partial_sale_does_not_change_average_cost(db) -> None:
    with db.begin() as conn:
        asset_id = _asset(conn, "PART.IS")
        _tx(conn, asset_id, "buy", "100", "10", "2026-12-01T10:00:00")
        _tx(conn, asset_id, "sell", "40", "16", "2026-12-01T11:00:00")
        _close(conn, asset_id, "10")
        position = conn.execute(
            text("SELECT quantity, avg_cost FROM v_positions WHERE asset_id = :id"),
            {"id": asset_id},
        ).one()
        realized = conn.execute(
            text("SELECT realized_pnl FROM v_realized_pnl WHERE asset_id = :id"),
            {"id": asset_id},
        ).scalar_one()
    assert _money(position.quantity) == Decimal("60.00")
    assert _money(position.avg_cost) == Decimal("10.00")
    assert _money(realized) == Decimal("240.00")


def test_oversell_never_leaves_a_negative_quantity(db) -> None:
    with db.begin() as conn:
        asset_id = _asset(conn, "OVER.IS")
        conn.execute(
            text(
                """
                INSERT INTO transactions (
                    tx_type, quantity, price, fee, tx_date, source, created_at
                )
                VALUES ('deposit', 5000, 1, 0, DATE '2026-12-01', 'manual', :created_at)
                """
            ),
            {"created_at": datetime(2026, 12, 1, 9, tzinfo=UTC)},
        )
        _tx(conn, asset_id, "buy", "100", "10", "2026-12-01T10:00:00")
        _tx(conn, asset_id, "sell", "150", "12", "2026-12-01T11:00:00")
        negative = conn.execute(
            text("SELECT COUNT(*) FROM v_positions WHERE quantity < 0")
        ).scalar_one()
        held = conn.execute(
            text("SELECT COUNT(*) FROM v_positions WHERE asset_id = :id"),
            {"id": asset_id},
        ).scalar_one()
        realized = conn.execute(
            text("SELECT quantity, realized_pnl FROM v_realized_pnl WHERE asset_id = :id"),
            {"id": asset_id},
        ).one()
        cash = conn.execute(text("SELECT cash FROM v_cash")).scalar_one()
        flagged = conn.execute(
            text(
                """
                SELECT COUNT(*)
                FROM v_trade_ledger
                WHERE tx_type = 'sell' AND sold_qty < quantity
                """
            )
        ).scalar_one()
    assert negative == 0
    assert held == 0
    assert _money(realized.quantity) == Decimal("100.00")
    assert _money(realized.realized_pnl) == Decimal("200.00")
    assert _money(cash) == Decimal("5200.00")
    assert flagged == 1


def test_cancelled_buy_is_left_out(db) -> None:
    with db.begin() as conn:
        asset_id = _asset(conn, "CANCEL.IS")
        _tx(conn, asset_id, "buy", "100", "10", "2026-12-01T10:00:00")
        conn.execute(
            text(
                """
                INSERT INTO transactions (
                    tx_type, asset_id, quantity, price, fee, tx_date, source,
                    created_at, is_cancelled
                )
                VALUES (
                    'buy', :asset_id, 100, 99, 0, DATE '2026-12-01', 'manual',
                    :created_at, true
                )
                """
            ),
            {
                "asset_id": asset_id,
                "created_at": datetime(2026, 12, 1, 12, tzinfo=UTC),
            },
        )
        _close(conn, asset_id, "10")
        avg = conn.execute(
            text("SELECT avg_cost, quantity FROM v_positions WHERE asset_id = :id"),
            {"id": asset_id},
        ).one()
    assert _money(avg.quantity) == Decimal("100.00")
    assert _money(avg.avg_cost) == Decimal("10.00")


def test_cash_stays_undefined_without_a_deposit_or_withdrawal(db) -> None:
    with db.begin() as conn:
        asset_id = _asset(conn, "CASH.IS")
        _tx(conn, asset_id, "buy", "1", "10", "2026-12-01T10:00:00")
        rows = conn.execute(text("SELECT cash FROM v_cash")).all()
    assert rows == []


def test_missed_signal_uses_the_move_since_the_signal(db) -> None:
    with db.begin() as conn:
        asset_id = _asset(conn, "MISS.IS")
        signal_id = conn.execute(
            text(
                """
                INSERT INTO signals (
                    asset_id, signal_date, price, total_score, triggered_rules,
                    indicators_snapshot, suggested_amount_try, suggested_quantity,
                    suggested_stop_price, created_at
                )
                VALUES (
                    :asset_id, DATE '2026-12-01', 40, 6, '[]'::jsonb, '{}'::jsonb,
                    1000, 25, 36, now()
                )
                RETURNING id
                """
            ),
            {"asset_id": asset_id},
        ).scalar_one()
        conn.execute(
            text(
                """
                INSERT INTO signal_decisions (signal_id, status)
                VALUES (:signal_id, 'skipped')
                """
            ),
            {"signal_id": signal_id},
        )
        conn.execute(
            text(
                """
                INSERT INTO price_history (asset_id, date, open, high, low, close, volume)
                VALUES
                    (:asset_id, DATE '2026-12-01', 40, 40, 40, 40, 1),
                    (:asset_id, DATE '2026-12-02', 30, 30, 30, 30, 1),
                    (:asset_id, DATE '2026-12-03', 50, 50, 50, 50, 1)
                """
            ),
            {"asset_id": asset_id},
        )
        row = conn.execute(
            text(
                """
                SELECT missed_pnl, missed_pnl_pct, hit_stop, min_close, max_close
                FROM v_missed_signals
                WHERE signal_id = :id
                """
            ),
            {"id": signal_id},
        ).one()
    assert _money(row.missed_pnl) == Decimal("250.00")
    assert _money(row.missed_pnl_pct) == Decimal("25.00")
    assert row.hit_stop is True
    assert _money(row.min_close) == Decimal("30.00")
    assert _money(row.max_close) == Decimal("50.00")


def test_repository_refuses_an_oversell(db) -> None:
    from sqlalchemy.orm import Session
    from src.db.repository import Repository
    from src.portfolio.guards import Oversell

    with Session(db) as session:
        asset_id = session.execute(
            text(
                """
                INSERT INTO assets (symbol, name, asset_type, created_at)
                VALUES ('GUARD.IS', 'Koruma', 'stock', now())
                RETURNING id
                """
            )
        ).scalar_one()
        session.execute(
            text(
                """
                INSERT INTO transactions (
                    tx_type, asset_id, quantity, price, fee, tx_date, source
                )
                VALUES ('buy', :asset_id, 10, 5, 0, DATE '2026-12-01', 'manual')
                """
            ),
            {"asset_id": asset_id},
        )
        session.flush()
        with pytest.raises(Oversell, match="Eldeki miktardan fazla satılamaz"):
            Repository(session).record_sell(
                asset_id=asset_id,
                quantity=Decimal("11"),
                price=Decimal("6"),
                tx_date=date(2026, 12, 1),
                source="manual",
            )
        session.rollback()


def test_late_decision_updates_missed_list_and_report(db) -> None:
    with db.begin() as conn:
        bought_asset = _asset(conn, "LATE.IS")
        skipped_asset = _asset(conn, "STAY.IS")
        open_asset = _asset(conn, "OPEN.IS")
        bought_id = _signal(conn, bought_asset)
        skipped_id = _signal(conn, skipped_asset)
        open_id = _signal(conn, open_asset)
        conn.execute(
            text(
                """
                INSERT INTO signal_decisions (signal_id, status, decided_at)
                VALUES
                    (:bought_id, 'expired', now()),
                    (:skipped_id, 'expired', now()),
                    (:open_id, 'expired', now())
                """
            ),
            {"bought_id": bought_id, "skipped_id": skipped_id, "open_id": open_id},
        )
        conn.execute(
            text("UPDATE signal_decisions SET status = 'bought' WHERE signal_id = :id"),
            {"id": bought_id},
        )
        conn.execute(
            text("UPDATE signal_decisions SET status = 'skipped' WHERE signal_id = :id"),
            {"id": skipped_id},
        )
        missed = {
            row.signal_id
            for row in conn.execute(text("SELECT signal_id FROM v_missed_signals")).all()
        }
        report = conn.execute(
            text("SELECT total, bought, skipped, unanswered FROM v_signal_report")
        ).one()
    assert missed == {skipped_id, open_id}
    assert report.total == 3
    assert report.bought == 1
    assert report.skipped == 1
    assert report.unanswered == 1


def test_a_finished_slot_is_not_taken_again(db) -> None:
    from src.db.repository import Repository
    from src.db.session import get_session_factory

    session = get_session_factory()()
    repo = Repository(session)
    slot = "crypto 2026-12-05 21:00"
    assert repo.claim_slot(slot) is True
    repo.set_slot_status(slot, "done")
    session.commit()
    assert repo.claim_slot(slot) is False
    repo.set_slot_status(slot, "waiting")
    session.commit()
    assert repo.claim_slot(slot) is True
    session.close()


def test_first_seen_price_is_kept_when_the_candle_is_updated(db) -> None:
    with db.begin() as conn:
        asset_id = _asset(conn, "FSEN.IS")
    day = date(2026, 12, 7)
    session = Session(db)
    repo = Repository(session)
    repo.upsert_prices(
        asset_id,
        [
            Candle(
                date=day,
                open=Decimal("10"),
                high=Decimal("12"),
                low=Decimal("9"),
                close=Decimal("11"),
                volume=Decimal("100"),
            )
        ],
    )
    session.commit()
    repo.upsert_prices(
        asset_id,
        [
            Candle(
                date=day,
                open=Decimal("10"),
                high=Decimal("15"),
                low=Decimal("8"),
                close=Decimal("14"),
                volume=Decimal("250"),
            )
        ],
    )
    session.commit()
    row = session.execute(
        text(
            """
            SELECT first_seen_close, first_seen_volume, close
            FROM price_history
            WHERE asset_id = :asset_id
            """
        ),
        {"asset_id": asset_id},
    ).one()
    session.close()
    assert Decimal(row.first_seen_close) == Decimal("11")
    assert Decimal(row.first_seen_volume) == Decimal("100")
    assert Decimal(row.close) == Decimal("14")


def _signal(conn, asset_id: int) -> int:
    return conn.execute(
        text(
            """
            INSERT INTO signals (
                asset_id, signal_date, price, total_score, triggered_rules,
                indicators_snapshot, suggested_amount_try, suggested_quantity,
                suggested_stop_price, created_at
            )
            VALUES (
                :asset_id, DATE '2026-12-01', 40, 6, '[]'::jsonb, '{}'::jsonb,
                1000, 25, 36, now()
            )
            RETURNING id
            """
        ),
        {"asset_id": asset_id},
    ).scalar_one()
