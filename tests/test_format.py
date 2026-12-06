"""Telegram metni, sembol eşlemesi ve fiyat çerçevesi."""

import csv
from datetime import datetime
from decimal import Decimal

import pandas as pd
from src.config import TELEGRAM_MAX_CHARS, assets_csv_path
from src.data.seed import to_storage_symbol
from src.data.stocks import candles_from_ohlcv_frame, extract_symbol_frame
from src.notify.telegram import (
    SignalLine,
    build_scan_message,
    build_scan_summary,
    decision_keyboard,
    fmt_try,
    portfolio_inconsistency_line,
    split_message,
)


def test_money_format_matches_turkish_grouping() -> None:
    assert fmt_try(Decimal("50000")) == "50.000 TL"
    assert fmt_try(Decimal("9992.50")) == "9.992,50 TL"
    assert fmt_try(Decimal("1250")) == "1.250 TL"


def test_empty_scan_message_is_short() -> None:
    text = build_scan_message(
        title="BIST",
        when=datetime(2026, 12, 3, 18, 30),
        budget=Decimal("50000"),
        lines=[],
        skipped_short=0,
        errors=[],
    )
    assert "Bugün kriterlere uyan fırsat yok." in text
    assert "Yatırım tavsiyesi değildir." in text


def test_scan_message_lists_lot_stop_and_reason() -> None:
    line = SignalLine(
        symbol="THYAO.IS",
        asset_type="stock",
        score=Decimal("7"),
        price=Decimal("285.50"),
        quantity=Decimal("35"),
        spent_try=Decimal("9992"),
        stop_price=Decimal("268.20"),
        rules=["trend_up", "pullback_sma50", "macd_cross_up"],
        signal_id=42,
    )
    text = build_scan_message(
        title="BIST",
        when=datetime(2026, 12, 3, 18, 30),
        budget=Decimal("50000"),
        lines=[line],
        skipped_short=0,
        errors=[],
    )
    assert "Sinyal: 1" in text
    assert "#42 THYAO | Puan 7" in text
    assert "Fiyat: 285,50 TL | Öneri: 35 lot (9.992 TL)" in text
    assert "Stop: 268,20 TL" in text
    assert "Yükselen trend, SMA50'ye geri çekilme, MACD kesişimi" in text
    buttons = decision_keyboard(42)["inline_keyboard"][0]
    assert [item["callback_data"] for item in buttons] == ["d:42:b", "d:42:f", "d:42:s"]
    assert all(len(item["callback_data"].encode()) <= 64 for item in buttons)


def test_majority_warning_is_one_line_and_exceptions_stay_listed() -> None:
    message = "son veri 2026-12-03, beklenen 2026-12-04, atlandı"
    warnings = [{"symbol": f"S{index}", "message": message} for index in range(100)]
    warnings.append({"symbol": "THYAO", "message": "fiyat sıfır, boş veya negatif"})
    text = build_scan_summary(
        title="BIST",
        when=datetime(2026, 12, 5, 1, 42),
        budget=Decimal("50000"),
        signal_count=0,
        skipped_short=0,
        errors=[],
        warnings=warnings,
        scanned=101,
    )
    assert "100/101 hissede son veri 2026-12-03, beklenen 2026-12-04, atlandı" in text
    assert "- THYAO: fiyat sıfır, boş veya negatif" in text
    assert "S0:" not in text
    assert "S99:" not in text


def test_half_of_the_warnings_stay_listed_one_by_one() -> None:
    warnings = [{"symbol": f"A{index}", "message": "aynı"} for index in range(5)]
    warnings.extend({"symbol": f"B{index}", "message": "diğer"} for index in range(5))
    text = build_scan_summary(
        title="BIST",
        when=datetime(2026, 12, 5, 1, 42),
        budget=Decimal("50000"),
        signal_count=0,
        skipped_short=0,
        errors=[],
        warnings=warnings,
        scanned=10,
    )
    assert "5/10" not in text
    assert "- A0: aynı" in text
    assert "- B4: diğer" in text


def test_manual_run_is_labeled() -> None:
    text = build_scan_summary(
        title="Kripto",
        when=datetime(2026, 12, 6, 12, 0),
        budget=Decimal("50000"),
        signal_count=0,
        skipped_short=0,
        errors=[],
        manual=True,
    )
    assert "(elle çalıştırma)" in text


def test_summary_names_a_portfolio_inconsistency() -> None:
    text = build_scan_summary(
        title="BIST",
        when=datetime(2026, 12, 3, 18, 30),
        budget=Decimal("50000"),
        signal_count=0,
        skipped_short=0,
        errors=[],
        inconsistencies=["AHGAZ"],
    )
    assert portfolio_inconsistency_line(["AHGAZ"]) == "⚠️ Portföy tutarsızlığı: AHGAZ"
    assert "⚠️ Portföy tutarsızlığı: AHGAZ" in text


def test_long_message_is_split_on_the_telegram_limit() -> None:
    parts = split_message("satır\n" * 3000, limit=TELEGRAM_MAX_CHARS)
    assert len(parts) > 1
    assert all(len(part) <= TELEGRAM_MAX_CHARS for part in parts)
    assert "satır" in "".join(parts)


def test_symbol_mapping() -> None:
    assert to_storage_symbol("THYAO", "stock") == "THYAO.IS"
    assert to_storage_symbol("BTC", "crypto") == "BTC/TRY"
    assert to_storage_symbol("USDTRY", "commodity") == "USDTRY=X"
    assert to_storage_symbol("SI=F", "commodity") == "SI=F"
    assert to_storage_symbol("XAG_GRAM", "commodity") == "XAG_GRAM"
    assert to_storage_symbol("XU100", "stock") == "XU100.IS"


def test_asset_universe_counts() -> None:
    with assets_csv_path().open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    stocks = [row for row in rows if row["tür"] == "stock" and row["kod"] != "XU100"]
    assert len(stocks) == 100
    assert sum(row["endeks_bist100"] == "1" for row in stocks) == 100
    bist30 = [row for row in stocks if row["endeks_bist30"] == "1"]
    assert len(bist30) == 30
    assert {row["kod"] for row in rows if row["tür"] == "crypto"} == {
        "BTC",
        "ETH",
        "SOL",
        "AVAX",
        "XRP",
        "BNB",
        "ADA",
        "LINK",
        "DOT",
        "DOGE",
    }
    assert any(row["kod"] == "XAG_GRAM" and row["aktif"] == "1" for row in rows)


def test_flat_and_batched_yahoo_frames() -> None:
    index = pd.to_datetime(["2026-01-01", "2026-01-02"])
    flat = pd.DataFrame(
        {
            "Open": [1.0, 2.0],
            "High": [1.5, 2.5],
            "Low": [0.5, 1.5],
            "Close": [1.2, 2.2],
            "Volume": [10, 20],
        },
        index=index,
    )
    candles = candles_from_ohlcv_frame(flat)
    assert len(candles) == 2
    assert candles[1].close == Decimal("2.20000000")

    columns = pd.MultiIndex.from_product(
        [["THYAO.IS"], ["Open", "High", "Low", "Close", "Volume"]]
    )
    batched = pd.DataFrame(
        [[1.0, 1.5, 0.5, 1.2, 10], [2.0, 2.5, 1.5, 2.2, 20]],
        index=index,
        columns=columns,
    )
    extracted = candles_from_ohlcv_frame(extract_symbol_frame(batched, "THYAO.IS"))
    assert extracted[0].open == Decimal("1.00000000")

    flipped = pd.DataFrame(
        [[1.0, 1.5, 0.5, 1.2, 10]],
        index=index[:1],
        columns=pd.MultiIndex.from_product(
            [["Open", "High", "Low", "Close", "Volume"], ["GARAN.IS"]]
        ),
    )
    garan = candles_from_ohlcv_frame(extract_symbol_frame(flipped, "GARAN.IS"))
    assert garan[0].close == Decimal("1.20000000")
