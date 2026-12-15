"""Worker SQL sorgularının gerçek Postgres 18.7 üzerinde PREPARE ve işlem testleri."""

from __future__ import annotations

import json
import os
import re
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text


def _in_ci() -> bool:
    return (
        os.getenv("CI", "").lower() == "true"
        or os.getenv("GITHUB_ACTIONS", "").lower() == "true"
    )


pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL") and not _in_ci(),
    reason="TEST_DATABASE_URL yok",
)

WORKER_DIR = Path(__file__).resolve().parents[1] / "worker"


def _sqlalchemy_url() -> str:
    url = os.getenv("TEST_DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("CI ortamında TEST_DATABASE_URL tanımlı değil")
    return url


def _psycopg_url() -> str:
    url = _sqlalchemy_url()
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def _load_worker_catalog() -> list[dict]:
    script = (
        "import { workerSqlCatalog } from './src/sql.ts'; "
        "console.log(JSON.stringify(workerSqlCatalog()));"
    )
    proc = subprocess.run(
        ["node", "--experimental-strip-types", "--input-type=module", "-e", script],
        cwd=WORKER_DIR,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def _load_insert_trade_variants() -> list[dict]:
    script = (
        "import { insertTrade } from './src/sql.ts'; "
        "console.log(JSON.stringify(["
        "  insertTrade({ updateId: 1, txType: 'deposit', assetId: null, quantity: '13000', price: '1', txDate: '2026-12-15', chatId: 1, force: false }),"
        "  insertTrade({ updateId: 2, txType: 'withdraw', assetId: null, quantity: '1000', price: '1', txDate: '2026-12-15', chatId: 1, force: false }),"
        "  insertTrade({ updateId: 3, txType: 'buy', assetId: 1, quantity: '31', price: '103.80', txDate: '2026-12-15', chatId: 1, force: false }),"
        "  insertTrade({ updateId: 4, txType: 'sell', assetId: 1, quantity: '10', price: '110', txDate: '2026-12-15', chatId: 1, force: false })"
        "]));"
    )
    proc = subprocess.run(
        ["node", "--experimental-strip-types", "--input-type=module", "-e", script],
        cwd=WORKER_DIR,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def _convert_placeholders(sql_text: str, values: list) -> tuple[str, dict[str, object]]:
    """$1, $2 ... yer tutucularını psycopg adlandırılmış parametrelerine çevirir."""
    escaped = sql_text.replace("%", "%%")
    converted = re.sub(r"\$(\d+)", lambda match: f"%(p{match.group(1)})s", escaped)
    params = {f"p{idx}": val for idx, val in enumerate(values, start=1)}
    return converted, params


@pytest.fixture(scope="module")
def migrated_db():
    os.environ["DATABASE_URL"] = _sqlalchemy_url()
    from alembic import command
    from alembic.config import Config

    engine = create_engine(_sqlalchemy_url())
    command.upgrade(Config("alembic.ini"), "head")
    return engine


@pytest.fixture
def clean_db(migrated_db):
    with migrated_db.begin() as conn:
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
    return migrated_db


def test_every_worker_sql_prepares_on_postgres(migrated_db) -> None:
    import psycopg

    catalog = _load_worker_catalog()
    assert len(catalog) >= 21
    with psycopg.connect(_psycopg_url()) as conn:
        for idx, entry in enumerate(catalog):
            stmt_name = f"worker_prep_{idx}"
            conn.execute(f"PREPARE {stmt_name} AS {entry['query']['text']}")
            conn.execute(f"DEALLOCATE {stmt_name}")


def test_insert_trade_all_variants_execute_on_postgres(clean_db) -> None:
    with clean_db.begin() as conn:
        asset_id = conn.execute(
            text(
                """
                INSERT INTO assets (symbol, name, asset_type, created_at)
                VALUES ('AHGAZ.IS', 'Ahlatcı', 'stock', now())
                RETURNING id
                """
            )
        ).scalar_one()

    variants = _load_insert_trade_variants()
    deposit_q, withdraw_q, buy_q, sell_q = variants
    buy_q["values"][2] = asset_id
    sell_q["values"][2] = asset_id

    import psycopg

    with psycopg.connect(_psycopg_url(), autocommit=True) as conn:
        row = conn.execute(*_convert_placeholders(deposit_q["text"], deposit_q["values"])).fetchone()
        assert row == (True, True, None)

        row = conn.execute(*_convert_placeholders(withdraw_q["text"], withdraw_q["values"])).fetchone()
        assert row == (True, True, None)

        row = conn.execute(*_convert_placeholders(buy_q["text"], buy_q["values"])).fetchone()
        assert row == (True, True, None)

        # Fazla satış reddi (eldeki 31 lot, satış 40 lot)
        oversell_vals = list(sell_q["values"])
        oversell_vals[0] = 99
        oversell_vals[3] = "40"
        row = conn.execute(*_convert_placeholders(sell_q["text"], oversell_vals)).fetchone()
        assert row == (True, False, "oversell")

        # Geçerli satış (10 lot)
        row = conn.execute(*_convert_placeholders(sell_q["text"], sell_q["values"])).fetchone()
        assert row == (True, True, None)

        # Aynı update_id tekrar gönderilirse çift kayıt oluşmaz
        dup = conn.execute(*_convert_placeholders(deposit_q["text"], deposit_q["values"])).fetchone()
        assert dup == (False, False, None)

        cash = conn.execute("SELECT cash FROM v_cash").fetchone()[0]
        qty = conn.execute("SELECT quantity FROM v_positions WHERE asset_id = %s", (asset_id,)).fetchone()[0]
        assert Decimal(cash) == Decimal("13000") - Decimal("1000") - Decimal("31") * Decimal("103.80") + Decimal("10") * Decimal("110")
        assert Decimal(qty) == Decimal("21")


def test_undo_bought_and_skipped_leave_shadow_untouched(clean_db) -> None:
    with clean_db.begin() as conn:
        asset_id = conn.execute(
            text(
                """
                INSERT INTO assets (symbol, name, asset_type, created_at)
                VALUES ('THYAO.IS', 'THY', 'stock', now())
                RETURNING id
                """
            )
        ).scalar_one()
        sig_bought = conn.execute(
            text(
                """
                INSERT INTO signals (
                    asset_id, signal_date, price, total_score, triggered_rules,
                    indicators_snapshot, suggested_amount_try, suggested_quantity,
                    suggested_stop_price, created_at
                )
                VALUES (:a, DATE '2026-12-10', 300, 6, '[]'::jsonb, '{}'::jsonb, 3000, 10, 270, now())
                RETURNING id
                """
            ),
            {"a": asset_id},
        ).scalar_one()
        sig_skip = conn.execute(
            text(
                """
                INSERT INTO signals (
                    asset_id, signal_date, price, total_score, triggered_rules,
                    indicators_snapshot, suggested_amount_try, suggested_quantity,
                    suggested_stop_price, created_at
                )
                VALUES (:a, DATE '2026-12-11', 310, 6, '[]'::jsonb, '{}'::jsonb, 3100, 10, 280, now())
                RETURNING id
                """
            ),
            {"a": asset_id},
        ).scalar_one()
        conn.execute(
            text("INSERT INTO signal_decisions (signal_id, status) VALUES (:b, 'pending'), (:s, 'pending')"),
            {"b": sig_bought, "s": sig_skip},
        )
        pos_id = conn.execute(
            text(
                """
                INSERT INTO paper_positions (book, signal_id, asset_id, status, quantity, stop_price, signal_date)
                VALUES ('shadow', :b, :a, 'open', 10, 270, DATE '2026-12-10')
                RETURNING id
                """
            ),
            {"b": sig_bought, "a": asset_id},
        ).scalar_one()
        conn.execute(
            text(
                """
                INSERT INTO paper_snapshots (position_id, snapshot_date, close)
                VALUES (:p, DATE '2026-12-11', 305)
                """
            ),
            {"p": pos_id},
        )

    catalog = {entry["name"]: entry["query"]["text"] for entry in _load_worker_catalog()}
    buy_sql = catalog["buyDecision"]
    skip_sql = catalog["skipDecision"]
    undo_sql = catalog["undoDecision"]

    import psycopg

    with psycopg.connect(_psycopg_url(), autocommit=True) as conn:
        assert conn.execute(*_convert_placeholders(buy_sql, [10, asset_id, "10", "300", sig_bought, "bought", 1])).fetchone() == (True, True, False)
        assert conn.execute(*_convert_placeholders(skip_sql, [11, sig_skip, 1])).fetchone() == (True, True, False)

        tx_count_before_skip_undo = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        assert conn.execute(*_convert_placeholders(undo_sql, [12, sig_skip])).fetchone() == (True, True, False)
        tx_count_after_skip_undo = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        assert tx_count_after_skip_undo == tx_count_before_skip_undo

        skip_status = conn.execute("SELECT status FROM signal_decisions WHERE signal_id = %s", (sig_skip,)).fetchone()[0]
        assert skip_status == "pending"

        assert conn.execute(*_convert_placeholders(undo_sql, [13, sig_bought])).fetchone() == (True, True, False)
        bought_row = conn.execute(
            "SELECT status, transaction_id FROM signal_decisions WHERE signal_id = %s",
            (sig_bought,),
        ).fetchone()
        assert bought_row == ("pending", None)
        cancelled = conn.execute("SELECT is_cancelled FROM transactions WHERE signal_id = %s", (sig_bought,)).fetchone()[0]
        assert cancelled is True

        # Gölge portföy tabloları hiç değişmemiş olmalı
        shadow_row = conn.execute(
            "SELECT status, quantity, stop_price FROM paper_positions WHERE id = %s",
            (pos_id,),
        ).fetchone()
        assert shadow_row == ("open", Decimal("10"), Decimal("270"))
        snap_row = conn.execute(
            "SELECT close FROM paper_snapshots WHERE position_id = %s AND snapshot_date = DATE '2026-12-11'",
            (pos_id,),
        ).fetchone()
        assert snap_row == (Decimal("305"),)
