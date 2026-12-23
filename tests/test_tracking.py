"""Takip bloğu ve "takip bitti" metinleri. Saat ve veritabanı yok; tarihler sabit."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from src.notify.tracking import (
    CLOSED_HEADER,
    REAL_LABEL,
    TRACKING_HEADER,
    ClosedRow,
    RealPosition,
    TrackingRow,
    build_closed_message,
    build_tracking_block,
    held_days,
    scale_note,
)


def _row(**overrides: object) -> TrackingRow:
    values: dict = {
        "signal_id": 12,
        "asset_id": 3,
        "symbol": "TUPRS.IS",
        "asset_type": "stock",
        "signal_date": date(2026, 12, 18),
        "signal_price": Decimal("200"),
        "suggested_quantity": Decimal("100"),
        "stop_price": Decimal("188"),
        "decision_status": "skipped",
        "shadow_status": "open",
        "entry_date": date(2026, 12, 21),
        "entry_price": Decimal("201.5"),
        "mark_date": date(2026, 12, 22),
        "mark_price": Decimal("205"),
        "net_return_pct": Decimal("1.3"),
        "net_pnl_try": Decimal("268"),
        "stop_distance_pct": Decimal("8.29"),
        "scale_factor": Decimal("1"),
        "last_raw_close": Decimal("205"),
        "last_raw_close_date": date(2026, 12, 22),
    }
    values.update(overrides)
    return TrackingRow(**values)


def _real(**overrides: object) -> RealPosition:
    values: dict = {
        "asset_id": 3,
        "quantity": Decimal("10"),
        "avg_cost": Decimal("199"),
        "last_close": Decimal("205"),
        "last_close_date": date(2026, 12, 22),
        "unrealized_pnl": Decimal("60"),
        "unrealized_pnl_pct": Decimal("3.02"),
    }
    values.update(overrides)
    return RealPosition(**values)


def _closed(**overrides: object) -> ClosedRow:
    values: dict = {
        "position_id": 7,
        "signal_id": 7,
        "symbol": "ALARK.IS",
        "asset_type": "stock",
        "decision_status": "skipped",
        "entry_date": date(2026, 12, 4),
        "exit_date": date(2026, 12, 23),
        "exit_reason": "stop",
        "net_return_pct": Decimal("-5.2"),
        "net_pnl_try": Decimal("-167"),
    }
    values.update(overrides)
    return ClosedRow(**values)


def test_open_row_shows_suggestion_entry_last_close_and_stop_distance() -> None:
    text = build_tracking_block([_row()], {})
    assert text.split("\n") == [
        TRACKING_HEADER,
        "",
        "#12 TUPRS · 18.12 · almadın",
        "Öneri 200,00 TL · Giriş 201,50 TL (21.12 açılışı) · Stop 188,00 TL",
        "Son 205,00 TL (22.12 kapanışı): %1,30 · alsaydın +268 TL (100 lot) · stopa %8,29",
    ]


def test_waiting_row_and_decision_labels() -> None:
    waiting = _row(signal_id=13, symbol="ASELS.IS", decision_status="pending", shadow_status="waiting_entry",
                   entry_date=None, entry_price=None, mark_date=None, mark_price=None,
                   net_return_pct=None, net_pnl_try=None, stop_distance_pct=None)
    text = build_tracking_block([waiting], {})
    assert "#13 ASELS · 18.12 · karar yok → giriş bekleniyor (sinyalden sonraki mumun açılışı)" in text
    assert "· karar yok" in build_tracking_block([_row(decision_status=None)], {})
    expired = build_tracking_block([_row(decision_status="expired")], {})
    assert "· süresi doldu" in expired and "karar yok" not in expired
    assert "· karar yok" in build_tracking_block([_row(decision_status="pending")], {})
    assert "· almadın" in build_tracking_block([_row(decision_status="skipped")], {})


def test_bought_says_oneriyle_and_adds_the_real_line_without_commission() -> None:
    text = build_tracking_block([_row(decision_status="bought")], {3: _real()})
    assert "#12 TUPRS · 18.12 · aldın" in text
    assert "öneriyle +268 TL (100 lot)" in text
    assert "alsaydın" not in text
    assert (
        f"{REAL_LABEL}: 10 lot, maliyet 199,00 TL → 205,00 TL (22.12): +60 TL (%3,02)" in text
    )
    assert "komisyonsuz" in REAL_LABEL
    different = build_tracking_block([_row(decision_status="bought_different")], {3: _real()})
    assert "öneriyle" in different and "· aldın" in different


def test_real_line_when_sold_or_unpriced() -> None:
    sold = build_tracking_block([_row(decision_status="bought")], {})
    assert "Senin: pozisyon yok (satılmış)" in sold
    unpriced = build_tracking_block(
        [_row(decision_status="bought")],
        {3: _real(last_close=None, last_close_date=None, unrealized_pnl=None, unrealized_pnl_pct=None)},
    )
    assert f"{REAL_LABEL}: 10 lot, maliyet 199,00 TL, son fiyat yok" in unpriced
    assert REAL_LABEL not in build_tracking_block([_row()], {3: _real()})


def test_scaled_row_keeps_shadow_in_suggestion_scale_and_real_line_in_real_scale() -> None:
    # Yahoo geçmişi ×0,979 ölçekledi: gölge 205 (öneri ölçeği), gerçek kapanış 200,70.
    row = _row(decision_status="bought", scale_factor=Decimal("0.979"),
               last_raw_close=Decimal("200.70"), last_raw_close_date=date(2026, 12, 22))
    real = _real(last_close=Decimal("200.70"), unrealized_pnl=Decimal("17"), unrealized_pnl_pct=Decimal("0.85"))
    lines = build_tracking_block([row], {3: real}).split("\n")
    shadow_line = next(line for line in lines if line.startswith("Son "))
    real_line = next(line for line in lines if line.startswith(REAL_LABEL))
    assert shadow_line.startswith("Son 205,00 TL (22.12 kapanışı)")
    assert "200,70" not in shadow_line
    assert "→ 200,70 TL (22.12): +17 TL (%0,85)" in real_line
    assert "205,00" not in real_line
    # Worker menu.ts scaleNote ile birebir aynı metin.
    assert lines[-1] == (
        "Not: fiyat geçmişi ×0,979 düzeltildi (temettü/bölünme); rakamlar öneri ölçeğinde, "
        "son gerçek kapanış 200,70 TL (22.12)."
    )
    assert scale_note(_row()) is None
    assert scale_note(_row(scale_factor=None)) is None
    assert scale_note(_row(scale_factor=Decimal("0.5"), last_raw_close=None)) == (
        "Not: fiyat geçmişi ×0,500 düzeltildi (temettü/bölünme); rakamlar öneri ölçeğinde."
    )


def test_limit_ten_newest_first_and_empty() -> None:
    rows = [_row(signal_id=100 - index) for index in range(12)]
    text = build_tracking_block(rows, {})
    assert text.count("· almadın") == 10
    assert "#100 TUPRS" in text and "#91 TUPRS" in text and "#90 TUPRS" not in text
    assert text.endswith("ve 2 sinyal daha")
    assert build_tracking_block([], {}) == ""


def test_closed_message_reasons_days_and_words() -> None:
    text = build_closed_message([
        _closed(),
        _closed(position_id=8, signal_id=8, exit_reason="gap", decision_status="bought",
                net_return_pct=Decimal("-7"), net_pnl_try=Decimal("-210")),
        _closed(position_id=9, signal_id=9, symbol="BTC/USDT", asset_type="crypto",
                decision_status="bought_different", entry_date=date(2026, 11, 20),
                exit_date=date(2026, 12, 19), exit_reason="horizon",
                net_return_pct=Decimal("3.1"), net_pnl_try=Decimal("120")),
    ])
    assert text.split("\n") == [
        CLOSED_HEADER,
        "#7 ALARK: stop (23.12), 14 işlem gününde -%5,20, alsaydın -167 TL · almadın",
        "#8 ALARK: stop (boşlukla açılış) (23.12), 14 işlem gününde -%7,00, öneriyle -210 TL · aldın",
        "#9 BTC: vade doldu (19.12), 30 günde %3,10, öneriyle +120 TL · aldın",
    ]
    assert build_closed_message([]) == ""
    # Mum sayısı biliniyorsa takvim yerine o kullanılır (gümüşte tatil mumu).
    assert "15 işlem gününde" in build_closed_message([_closed(asset_type="commodity", held=15)])
    # Kriptoda her zaman takvim günü.
    crypto = _closed(asset_type="crypto", symbol="BTC/USDT", held=3,
                     entry_date=date(2026, 11, 20), exit_date=date(2026, 12, 19))
    assert "30 günde" in build_closed_message([crypto])


def test_held_days_skip_weekends_and_holidays() -> None:
    # 04.12 cuma → 23.12 çarşamba: 14 seans (hafta sonları sayılmaz).
    assert held_days("stock", date(2026, 12, 4), date(2026, 12, 23)) == 14
    # 28.10 → 30.10: 29.10 Cumhuriyet Bayramı, 2 seans.
    assert held_days("commodity", date(2026, 10, 28), date(2026, 10, 30)) == 2
    assert held_days("crypto", date(2026, 11, 20), date(2026, 12, 19)) == 30


def test_closed_line_says_expired_apart_from_unanswered() -> None:
    expired = build_closed_message([_closed(decision_status="expired")])
    assert expired.endswith("· süresi doldu") and "alsaydın" in expired
    assert build_closed_message([_closed(decision_status="pending")]).endswith("· karar yok")
    assert build_closed_message([_closed(decision_status=None)]).endswith("· karar yok")
