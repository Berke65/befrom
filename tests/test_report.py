"""Haftalık karne metni. Saat ve veritabanı yok; tarihler sabit."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from src.config import TIMEZONE
from src.jobs.calendar import slot_from_schedule
from src.notify.report import (
    COMMISSION_NOTE,
    NO_RESULTS_TEXT,
    FinalRow,
    RandomRow,
    WeeklyData,
    build_weekly_report,
    matched_random,
    sample_line,
    week_window,
)

WEEK = (date(2026, 12, 14), date(2026, 12, 20))


def _final(signal_id: int, net: str, **overrides: object) -> FinalRow:
    values: dict = {
        "signal_id": signal_id,
        "symbol": "ALARK.IS",
        "asset_type": "stock",
        "decision_status": "skipped",
        "signal_date": date(2026, 11, 20),
        "exit_date": date(2026, 12, 1),
        "exit_reason": "horizon",
        "net_return_pct": Decimal(net),
        "benchmark_return_pct": Decimal("1"),
        "deposit_return_pct": None,
        "is_success": Decimal(net) > 1,
    }
    values.update(overrides)
    return FinalRow(**values)


def test_empty_results_view_is_exact() -> None:
    data = WeeklyData(week_decisions=["bought", "skipped", "pending", None, "expired"], open_count=7)
    text = build_weekly_report(data, *WEEK)
    assert text == "\n".join([
        "📒 Haftalık Karne | 14.12–20.12.2026",
        "Bu hafta",
        "Yeni sinyal: 5 · Aldın 1 · Almadın 1 · Süresi doldu 1 · Cevapsız 2",
        "Kesinleşen resmi sonuç: 0",
        "Açık takip: 7 sinyal",
        "",
        "Toplam",
        NO_RESULTS_TEXT,
        "",
        "Gerçek işlemlerin: henüz satış yok",
        COMMISSION_NOTE,
        "",
        "⚠️ Örneklem küçük (0/50 resmi sonuç); sonuçlar kanıt değil.",
        "⚠️ Yatırım tavsiyesi değildir.",
    ])
    assert "Rastgele" not in text and "Kıyas" not in text and "mevduat" not in text
    assert "(elle çalıştırma)" in build_weekly_report(data, *WEEK, manual=True).split("\n")[0]


def test_full_report_totals_coverage_and_choices() -> None:
    finals = [
        _final(1, "8.2", decision_status="bought", exit_date=date(2026, 12, 15), exit_reason="stop",
               deposit_return_pct=Decimal("0.9")),
        _final(2, "-6.1", symbol="BTC/USDT", asset_type="crypto", decision_status="bought_different",
               benchmark_return_pct=None, is_success=False),
        _final(3, "1.5", symbol="XAG_GRAM", asset_type="commodity", decision_status="expired",
               benchmark_return_pct=None, is_success=True),
        _final(4, "0.4", decision_status=None),
    ]
    data = WeeklyData(
        week_decisions=["bought"],
        finals=finals,
        open_count=2,
        realized_count=3,
        realized_pnl=Decimal("350"),
    )
    lines = build_weekly_report(data, *WEEK).split("\n")
    assert "Kesinleşen resmi sonuç: 1 (#1 ALARK stop %8,20)" in lines
    assert "Toplam (resmi sonuçlar, öneri lotuyla, komisyon dahil)" in lines
    assert (
        "Resmi sonuç: 4 · Başarılı 2 (%50,00) [başarı: net > 0 ve net > kıyas] "
        "(2 sonuçta kıyas yok, başarısız sayıldı)"
    ) in lines
    assert "Ortalama net: %1,00" in lines
    assert "Kıyas (aynı dönem, komisyonsuz; BIST 100 / BTC / Dolar): ort. %1,00 (2/4 sonuçta)" in lines
    assert "Net mevduat (stopaj sonrası, aynı dönem): ort. %0,90 (1/4 sonuçta)" in lines
    assert "Rastgele portföy (eşleşen): kapanan yok" in lines
    assert "En iyi: #1 ALARK %8,20 · En kötü: #2 BTC -%6,10" in lines
    assert "Sınıf: Hisse 2 (ort. %4,30) · Kripto 1 (ort. -%6,10) · Gümüş 1 (ort. %1,50)" in lines
    assert (
        "Aldıkların: 2 (ort. %1,05) · Almadıkların: 0 · Karar yok: 2 (ort. %0,95) · Tümü: 4 (ort. %1,00)"
    ) in lines
    assert "Gerçek işlemlerin: gerçekleşen K/Z +350 TL (3 satış)" in lines
    assert COMMISSION_NOTE in lines
    assert "⚠️ Örneklem küçük (4/50 resmi sonuç); sonuçlar kanıt değil." in lines


def test_missing_benchmark_note_only_when_some_are_missing() -> None:
    text = build_weekly_report(WeeklyData(finals=[_final(1, "2")]), *WEEK)
    assert "kıyas yok, başarısız sayıldı" not in text
    assert "(1/1 sonuçta)" in text
    nothing = build_weekly_report(
        WeeklyData(finals=[_final(1, "2", benchmark_return_pct=None, is_success=False)]), *WEEK
    )
    assert "Kıyas (aynı dönem, komisyonsuz; BIST 100 / BTC / Dolar): veri yok" in nothing
    assert "(1 sonuçta kıyas yok, başarısız sayıldı)" in nothing
    assert "Net mevduat (stopaj sonrası, aynı dönem): veri yok" in nothing


def test_random_is_matched_by_class_and_day_of_final_signals_only() -> None:
    finals = [_final(1, "2", signal_date=date(2026, 11, 20)),
              _final(2, "1", symbol="BTC/USDT", asset_type="crypto", signal_date=date(2026, 11, 21))]
    randoms = [
        RandomRow("stock", date(2026, 11, 20), Decimal("1")),
        RandomRow("stock", date(2026, 11, 20), Decimal("3")),
        RandomRow("crypto", date(2026, 11, 21), Decimal("-1")),
        RandomRow("stock", date(2026, 11, 21), Decimal("50")),   # gün tutuyor, sınıf tutmuyor
        RandomRow("crypto", date(2026, 11, 20), Decimal("50")),  # sınıf var, gün tutmuyor
        RandomRow("stock", date(2026, 11, 25), Decimal("50")),   # resmi sonucu olmayan gün
        RandomRow("stock", date(2026, 11, 20), None),            # mark yok
    ]
    assert matched_random(finals, randoms) == [Decimal("1"), Decimal("3"), Decimal("-1")]
    text = build_weekly_report(WeeklyData(finals=finals, random_closed=randoms), *WEEK)
    assert "Rastgele portföy (eşleşen, komisyon dahil): ort. %1,00 (3 kapanan)" in text


def test_closed_list_is_limited_to_five() -> None:
    finals = [_final(index, "1", exit_date=date(2026, 12, 14)) for index in range(1, 8)]
    text = build_weekly_report(WeeklyData(finals=finals), *WEEK)
    line = next(item for item in text.split("\n") if item.startswith("Kesinleşen"))
    assert line.startswith("Kesinleşen resmi sonuç: 7 (#1 ALARK vade %1,00")
    assert line.endswith("#5 ALARK vade %1,00 · +2)")
    assert "#6 ALARK" not in line


def test_sample_warning_below_fifty_and_never_a_rule_suggestion() -> None:
    assert sample_line(49) == "⚠️ Örneklem küçük (49/50 resmi sonuç); sonuçlar kanıt değil."
    assert sample_line(50) is None
    fifty = build_weekly_report(WeeklyData(finals=[_final(index, "1") for index in range(50)]), *WEEK)
    assert "Örneklem küçük" not in fifty
    assert COMMISSION_NOTE in fifty
    for text in (fifty, build_weekly_report(WeeklyData(), *WEEK)):
        assert "kural" not in text.lower()
        assert "öneri lotuyla" in text or "Toplam" in text


def test_week_window_and_backup_cron_slot() -> None:
    assert week_window(date(2026, 12, 27)) == (date(2026, 12, 21), date(2026, 12, 27))
    assert week_window(date(2026, 12, 21)) == (date(2026, 12, 21), date(2026, 12, 27))
    # GitHub yedek cron'u 17:00 UTC (20:00 TR) Worker'ın aynı slotunu üretir; gecikse de.
    late = datetime(2026, 12, 27, 20, 40, tzinfo=TIMEZONE)
    assert slot_from_schedule("0 17 * * 0", late) == "report 2026-12-27 20:00"
    monday = datetime(2026, 12, 28, 9, 0, tzinfo=TIMEZONE)
    assert slot_from_schedule("0 17 * * 0", monday) == "report 2026-12-27 20:00"
