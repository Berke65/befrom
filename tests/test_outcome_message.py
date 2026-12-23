"""Sonuç Özeti: ara ölçüm resmi sonuç gibi okunmasın; resmi sonuç metni aynen kalır.

Yalnız mesaj metni; hesap ve kayıt değişmez (build_outcome_message saf fonksiyon).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import pytest
from src.notify.telegram import OutcomeLine, build_outcome_message

WHEN = datetime(2026, 12, 18, 19, 0)

FINAL = OutcomeLine(
    symbol="ASELS.IS",
    asset_type="stock",
    horizon_days=20,
    return_pct=Decimal("4.20"),
    benchmark_return_pct=Decimal("1.10"),
    max_gain_pct=Decimal("6.00"),
    max_drawdown_pct=Decimal("-1.50"),
    is_success=True,
    is_final=True,
    exit_reason="horizon",
    exit_date=date(2026, 12, 18),
    net_pnl_try=Decimal("120"),
    deposit_return_pct=Decimal("1.90"),
    signal_id=5,
)
FINAL_STOP = OutcomeLine(
    symbol="BTC-USD",
    asset_type="crypto",
    horizon_days=10,
    return_pct=Decimal("-3.00"),
    benchmark_return_pct=None,
    max_gain_pct=Decimal("1.00"),
    max_drawdown_pct=Decimal("-4.00"),
    is_success=False,
    is_final=True,
    exit_reason="stop",
    exit_date=date(2026, 12, 17),
    signal_id=6,
)
INTERIM = OutcomeLine(
    symbol="THYAO.IS",
    asset_type="stock",
    horizon_days=10,
    return_pct=Decimal("2.00"),
    benchmark_return_pct=Decimal("1.00"),
    max_gain_pct=Decimal("3.00"),
    max_drawdown_pct=Decimal("-1.00"),
    is_success=True,
    signal_id=7,
)


def _message(*lines: OutcomeLine) -> str:
    return build_outcome_message(when=WHEN, lines=list(lines), errors=[])


def test_final_result_text_is_unchanged() -> None:
    # Beklenen metin değişiklikten ÖNCEKİ koddan alındı (3af714c'deki telegram.py).
    assert _message(FINAL, FINAL_STOP) == (
        "📈 Sonuç Özeti | 18.12.2026 19:00\n"
        "Komisyon dahil; giriş sinyalden sonraki mumun açılışı.\n"
        "\n"
        "ASELS | Resmi sonuç (20 işlem günü)\n"
        "Çıkış: vade, 18.12.2026\n"
        "Getiri: %4,20 | Kıyas: %1,10\n"
        "En yüksek: %6,00 | En düşük: -%1,50\n"
        "Alsaydın: +120 TL | Mevduat: %1,90\n"
        "Sonuç: Başarılı\n"
        "\n"
        "BTC-USD | Resmi sonuç (10 gün)\n"
        "Çıkış: stop, 17.12.2026\n"
        "Getiri: -%3,00 | Kıyas: yok\n"
        "En yüksek: %1,00 | En düşük: -%4,00\n"
        "Sonuç: Başarısız"
    )


def test_interim_line_says_it_is_not_an_official_result() -> None:
    text = _message(INTERIM)
    assert "THYAO | 10 işlem günü · ara ölçüm, resmi sonuç değil" in text
    assert "Şu an kıyasın üstünde" in text
    assert "Sonuç:" not in text
    assert "Başarılı" not in text and "Başarısız" not in text
    assert "Resmi sonuç" not in text


@pytest.mark.parametrize(
    ("net", "bench", "expected"),
    [
        ("2.00", "1.00", "Şu an kıyasın üstünde"),
        ("0.50", "1.00", "Şu an kıyasın altında"),
        ("1.00", "1.00", "Şu an kıyasın altında"),  # eşitlik: başarı tanımındaki '>' ile tutarlı
        ("2.00", None, "Şu an kıyas yok"),
        ("-2.00", "-5.00", "Şu an kıyasın üstünde; net getiri sıfırın altında"),
        ("-2.00", "1.00", "Şu an kıyasın altında; net getiri sıfırın altında"),
        ("-0.01", None, "Şu an kıyas yok; net getiri sıfırın altında"),
        ("0.00", "-1.00", "Şu an kıyasın üstünde"),  # sıfır eksi değil
    ],
)
def test_interim_verdict_line(net: str, bench: str | None, expected: str) -> None:
    line = replace(
        INTERIM,
        return_pct=Decimal(net),
        benchmark_return_pct=None if bench is None else Decimal(bench),
        is_success=False,
    )
    lines = _message(line).split("\n")
    assert lines[-1] == expected
    assert sum(1 for row in lines if row.startswith("Şu an")) == 1


def test_interim_verdict_ignores_is_success_and_final_uses_it() -> None:
    # is_success kayıttaki değerdir; ara satırda metni o değil kıyas karşılaştırması belirler.
    for flag in (True, False):
        assert _message(replace(INTERIM, is_success=flag)).endswith("Şu an kıyasın üstünde")
    assert _message(replace(FINAL, is_success=False)).endswith("Sonuç: Başarısız")


def test_interim_stop_exit_shows_the_exit_and_the_interim_note() -> None:
    line = replace(INTERIM, exit_reason="stop", exit_date=date(2026, 12, 16), return_pct=Decimal("-4"))
    text = _message(line)
    assert "Çıkış: stop, 16.12.2026" in text
    assert "ara ölçüm, resmi sonuç değil" in text
    assert text.endswith("Şu an kıyasın altında; net getiri sıfırın altında")


def test_interim_rows_are_still_hidden_when_the_stop_final_is_in_the_message() -> None:
    interim = replace(INTERIM, symbol="BTC-USD", asset_type="crypto", signal_id=6, exit_reason="stop")
    text = _message(interim, FINAL_STOP)
    assert "ara ölçüm" not in text
    assert text.count("BTC-USD |") == 1


def test_message_does_not_change_the_lines() -> None:
    lines = [INTERIM, FINAL]
    before = list(lines)
    build_outcome_message(when=WHEN, lines=lines, errors=[])
    assert lines == before
