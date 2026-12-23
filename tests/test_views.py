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
                    stop_alerts,
                    signal_results,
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


def test_late_decision_updates_the_report(db) -> None:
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
        report = conn.execute(
            text("SELECT total, bought, skipped, pending, expired FROM v_signal_report")
        ).one()
    assert report.total == 3
    assert report.bought == 1
    assert report.skipped == 1
    assert (report.pending, report.expired) == (0, 1)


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


# --- 0009_measure: tek ölçüm tanımı -------------------------------------------------


def _bars(start: date, rows: list[tuple[str, str, str, str]]) -> list[Candle]:
    from datetime import timedelta

    return [
        Candle(
            date=start + timedelta(days=offset),
            open=Decimal(o),
            high=Decimal(h),
            low=Decimal(lo),
            close=Decimal(c),
            volume=Decimal("1"),
        )
        for offset, (o, h, lo, c) in enumerate(rows)
    ]


def test_measure_migration_downgrades_and_upgrades_cleanly(db) -> None:
    from alembic import command
    from alembic.config import Config

    config = Config("alembic.ini")
    command.downgrade(config, "0008_benchmarks")
    try:
        with db.connect() as conn:
            assert conn.execute(text("SELECT to_regclass('signal_results')")).scalar() is None
            assert conn.execute(text("SELECT to_regclass('v_signal_tracking')")).scalar() is None
            report_cols = conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'v_signal_report' ORDER BY ordinal_position"
                )
            ).scalars().all()
            assert report_cols == ["total", "bought", "skipped", "unanswered"]
    finally:
        command.upgrade(config, "head")
    with db.connect() as conn:
        report_cols = conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'v_signal_report' ORDER BY ordinal_position"
            )
        ).scalars().all()
        position_cols = conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'v_positions' ORDER BY ordinal_position"
            )
        ).scalars().all()
    assert report_cols == ["total", "bought", "skipped", "pending", "expired"]
    assert position_cols[:10] == [
        "asset_id",
        "symbol",
        "asset_type",
        "quantity",
        "avg_cost",
        "last_close",
        "market_value",
        "unrealized_pnl",
        "unrealized_pnl_pct",
        "portfolio_pct",
    ]
    assert position_cols[10:] == ["last_close_date"]


def test_report_splits_expired_from_pending(db) -> None:
    with db.begin() as conn:
        ids = [_signal(conn, _asset(conn, f"R{index}.IS")) for index in range(4)]
        for signal_id, status in zip(ids, ["pending", "expired", "skipped", "bought"], strict=True):
            conn.execute(
                text("INSERT INTO signal_decisions (signal_id, status) VALUES (:id, :status)"),
                {"id": signal_id, "status": status},
            )
        report = conn.execute(text("SELECT * FROM v_signal_report")).one()
    assert (report.total, report.bought, report.skipped) == (4, 1, 1)
    assert not hasattr(report, "unanswered")
    assert report.pending == 1
    assert report.expired == 1


def test_positions_show_the_date_of_the_last_close(db) -> None:
    with db.begin() as conn:
        asset_id = _asset(conn, "DATE.IS")
        _tx(conn, asset_id, "buy", "10", "40", "2026-12-01T10:00:00")
        _close(conn, asset_id, "44")
        row = conn.execute(
            text("SELECT last_close, last_close_date FROM v_positions WHERE asset_id = :id"),
            {"id": asset_id},
        ).one()
    assert Decimal(row.last_close) == Decimal("44")
    assert row.last_close_date == date(2026, 12, 3)


def test_results_and_tracking_view_on_postgres(db) -> None:
    from src.config import MEASURE_VERSION
    from src.evaluation.measure import measure_horizon
    from src.portfolio.shadow import sync_shadow

    with db.begin() as conn:
        asset_id = _asset(conn, "ALARK.IS")
        bench_id = _asset(conn, "XU100.IS")
    signal_day = date(2026, 12, 3)
    candles = _bars(
        signal_day,
        [
            ("103.00", "104.00", "102.50", "103.80"),
            ("103.40", "104.00", "103.00", "103.50"),
            ("103.50", "104.20", "103.10", "103.90"),
            ("96.00", "96.00", "94.00", "94.50"),
        ],
    )
    session = Session(db)
    repo = Repository(session)
    repo.upsert_prices(asset_id, candles)
    repo.upsert_prices(bench_id, _bars(signal_day, [("1000", "1000", "1000", "1000")] * 4))
    signal_id = repo.create_signal(
        asset_id=asset_id,
        signal_date=signal_day,
        price=Decimal("103.80"),
        total_score=Decimal("6"),
        triggered_rules=[],
        indicators_snapshot={},
        suggested_amount_try=Decimal("1038"),
        suggested_quantity=Decimal("10"),
        suggested_stop_price=Decimal("95"),
    )
    repo.open_pending_decision(signal_id)
    repo.expire_decision(signal_id)
    sync_shadow(repo, date(2026, 12, 6))
    for horizon in (5, 10, 20):
        result = measure_horizon(
            asset_type="stock",
            signal_date=signal_day,
            stop=Decimal("95"),
            quantity=Decimal("10"),
            candles=candles,
            horizon=horizon,
            benchmark=repo.get_prices(bench_id),
            fee=Decimal("0.002"),
            rates=[(date(2026, 11, 27), Decimal("40"))],
            withholding=Decimal("0.175"),
        )
        repo.save_result(signal_id, result, datetime(2026, 12, 6, tzinfo=UTC))
    session.commit()
    again = measure_horizon(
        asset_type="stock",
        signal_date=signal_day,
        stop=Decimal("95"),
        quantity=Decimal("10"),
        candles=candles,
        horizon=20,
        benchmark=[],
        fee=Decimal("0.003"),
        rates=[],
        withholding=Decimal("0.175"),
    )
    repo.save_result(signal_id, again, datetime(2026, 12, 7, tzinfo=UTC))
    session.commit()
    stored = repo.list_results()
    rows = session.execute(
        text(
            """
            SELECT horizon_days, is_final, exit_reason, exit_price, deposit_return_pct,
                   benchmark_return_pct, entry_date, exit_date, net_return_pct
            FROM signal_results ORDER BY horizon_days
            """
        )
    ).all()
    tracking = session.execute(
        text("SELECT * FROM v_signal_tracking WHERE signal_id = :id"), {"id": signal_id}
    ).one()
    session.close()
    assert [row.horizon_days for row in rows] == [5, 10, 20]
    assert [row.is_final for row in rows] == [False, False, True]
    assert {row.exit_reason for row in rows} == {"stop"}
    assert {Decimal(row.exit_price) for row in rows} == {Decimal("95")}
    assert rows[0].deposit_return_pct is not None
    # g3 dönem kuralı: yeniden yazımda giriş ve çıkış tarihi aynı, yeni mevduat NULL
    # (oran yok) → eski değer korunur; net/komisyon/kıyas yeni ölçümle ezilir.
    # Çıkış tarihi değişince NULL olması:
    # test_save_result_keeps_deposit_only_for_the_same_period_and_fill_touches_only_null.
    assert (rows[2].entry_date, rows[2].exit_date) == (date(2026, 12, 4), date(2026, 12, 6))
    assert (again.entry_date, again.exit_date) == (rows[2].entry_date, rows[2].exit_date)
    assert again.deposit_return_pct is None
    assert rows[2].deposit_return_pct == Decimal("0.1564")
    assert rows[2].net_return_pct == Decimal("-8.6734")
    assert rows[2].benchmark_return_pct is None
    assert (stored[(signal_id, 20)].fee_rate, stored[(signal_id, 20)].calc_version) == (
        Decimal("0.003000"),
        MEASURE_VERSION,
    )
    assert stored[(signal_id, 20)].is_final is True
    assert stored[(signal_id, 5)].fee_rate == Decimal("0.002000")
    assert tracking.decision_status == "expired"
    assert tracking.shadow_status == "closed"
    assert tracking.exit_reason == "stop"
    assert Decimal(tracking.entry_price) == Decimal("103.40")
    assert Decimal(tracking.mark_price) == Decimal("95")
    assert tracking.mark_date == date(2026, 12, 6)
    assert Decimal(tracking.fee_rate) == Decimal("0.002")
    assert Decimal(tracking.benchmark_return_pct) == Decimal("0")
    assert tracking.stop_distance_pct is None
    assert tracking.closed_notified_at is None
    assert Decimal(tracking.scale_factor) == Decimal("1")
    assert Decimal(tracking.last_raw_close) == Decimal("94.50")
    assert tracking.last_raw_close_date == date(2026, 12, 6)


def test_only_one_final_row_per_signal(db) -> None:
    import sqlalchemy.exc

    with db.begin() as conn:
        signal_id = _signal(conn, _asset(conn, "ONE.IS"))
    insert = text(
        """
        INSERT INTO signal_results (
            signal_id, horizon_days, is_final, entry_date, entry_price, exit_date,
            exit_price, exit_reason, gross_return_pct, net_return_pct, net_pnl_try,
            max_gain_pct, max_drawdown_pct, is_success, fee_rate, calc_version, computed_at
        )
        VALUES (
            :id, :horizon, true, DATE '2026-12-02', 1, DATE '2026-12-03', 1, 'stop',
            0, 0, 0, 0, 0, false, 0.002, 2, now()
        )
        """
    )
    with db.begin() as conn:
        conn.execute(insert, {"id": signal_id, "horizon": 20})
    with pytest.raises(sqlalchemy.exc.IntegrityError):
        with db.begin() as conn:
            conn.execute(insert, {"id": signal_id, "horizon": 10})



# --- 0010_price_scale: öneri ölçeği -------------------------------------------------

_TRACKING_V1_COLUMNS = [
    "signal_id", "symbol", "asset_type", "signal_date", "signal_price",
    "suggested_quantity", "suggested_stop_price", "decision_status", "position_id",
    "shadow_status", "entry_date", "entry_price", "exit_date", "exit_price",
    "exit_reason", "mark_date", "mark_price", "max_high", "min_low", "fee_rate",
    "net_return_pct", "net_pnl_try", "benchmark_return_pct", "stop_distance_pct",
    "closed_notified_at",
]


def _columns(conn, table: str) -> list[str]:
    return conn.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = :t ORDER BY ordinal_position"
        ),
        {"t": table},
    ).scalars().all()


def test_price_scale_migration_downgrades_and_upgrades_cleanly(db) -> None:
    from alembic import command
    from alembic.config import Config

    config = Config("alembic.ini")
    command.downgrade(config, "0009_measure")
    try:
        with db.connect() as conn:
            assert _columns(conn, "v_signal_tracking") == _TRACKING_V1_COLUMNS
            assert "scale_anchor" not in _columns(conn, "signals")
            assert "scale_factor" not in _columns(conn, "paper_positions")
    finally:
        command.upgrade(config, "head")
    with db.connect() as conn:
        tracking = _columns(conn, "v_signal_tracking")
        assert tracking[: len(_TRACKING_V1_COLUMNS)] == _TRACKING_V1_COLUMNS
        assert tracking[len(_TRACKING_V1_COLUMNS) :] == [
            "scale_factor",
            "last_raw_close",
            "last_raw_close_date",
        ]
        assert "scale_anchor" in _columns(conn, "signals")
        assert {"scale_anchor", "scale_factor"} <= set(_columns(conn, "paper_positions"))


def test_signal_anchor_roundtrips_and_is_written_once(db) -> None:
    from src.db.models import Signal

    with db.begin() as conn:
        signal_id = _signal(conn, _asset(conn, "ANCH.IS"))
    session = Session(db)
    repo = Repository(session)
    first = [{"date": "2026-11-20", "close": "40.10"}]
    repo.set_signal_anchor(signal_id, first)
    repo.set_signal_anchor(signal_id, [{"date": "2026-11-21", "close": "99"}])
    session.commit()
    session.expire_all()
    assert session.get(Signal, signal_id).scale_anchor == first
    session.close()


# --- b dilimi: takip bloğu ve "takip bitti" iddiası ---------------------------------


def test_tracking_rows_real_positions_and_closed_claims_on_postgres(db) -> None:
    from src.portfolio.shadow import sync_shadow

    with db.begin() as conn:
        stopped_id = _asset(conn, "ALARK.IS")
        open_id = _asset(conn, "TUPRS.IS")
        orphan_id = _asset(conn, "ORPHN.IS")
    day = date(2026, 12, 3)
    session = Session(db)
    repo = Repository(session)
    repo.upsert_prices(
        stopped_id,
        _bars(day, [("103", "104", "102.5", "103.8"), ("103.4", "104", "103", "103.5"),
                    ("96", "96", "94", "94.5")]),
    )
    repo.upsert_prices(
        open_id,
        _bars(day, [("200", "201", "199", "200"), ("201.5", "203", "201", "202"),
                    ("202", "206", "201", "205")]),
    )

    def signal(asset_id: int, price: str, stop: str, signal_day: date = day) -> int:
        return repo.create_signal(
            asset_id=asset_id, signal_date=signal_day, price=Decimal(price),
            total_score=Decimal("6"), triggered_rules=[], indicators_snapshot={},
            suggested_amount_try=Decimal("1000"), suggested_quantity=Decimal("10"),
            suggested_stop_price=Decimal(stop),
        )

    stopped = signal(stopped_id, "103.8", "95")
    opened = signal(open_id, "200", "188")
    repo.open_pending_decision(stopped)
    repo.open_pending_decision(opened)
    session.execute(text("UPDATE signal_decisions SET status = 'bought' WHERE signal_id = :id"), {"id": opened})
    sync_shadow(repo, date(2026, 12, 5))
    orphan = signal(orphan_id, "10", "9")  # gölgesi yok
    final = text(
        """
        INSERT INTO signal_results (
            signal_id, horizon_days, is_final, entry_date, entry_price, exit_date,
            exit_price, exit_reason, gross_return_pct, net_return_pct, net_pnl_try,
            max_gain_pct, max_drawdown_pct, is_success, fee_rate, calc_version, computed_at
        )
        VALUES (
            :id, 20, true, DATE '2026-12-04', 103.4, DATE '2026-12-05', 95, 'stop',
            -8.1, -8.5, -88, 0.6, -8.1, false, 0.002, 3, now()
        )
        """
    )
    session.execute(final, {"id": stopped})
    session.execute(final, {"id": orphan})
    session.commit()
    with db.begin() as conn:
        _tx(conn, open_id, "buy", "5", "199", "2026-12-04T10:00:00")

    rows = repo.list_tracking(["stock", "commodity"], [])
    assert [row.signal_id for row in rows] == [orphan, opened]  # kapanmış ALARK yok, en yeni önce
    tuprs = next(row for row in rows if row.signal_id == opened)
    assert tuprs.asset_id == open_id
    assert tuprs.shadow_status == "open"
    assert tuprs.decision_status == "bought"
    assert tuprs.entry_price == Decimal("201.5")
    assert tuprs.mark_price == Decimal("205")
    assert tuprs.mark_date == date(2026, 12, 5)
    assert tuprs.net_pnl_try is not None and tuprs.stop_distance_pct is not None
    assert tuprs.scale_factor == Decimal("1")
    assert next(row for row in rows if row.signal_id == orphan).shadow_status is None
    assert [row.signal_id for row in repo.list_tracking(["stock"], [orphan])] == [opened]
    assert repo.list_tracking(["crypto"], []) == []

    real = repo.real_positions([open_id, stopped_id])
    assert set(real) == {open_id}
    assert real[open_id].quantity == Decimal("5")
    assert real[open_id].avg_cost == Decimal("199")
    assert real[open_id].last_close == Decimal("205")
    assert real[open_id].last_close_date == date(2026, 12, 5)
    assert repo.real_positions([]) == {}

    assert repo.finals_without_shadow() == [(orphan, "ORPHN.IS", "stock")]

    stamp = datetime(2026, 12, 5, 16, 0, 0, 123456, tzinfo=UTC)
    claimed = repo.claim_closed_notices(stamp)
    session.commit()
    assert [(row.signal_id, row.asset_id, row.exit_reason, row.decision_status) for row in claimed] == [
        (stopped, stopped_id, "stop", "pending")
    ]
    assert claimed[0].net_pnl_try == Decimal("-88")
    assert repo.claim_closed_notices(datetime(2026, 12, 6, tzinfo=UTC)) == []
    assert repo.release_closed_notices([claimed[0].position_id], datetime(2026, 12, 6, tzinfo=UTC)) == 0
    assert repo.release_closed_notices([claimed[0].position_id], stamp) == 1
    session.commit()
    assert [row.signal_id for row in repo.claim_closed_notices(stamp)] == [stopped]
    session.commit()
    notified = session.execute(
        text("SELECT closed_notified_at FROM v_signal_tracking WHERE signal_id = :id"), {"id": stopped}
    ).scalar_one()
    session.close()
    assert notified == stamp


# --- e dilimi: haftalık karne okuması -----------------------------------------------


def test_weekly_report_data_on_postgres(db) -> None:
    with db.begin() as conn:
        final_asset = _asset(conn, "ALARK.IS")
        open_asset = _asset(conn, "TUPRS.IS")
        random_asset = _asset(conn, "RAND.IS")
        # uq_paper_random_day: (book, asset_id, signal_date) random'da tekil. Açık satır
        # aynı gün ve sınıfta ama başka varlıkta (canlıda place_random da böyle açar).
        open_random_asset = _asset(conn, "RAND2.IS")
    session = Session(db)
    repo = Repository(session)

    def signal(asset_id: int, day: date) -> int:
        return repo.create_signal(
            asset_id=asset_id, signal_date=day, price=Decimal("100"), total_score=Decimal("6"),
            triggered_rules=[], indicators_snapshot={}, suggested_amount_try=Decimal("1000"),
            suggested_quantity=Decimal("10"), suggested_stop_price=Decimal("90"),
        )

    old = signal(final_asset, date(2026, 11, 20))
    fresh = signal(open_asset, date(2026, 12, 22))
    repo.open_pending_decision(old)
    session.execute(text("UPDATE signal_decisions SET status = 'skipped' WHERE signal_id = :id"), {"id": old})
    session.execute(
        text(
            """
            INSERT INTO signal_results (
                signal_id, horizon_days, is_final, entry_date, entry_price, exit_date,
                exit_price, exit_reason, gross_return_pct, net_return_pct, net_pnl_try,
                max_gain_pct, max_drawdown_pct, benchmark_return_pct, deposit_return_pct,
                is_success, fee_rate, calc_version, computed_at
            )
            VALUES
                (:id, 5, false, DATE '2026-11-23', 100, DATE '2026-11-27', 99, 'horizon',
                 -1, -1.4, -14, 1, -1, 0.5, NULL, false, 0.002, 3, now()),
                (:id, 20, true, DATE '2026-11-23', 100, DATE '2026-12-23', 90, 'stop',
                 -10, -10.4, -104, 1, -10, NULL, 0.8, false, 0.002, 3, now())
            """
        ),
        {"id": old},
    )
    paper = text(
        """
        INSERT INTO paper_positions (book, signal_id, asset_id, status, quantity, stop_price,
                                     signal_date, net_return_pct)
        VALUES (:book, :signal, :asset, :status, 10, 90, :day, :net)
        """
    )
    session.execute(paper, {"book": "shadow", "signal": old, "asset": final_asset, "status": "closed",
                            "day": date(2026, 11, 20), "net": Decimal("-10.4")})
    session.execute(paper, {"book": "random", "signal": None, "asset": random_asset, "status": "closed",
                            "day": date(2026, 11, 20), "net": Decimal("2.5")})
    session.execute(paper, {"book": "random", "signal": None, "asset": open_random_asset, "status": "open",
                            "day": date(2026, 11, 20), "net": Decimal("9")})
    session.commit()
    with db.begin() as conn:
        _tx(conn, open_asset, "buy", "10", "100", "2026-12-01T10:00:00")
        _tx(conn, open_asset, "sell", "4", "110", "2026-12-01T11:00:00")

    data = repo.weekly_report_data(date(2026, 12, 21), date(2026, 12, 27))
    session.close()

    assert data.week_decisions == [None]  # yalnız bu haftanın sinyali, karar satırı yok
    assert [(row.signal_id, row.symbol, row.asset_type, row.decision_status) for row in data.finals] == [
        (old, "ALARK.IS", "stock", "skipped")
    ]
    final = data.finals[0]
    assert final.net_return_pct == Decimal("-10.4")
    assert final.benchmark_return_pct is None
    assert final.deposit_return_pct == Decimal("0.8")
    assert final.signal_date == date(2026, 11, 20)
    assert final.exit_date == date(2026, 12, 23)
    assert data.open_count == 1  # TUPRS gölgesiz; ALARK kapanmış
    assert [(row.asset_type, row.signal_date, row.net_return_pct) for row in data.random_closed] == [
        ("stock", date(2026, 11, 20), Decimal("2.5"))
    ]
    assert data.realized_count == 1
    assert data.realized_pnl == Decimal("40")
    assert fresh > old


# --- g3: mevduat geriye doldurma -------------------------------------------------------


def test_save_result_keeps_deposit_only_for_the_same_period_and_fill_touches_only_null(db) -> None:
    from dataclasses import replace

    from src.evaluation.measure import HorizonResult

    with db.begin() as conn:
        asset = _asset(conn, "DEPO.IS")
        signal = _signal(conn, asset)
    session = Session(db)
    repo = Repository(session)
    stamp = datetime(2026, 12, 23, 16, 0, tzinfo=UTC)
    base = HorizonResult(
        horizon_days=20, is_final=True, entry_date=date(2026, 12, 2), entry_price=Decimal("40"),
        exit_date=date(2026, 12, 30), exit_price=Decimal("42"), exit_reason="horizon",
        gross_return_pct=Decimal("5"), net_return_pct=Decimal("4.6"), net_pnl_try=Decimal("46"),
        max_gain_pct=Decimal("6"), max_drawdown_pct=Decimal("-1"), benchmark_return_pct=Decimal("1"),
        deposit_return_pct=Decimal("2.5"), is_success=True, fee_rate=Decimal("0.002"),
    )

    def stored() -> tuple:
        return session.execute(
            text("SELECT deposit_return_pct, net_return_pct, exit_date FROM signal_results "
                 "WHERE signal_id = :id AND horizon_days = 20"),
            {"id": signal},
        ).one()

    repo.save_result(signal, base, stamp)
    # Aynı dönem, yalnız net getiri değişti, mevduat hesaplanamadı → eski değer korunur.
    repo.save_result(signal, replace(base, net_return_pct=Decimal("4.1"), deposit_return_pct=None), stamp)
    assert stored() == (Decimal("2.5000"), Decimal("4.1000"), date(2026, 12, 30))
    # Dönem değişti (çıkış tarihi), mevduat yok → NULL.
    moved = replace(base, exit_date=date(2026, 12, 21), exit_reason="stop", deposit_return_pct=None)
    repo.save_result(signal, moved, stamp)
    assert stored()[0] is None and stored()[2] == date(2026, 12, 21)
    # fill_deposit yalnız NULL'u doldurur, başka kolona dokunmaz; ikinci çağrı 0 satır.
    assert repo.fill_deposit(signal, 20, Decimal("1.9")) == 1
    assert repo.fill_deposit(signal, 20, Decimal("7")) == 0
    assert stored() == (Decimal("1.9000"), Decimal("4.6000"), date(2026, 12, 21))
    assert repo.list_results()[(signal, 20)].deposit_return_pct == Decimal("1.9000")
    session.commit()
    session.close()


# --- 0011_stop_alerts: gerçek pozisyon stop uyarısı ----------------------------------


def test_stop_candidates_episode_scale_claims_and_release_on_postgres(db) -> None:
    from dataclasses import replace

    from src.notify.stop_alert import decide_alert

    with db.begin() as conn:
        asset = _asset(conn, "ALARK.IS")
        signal = _signal(conn, asset)  # öneri stopu 36
        conn.execute(
            text(
                """
                INSERT INTO paper_positions (book, signal_id, asset_id, status, quantity, stop_price,
                                             signal_date, scale_factor)
                VALUES ('shadow', :signal, :asset, 'open', 25, 36, DATE '2026-12-01', 0.9)
                """
            ),
            {"signal": signal, "asset": asset},
        )
        # Önceki dönem: elle alım ve tam satış (lot sıfır). Yeni dönem: sinyale bağlı alım.
        _tx(conn, asset, "buy", "10", "40", "2026-12-01T09:00:00")
        _tx(conn, asset, "sell", "10", "41", "2026-12-01T10:00:00")
        new_tx = conn.execute(
            text(
                """
                INSERT INTO transactions (tx_type, asset_id, quantity, price, fee, tx_date,
                                          signal_id, source, created_at)
                VALUES ('buy', :asset, 25, 40, 0, DATE '2026-12-01', :signal, 'button',
                        TIMESTAMPTZ '2026-12-01 11:00:00+00')
                RETURNING id
                """
            ),
            {"asset": asset, "signal": signal},
        ).scalar_one()
        for day, low in (("2026-11-20", "30"), ("2026-12-02", "33"), ("2026-12-03", "32")):
            conn.execute(
                text(
                    """
                    INSERT INTO price_history (asset_id, date, open, high, low, close, volume)
                    VALUES (:asset, CAST(:day AS date), 34, 35, :low, 33, 1)
                    """
                ),
                {"asset": asset, "day": day, "low": low},
            )
    session = Session(db)
    repo = Repository(session)
    assert repo.stop_candidates(["crypto"], date(2026, 11, 1)) == []
    [candidate] = repo.stop_candidates(["stock", "commodity"], date(2026, 11, 25))
    assert candidate.episode_tx_id == new_tx and candidate.episode_start == date(2026, 12, 1)
    assert candidate.quantity == Decimal("25") and candidate.last_alert is None
    [stop] = candidate.stops
    assert (stop.signal_id, stop.suggested_stop, stop.scale_factor) == (signal, Decimal("36"), Decimal("0.9"))
    assert stop.real_stop == Decimal("32.4")
    assert [item.day for item in candidate.candles] == [date(2026, 12, 2), date(2026, 12, 3)]

    decision = decide_alert(candidate, date(2026, 12, 3))
    assert decision.send and decision.candle.low == Decimal("32")
    first = repo.claim_stop_alert(candidate, decision, date(2026, 12, 3))
    assert first is not None
    assert repo.claim_stop_alert(candidate, decision, date(2026, 12, 3)) is None  # aynı gün
    assert repo.claim_stop_alert(candidate, decision, date(2026, 12, 4)) is None  # aynı mum
    session.commit()

    [again] = repo.stop_candidates(["stock"], date(2026, 11, 25))
    assert again.last_alert is not None and again.last_alert.alert_id == first
    assert again.last_alert.candle_date == date(2026, 12, 3) and again.last_alert.low == Decimal("32")

    assert repo.claim_no_stop_notice(candidate, date(2026, 12, 3)) is not None
    assert repo.claim_no_stop_notice(candidate, date(2026, 12, 4)) is None
    other = replace(candidate, episode_tx_id=candidate.episode_tx_id + 1000)
    assert repo.claim_no_stop_notice(other, date(2026, 12, 4)) is not None

    session.execute(text("UPDATE stop_alerts SET snoozed_on = DATE '2026-12-03' WHERE id = :id"), {"id": first})
    assert repo.release_stop_alerts([first]) == 0  # susturulmuşa dokunulmaz
    session.execute(text("UPDATE stop_alerts SET snoozed_on = NULL WHERE id = :id"), {"id": first})
    assert repo.release_stop_alerts([first]) == 1
    session.commit()
    session.close()


def test_stop_alerts_migration_downgrades_and_upgrades_cleanly(db) -> None:
    from alembic import command
    from alembic.config import Config

    config = Config("alembic.ini")
    try:
        command.downgrade(config, "0010_price_scale")
        with db.connect() as conn:
            assert conn.execute(text("SELECT to_regclass('stop_alerts')")).scalar() is None
    finally:
        command.upgrade(config, "head")
    with db.connect() as conn:
        assert conn.execute(text("SELECT to_regclass('stop_alerts')")).scalar() == "stop_alerts"


# --- 0012_drop_legacy_views: eski view artıkları ----------------------------------


def _report_columns(conn) -> list[str]:
    return conn.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'v_signal_report' ORDER BY ordinal_position"
        )
    ).scalars().all()


def test_legacy_views_migration_downgrades_to_the_last_definitions_and_back(db) -> None:
    from alembic import command
    from alembic.config import Config

    with db.begin() as conn:
        ids = [_signal(conn, _asset(conn, f"L{index}.IS")) for index in range(3)]
        for signal_id, status in zip(ids, ["pending", "expired", "skipped"], strict=True):
            conn.execute(
                text("INSERT INTO signal_decisions (signal_id, status) VALUES (:id, :status)"),
                {"id": signal_id, "status": status},
            )
    config = Config("alembic.ini")
    try:
        command.downgrade(config, "0011_stop_alerts")
        with db.connect() as conn:
            # 0009 REPORT_V2 (son tanım): unanswered aynı sırada geri gelir.
            assert _report_columns(conn) == ["total", "bought", "skipped", "unanswered", "pending", "expired"]
            assert conn.execute(text("SELECT unanswered FROM v_signal_report")).scalar() == 2
            # 0004 MISSED (son tanım) bugünkü şemada kurulur ve okunur.
            missed = conn.execute(text("SELECT signal_id FROM v_missed_signals")).scalars().all()
            assert sorted(missed) == sorted(ids[1:])
    finally:
        command.upgrade(config, "head")
    with db.connect() as conn:
        assert conn.execute(text("SELECT to_regclass('v_missed_signals')")).scalar() is None
        assert _report_columns(conn) == ["total", "bought", "skipped", "pending", "expired"]
        row = conn.execute(text("SELECT total, bought, skipped, pending, expired FROM v_signal_report")).one()
    assert tuple(row) == (3, 0, 1, 1, 1)


def test_fx_divergence_record_on_postgres_does_not_block_and_is_written_once(db, monkeypatch) -> None:
    """Kurulum kurallarla: data_quality_issues asset_id FK → var olan USDTRY=X varlığı;
    UNIQUE (asset_id, issue_date, issue_type) → ikinci koşu ON CONFLICT DO NOTHING;
    issue_type varchar(32) → 'fx_divergence' 13 karakter, CHECK yok; settings.key varchar(64)."""
    import src.jobs.runner as runner
    from src.config import TIMEZONE, USDTRY_SYMBOL

    with db.begin() as conn:
        asset_id = _asset(conn, USDTRY_SYMBOL)
        conn.execute(
            text("UPDATE assets SET asset_type = 'commodity', is_benchmark = true WHERE id = :id"),
            {"id": asset_id},
        )
    session = Session(db)
    repo = Repository(session)

    def bar(day: date, close: str) -> Candle:
        value = Decimal(close)
        return Candle(date=day, open=value, high=value, low=value, close=value, volume=Decimal(0))

    repo.upsert_prices(asset_id, [bar(date(2026, 12, 21), "43.25"), bar(date(2026, 12, 22), "43.40")])
    session.commit()
    monkeypatch.setattr(runner, "fetch_tcmb_usdtry", lambda _today: [(date(2026, 12, 22), Decimal("42.00"))])
    at = datetime(2026, 12, 23, 18, 30, tzinfo=TIMEZONE)

    _text, first, failure = runner.attach_fx_check(repo, at)
    session.commit()
    _text, second, _failure = runner.attach_fx_check(repo, at)
    session.commit()

    assert failure is None and first is not None and second is None
    rows = session.execute(
        text("SELECT issue_type, issue_date, excluded_until, details->>'right_close' FROM data_quality_issues")
    ).all()
    assert rows == [("fx_divergence", date(2026, 12, 22), None, "42.00")]
    assert repo.is_signal_blocked(asset_id, date(2026, 12, 23)) is False
    closes = session.execute(
        text("SELECT close FROM price_history WHERE asset_id = :id ORDER BY date"), {"id": asset_id}
    ).scalars().all()
    assert [Decimal(c) for c in closes] == [Decimal("43.25"), Decimal("43.40")]
    session.close()
