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


def test_missed_detail_and_report_read_the_single_measure(clean_db) -> None:
    """a2: Kaçırdıklarım/Detay/Karne v_signal_tracking'den okur; karar satırı olmayan
    eski sinyal tamamlanınca Karne'ye girer."""
    from sqlalchemy.orm import Session
    from src.db.repository import Repository

    with clean_db.begin() as conn:
        asset_id = conn.execute(
            text(
                """
                INSERT INTO assets (symbol, name, asset_type, created_at)
                VALUES ('AHGAZ.IS', 'AHGAZ', 'stock', now())
                RETURNING id
                """
            )
        ).scalar_one()

        def signal(day: str, price: int, stop: int) -> int:
            return conn.execute(
                text(
                    """
                    INSERT INTO signals (
                        asset_id, signal_date, price, total_score, triggered_rules,
                        indicators_snapshot, suggested_amount_try, suggested_quantity,
                        suggested_stop_price, created_at
                    )
                    VALUES (:a, CAST(:d AS date), :p, 6, '[]'::jsonb, '{}'::jsonb, 1000, 10, :s, now())
                    RETURNING id
                    """
                ),
                {"a": asset_id, "d": day, "p": price, "s": stop},
            ).scalar_one()

        old_id = signal("2026-12-03", 46, 42)
        skipped_id = signal("2026-12-10", 50, 45)
        conn.execute(
            text("INSERT INTO signal_decisions (signal_id, status) VALUES (:s, 'skipped')"),
            {"s": skipped_id},
        )
        conn.execute(
            text(
                """
                INSERT INTO paper_positions (
                    book, signal_id, asset_id, status, quantity, stop_price, signal_date,
                    entry_date, entry_price, exit_date, exit_price, exit_reason,
                    mark_date, mark_price, max_high, min_low, fee_rate,
                    net_return_pct, net_pnl_try, benchmark_return_pct, calc_version
                )
                VALUES
                    ('shadow', :old, :a, 'open', 10, 42, DATE '2026-12-03',
                     DATE '2026-12-04', 46.24, NULL, NULL, NULL,
                     DATE '2026-12-18', 43.96, 49.10, 43.50, 0.002,
                     -5.32, -24.66, 1.5, 2),
                    ('shadow', :skip, :a, 'closed', 10, 45, DATE '2026-12-10',
                     DATE '2026-12-11', 50, DATE '2026-12-15', 45, 'stop',
                     DATE '2026-12-15', 45, 51, 44, 0.002,
                     -10.18, -51.90, -0.5, 2)
                """
            ),
            {"old": old_id, "skip": skipped_id, "a": asset_id},
        )

    session = Session(clean_db)
    repo = Repository(session)
    assert repo.ensure_decisions() == [old_id]
    assert repo.ensure_decisions() == []
    repo.expire_decision(old_id)
    session.commit()
    session.close()

    catalog = {entry["name"]: entry["query"]["text"] for entry in _load_worker_catalog()}
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(_psycopg_url(), row_factory=dict_row) as conn:
        missed = conn.execute(*_convert_placeholders(catalog["MISSED_LIST_SQL"], [])).fetchall()
        detail = conn.execute(
            *_convert_placeholders(catalog["MISSED_DETAIL_SQL"], [old_id])
        ).fetchone()
        report = conn.execute(*_convert_placeholders(catalog["REPORT_SQL"], [])).fetchone()

    assert [row["signal_id"] for row in missed] == [skipped_id, old_id]
    assert {row["decision_status"] for row in missed} == {"skipped", "expired"}
    assert missed[0]["total_count"] == 2
    assert Decimal(missed[0]["total_pnl"]) == Decimal("-76.56")
    assert missed[0]["exit_reason"] == "stop"
    assert missed[0]["exit_date"] == "2026-12-15"
    assert Decimal(missed[1]["stop_distance_pct"]).quantize(Decimal("0.01")) == Decimal("4.46")
    assert detail["entry_date"] == "2026-12-04"
    assert Decimal(detail["entry_price"]) == Decimal("46.24")
    assert Decimal(detail["mark_price"]) == Decimal("43.96")
    assert Decimal(detail["stop_price"]) == Decimal("42")
    assert Decimal(detail["fee_rate"]) == Decimal("0.002")
    assert report == {"total": 2, "bought": 0, "skipped": 1, "pending": 0, "expired": 1}


def test_missed_list_splits_totals_marks_repeats_and_costs(clean_db) -> None:
    """Kaçırdıklarım toplamları: biten/süren/bekleyen ayrımı, gizli satırlar, tekrar ve
    gereken para. Tekrar yalnız önceki KAÇIRILAN öneri hâlâ takipteyken (çıkış > sinyal günü)."""
    with clean_db.begin() as conn:

        def asset(symbol: str) -> int:
            return conn.execute(
                text(
                    """
                    INSERT INTO assets (symbol, name, asset_type, created_at)
                    VALUES (:s, :s, 'stock', now())
                    RETURNING id
                    """
                ),
                {"s": symbol},
            ).scalar_one()

        def signal(asset_id: int, day: str, decision: str) -> int:
            signal_id = conn.execute(
                text(
                    """
                    INSERT INTO signals (
                        asset_id, signal_date, price, total_score, triggered_rules,
                        indicators_snapshot, suggested_amount_try, suggested_quantity,
                        suggested_stop_price, created_at
                    )
                    VALUES (:a, CAST(:d AS date), 50, 6, '[]'::jsonb, '{}'::jsonb, 500, 10, 40, now())
                    RETURNING id
                    """
                ),
                {"a": asset_id, "d": day},
            ).scalar_one()
            conn.execute(
                text("INSERT INTO signal_decisions (signal_id, status) VALUES (:s, :st)"),
                {"s": signal_id, "st": decision},
            )
            return signal_id

        def paper(
            signal_id: int,
            asset_id: int,
            day: str,
            status: str,
            entry: str | None = None,
            exit_day: str | None = None,
            pnl: str | None = None,
        ) -> None:
            conn.execute(
                text(
                    """
                    INSERT INTO paper_positions (
                        book, signal_id, asset_id, status, quantity, stop_price, signal_date,
                        entry_date, entry_price, exit_date, exit_reason, fee_rate, net_pnl_try
                    )
                    VALUES (
                        'shadow', :s, :a, :st, 10, 40, CAST(:d AS date),
                        CASE WHEN CAST(:e AS numeric) IS NULL THEN NULL
                             ELSE CAST(:d AS date) + 1 END,
                        CAST(:e AS numeric), CAST(:x AS date),
                        CASE WHEN CAST(:x AS date) IS NULL THEN NULL ELSE 'stop' END,
                        CASE WHEN CAST(:e AS numeric) IS NULL THEN NULL ELSE 0.002 END,
                        CAST(:p AS numeric)
                    )
                    """
                ),
                {"s": signal_id, "a": asset_id, "st": status, "d": day, "e": entry,
                 "x": exit_day, "p": pnl},
            )

        x = asset("AHGAZ.IS")
        y = asset("THYAO.IS")
        # X: x1 kapalı (çıkış 11-10); x2 onun takibinde → tekrar; x3 x1'in çıkış günü → sınır,
        # tekrar değil; x4 (gölgesiz) ve x5 (giriş bekliyor) açık x3'ün takibinde → tekrar.
        x1 = signal(x, "2026-11-02", "skipped")
        paper(x1, x, "2026-11-02", "closed", "50", "2026-11-10", "-51.90")
        x2 = signal(x, "2026-11-05", "expired")
        paper(x2, x, "2026-11-05", "closed", "48", "2026-11-09", "20.00")
        x3 = signal(x, "2026-11-10", "skipped")
        paper(x3, x, "2026-11-10", "open", "52", None, "15.50")
        x4 = signal(x, "2026-11-12", "skipped")
        x5 = signal(x, "2026-11-13", "expired")
        paper(x5, x, "2026-11-13", "waiting_entry")
        # Y: alınmış y1 açıkken gelen kaçırılan y2 tekrar DEĞİL; y2 açık, fiyatsız.
        y1 = signal(y, "2026-11-02", "bought")
        paper(y1, y, "2026-11-02", "open", "100", None, "30.00")
        y2 = signal(y, "2026-11-04", "skipped")
        paper(y2, y, "2026-11-04", "open", "100", None, None)
        # Z: her biri ayrı varlıkta, eski, kapalı; en eski ikisi listede görünmez.
        z_pnls = ["10", "-5", "7.25", "3", "-2.5", "1"]
        z_ids = []
        for index, pnl in enumerate(z_pnls, start=1):
            z = asset(f"Z{index}.IS")
            sid = signal(z, f"2026-10-0{index}", "skipped")
            paper(sid, z, f"2026-10-0{index}", "closed", "10", f"2026-10-1{index}", pnl)
            z_ids.append(sid)

    catalog = {entry["name"]: entry["query"]["text"] for entry in _load_worker_catalog()}
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(_psycopg_url(), row_factory=dict_row) as conn:
        rows = conn.execute(*_convert_placeholders(catalog["MISSED_LIST_SQL"], [])).fetchall()

    def dec(value) -> Decimal:
        return Decimal("0") if value is None else Decimal(value)

    assert len(rows) == 10
    assert y1 not in [row["signal_id"] for row in rows]
    assert [row["signal_id"] for row in rows][-2:] == [z_ids[3], z_ids[2]]
    repeat = {row["signal_id"]: row["is_repeat"] for row in rows}
    assert repeat[x2] is True
    assert repeat[x3] is False
    assert repeat[x4] is True
    assert repeat[x5] is True
    assert repeat[x1] is False
    assert repeat[y2] is False
    assert all(repeat[sid] is False for sid in z_ids[2:])

    top = rows[0]
    # Her satır bir gruba düşer; grup tutarları toplamı verir (NULL = 0, tam eşit).
    assert top["total_count"] == 12
    assert top["closed_count"] + top["open_count"] + top["waiting_count"] == top["total_count"]
    assert dec(top["closed_pnl"]) + dec(top["open_pnl"]) == dec(top["total_pnl"])
    assert top["closed_count"] == 8
    assert dec(top["closed_pnl"]) == Decimal("-18.15")
    assert top["open_count"] == 2
    assert top["open_unpriced"] == 1
    assert dec(top["open_pnl"]) == Decimal("15.50")
    assert top["waiting_count"] == 2
    assert dec(top["total_pnl"]) == Decimal("-2.65")
    assert top["repeat_count"] == 3
    assert dec(top["unique_pnl"]) == Decimal("-22.65")
    assert top["hidden_count"] == 2
    assert dec(top["hidden_pnl"]) == Decimal("5")
    # Giriş x lot x (1 + komisyon), kuruşuyla: (50+48+52+100+6*10) * 10 * 1.002.
    assert top["entry_count"] == 10
    assert dec(top["entry_cost"]) == Decimal("3106.2")
    # Toplamlar her satırda aynı.
    assert {row["total_count"] for row in rows} == {12}



# --- MARK_DISPATCHED_SQL: bütün modların tetikleyicisi (g4) ---------------------------
# run_slots kuralları (0006_run_slots.py): slot_key PK, status CHECK
# ('dispatched','running','waiting','done','failed'), updated_at NOT NULL default now().
# Kurulum her slot_key'i bir kez yazar, durumlar CHECK listesinden, updated_at hep dolu.

FIRST_SLOTS = [
    "crypto 2026-12-27 09:00",
    "bist 2026-12-28 18:30",
    "evaluate 2026-12-27 19:00",
    "backup 2026-12-27 03:30",
    "report 2026-12-27 20:00",
]


def _mark(conn, catalog: dict[str, str], slot: str) -> list:
    return conn.execute(*_convert_placeholders(catalog["MARK_DISPATCHED_SQL"], [slot])).fetchall()


def _slot(conn, slot: str):
    return conn.execute(
        "SELECT status, dispatched_at, updated_at FROM run_slots WHERE slot_key = %s", (slot,)
    ).fetchone()


def _seed_slot(conn, slot: str, status: str, age_minutes: int) -> None:
    conn.execute(
        """
        INSERT INTO run_slots (slot_key, status, dispatched_at, updated_at)
        VALUES (%s, %s, now() - make_interval(mins => %s), now() - make_interval(mins => %s))
        """,
        (slot, status, age_minutes, age_minutes),
    )


@pytest.mark.parametrize("slot", FIRST_SLOTS, ids=lambda s: s.split()[0])
def test_mark_dispatched_first_trigger_of_the_day_inserts_the_slot(clean_db, slot) -> None:
    import psycopg

    catalog = {entry["name"]: entry["query"]["text"] for entry in _load_worker_catalog()}
    with psycopg.connect(_psycopg_url(), autocommit=True) as conn:
        assert _slot(conn, slot) is None
        assert _mark(conn, catalog, slot) == [(slot,)]
        status, dispatched_at, updated_at = _slot(conn, slot)
    assert status == "dispatched"
    assert dispatched_at is not None and updated_at is not None


@pytest.mark.parametrize("status", ["failed", "waiting", "dispatched"])
def test_mark_dispatched_redispatches_failed_waiting_and_dispatched_like_before(clean_db, status) -> None:
    """Bugünkü davranış: bu üç durumda satır yeniden 'dispatched' olur ve döner
    (zamanlamayı Worker'daki shouldDispatch belirler, SQL değil)."""
    import psycopg

    catalog = {entry["name"]: entry["query"]["text"] for entry in _load_worker_catalog()}
    slot = "report 2026-12-27 20:00"
    with psycopg.connect(_psycopg_url(), autocommit=True) as conn:
        _seed_slot(conn, slot, status, age_minutes=5)
        before = _slot(conn, slot)
        assert _mark(conn, catalog, slot) == [(slot,)]
        after = _slot(conn, slot)
    assert after[0] == "dispatched"
    assert after[1] > before[1] and after[2] > before[2]


def test_mark_dispatched_never_reopens_a_done_slot(clean_db) -> None:
    import psycopg

    catalog = {entry["name"]: entry["query"]["text"] for entry in _load_worker_catalog()}
    slot = "report 2026-12-27 20:00"
    with psycopg.connect(_psycopg_url(), autocommit=True) as conn:
        _seed_slot(conn, slot, "done", age_minutes=120)
        assert _mark(conn, catalog, slot) == []
        assert _slot(conn, slot)[0] == "done"


def test_mark_dispatched_leaves_a_fresh_running_slot_alone_but_retakes_a_stale_one(clean_db) -> None:
    """Gönderim sürerken (running, 30 dk içinde) ikinci karne tetiklenmez; 30 dakikadan
    eski running (çökmüş koşu) yeniden tetiklenebilir, slot sonsuza kadar kilitlenmez."""
    import psycopg

    catalog = {entry["name"]: entry["query"]["text"] for entry in _load_worker_catalog()}
    fresh, stale = "report 2026-12-27 20:00", "crypto 2026-12-27 21:00"
    with psycopg.connect(_psycopg_url(), autocommit=True) as conn:
        _seed_slot(conn, fresh, "running", age_minutes=1)
        _seed_slot(conn, stale, "running", age_minutes=31)
        assert _mark(conn, catalog, fresh) == []
        assert _slot(conn, fresh)[0] == "running"
        assert _mark(conn, catalog, stale) == [(stale,)]
        assert _slot(conn, stale)[0] == "dispatched"


def test_python_claim_slot_refreshes_updated_at_so_mark_sees_running(clean_db) -> None:
    """claim_slot 'running' yazarken updated_at = now() yapar; hemen ardından gelen
    MARK_DISPATCHED satırı ezmez."""
    import psycopg
    from sqlalchemy.orm import Session
    from src.db.repository import Repository

    catalog = {entry["name"]: entry["query"]["text"] for entry in _load_worker_catalog()}
    slot = "report 2026-12-27 20:00"
    with psycopg.connect(_psycopg_url(), autocommit=True) as conn:
        _seed_slot(conn, slot, "dispatched", age_minutes=45)
    with Session(clean_db) as session:
        assert Repository(session).claim_slot(slot) is True
        session.commit()
    with psycopg.connect(_psycopg_url(), autocommit=True) as conn:
        status, _dispatched_at, updated_at = _slot(conn, slot)
        assert status == "running"
        age = conn.execute("SELECT now() - %s::timestamptz", (updated_at,)).fetchone()[0]
        assert age.total_seconds() < 60
        assert _mark(conn, catalog, slot) == []
