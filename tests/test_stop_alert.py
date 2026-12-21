"""Gerçek pozisyon stop uyarısı (d dilimi). Tarihler sabit; gerçek saat okunmaz."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

from src.notify.stop_alert import (
    REASON_FIRST,
    REASON_SESSIONS,
    REASON_STEP,
    AlertCandle,
    LastAlert,
    LinkedStop,
    StopCandidate,
    build_no_stop_message,
    build_stop_message,
    decide_alert,
    effective_stop,
    sessions_since,
    stop_keyboard,
)

D = Decimal


def _candle(day: date, low: str, open_: str | None = None) -> AlertCandle:
    return AlertCandle(day=day, open=D(open_ or "45"), low=D(low))


def _candidate(**overrides) -> StopCandidate:
    base = StopCandidate(
        asset_id=3,
        symbol="ALARK.IS",
        asset_type="stock",
        quantity=D("15"),
        avg_cost=D("44"),
        last_close=D("40.05"),
        last_close_date=date(2026, 12, 21),
        unrealized_pnl=D("-59.25"),
        unrealized_pnl_pct=D("-8.98"),
        episode_tx_id=100,
        episode_start=date(2026, 10, 1),
        stops=(LinkedStop(signal_id=12, suggested_stop=D("41.20"), scale_factor=None),),
        candles=(_candle(date(2026, 12, 21), "39.80", "42"),),
        last_alert=None,
    )
    return replace(base, **overrides)


def _last(alert_date: date, low: str, candle_date: date | None = None, snoozed: date | None = None) -> LastAlert:
    return LastAlert(
        alert_id=1, alert_date=alert_date, candle_date=candle_date or alert_date, low=D(low), snoozed_on=snoozed
    )


# --- Etkin stop ve ölçek ------------------------------------------------------------


def test_effective_stop_is_the_highest_in_real_scale() -> None:
    stops = (
        LinkedStop(signal_id=7, suggested_stop=D("41.50"), scale_factor=D("0.95")),  # gerçek 39,425
        LinkedStop(signal_id=12, suggested_stop=D("42.08"), scale_factor=D("0.979")),  # gerçek 41,196
        LinkedStop(signal_id=9, suggested_stop=D("40.00"), scale_factor=None),  # gerçek 40
    )
    chosen = effective_stop(stops)
    assert chosen is not None and chosen.signal_id == 12
    assert chosen.real_stop == D("42.08") * D("0.979")
    assert effective_stop(()) is None


def test_suggestion_scale_stop_is_converted_to_the_real_scale_before_comparing() -> None:
    today = date(2026, 12, 21)
    candles = (_candle(today, "41.00"),)
    # Öneri stopu 42,08 × 0,979 = 41,196 → gerçek low 41,00 stopun altında: tetik.
    hit = _candidate(
        stops=(LinkedStop(signal_id=12, suggested_stop=D("42.08"), scale_factor=D("0.979")),), candles=candles
    )
    assert decide_alert(hit, today).send
    # 42,08 × 0,97 = 40,8176 → 41,00 stopun üstünde: ölçek uygulanmasa (42,08) sahte tetik olurdu.
    miss = _candidate(
        stops=(LinkedStop(signal_id=12, suggested_stop=D("42.08"), scale_factor=D("0.97")),), candles=candles
    )
    assert not decide_alert(miss, today).send
    # Ölçek henüz yok (NULL) → 1.
    unscaled = _candidate(stops=(LinkedStop(signal_id=12, suggested_stop=D("41.00"), scale_factor=None),), candles=candles)
    assert decide_alert(unscaled, today).send


# --- Tekrar kuralı ------------------------------------------------------------------


def test_first_alert_then_none_the_same_day() -> None:
    today = date(2026, 12, 21)
    first = decide_alert(_candidate(), today)
    assert first.send and first.reason == REASON_FIRST
    assert first.candle == _candle(today, "39.80", "42")
    again = _candidate(last_alert=_last(today, "39.80", candle_date=date(2026, 12, 18)))
    assert not decide_alert(again, today).send


def test_no_alert_when_low_stays_above_the_stop() -> None:
    today = date(2026, 12, 21)
    assert not decide_alert(_candidate(candles=(_candle(today, "41.21"),)), today).send


def test_three_percent_step_is_inclusive_and_measured_from_the_last_alert_low() -> None:
    today = date(2026, 12, 21)
    last = _last(date(2026, 12, 18), "40.00")
    exactly = _candidate(candles=(_candle(today, "38.80"),), last_alert=last)  # 40 × 0,97
    decision = decide_alert(exactly, today)
    assert decision.send and decision.reason == REASON_STEP
    above = _candidate(candles=(_candle(today, "38.81"),), last_alert=last)
    assert not decide_alert(above, today).send


def test_snooze_lasts_five_sessions_skipping_weekend_and_holiday() -> None:
    # 23.10.2026 cuma uyarı + Tutuyorum; 26, 27, 28 (arife, seans), 29 (tatil), 30 → 4 seans.
    last = _last(date(2026, 10, 23), "40.00", snoozed=date(2026, 10, 23))
    assert sessions_since("stock", date(2026, 10, 23), date(2026, 10, 30)) == 4
    muted = _candidate(candles=(_candle(date(2026, 10, 30), "39.50"),), last_alert=last)
    decision = decide_alert(muted, date(2026, 10, 30))
    assert not decision.send and decision.snoozed
    # 02.11 pazartesi 5. seans: susturma biter, hâlâ stopun altında → tekrar.
    later = _candidate(candles=(_candle(date(2026, 11, 2), "39.50"),), last_alert=last)
    decision = decide_alert(later, date(2026, 11, 2))
    assert decision.send and decision.reason == REASON_SESSIONS


def test_three_percent_step_pierces_the_snooze() -> None:
    last = _last(date(2026, 10, 23), "40.00", snoozed=date(2026, 10, 23))
    deeper = _candidate(candles=(_candle(date(2026, 10, 27), "38.50"),), last_alert=last)
    decision = decide_alert(deeper, date(2026, 10, 27))
    assert decision.send and decision.reason == REASON_STEP


def test_unsnoozed_repeat_waits_five_sessions() -> None:
    last = _last(date(2026, 12, 14), "40.00")
    candles = (_candle(date(2026, 12, 18), "39.90"),)
    assert not decide_alert(_candidate(candles=candles, last_alert=last), date(2026, 12, 18)).send
    candles = (_candle(date(2026, 12, 21), "39.90"),)
    decision = decide_alert(_candidate(candles=candles, last_alert=last), date(2026, 12, 21))
    assert decision.send and decision.reason == REASON_SESSIONS


def test_crypto_counts_calendar_days() -> None:
    crypto = dict(symbol="BTC/TRY", asset_type="crypto", quantity=D("0.01"))
    last = _last(date(2026, 12, 1), "40.00")
    early = _candidate(candles=(_candle(date(2026, 12, 5), "39.90"),), last_alert=last, **crypto)
    assert not decide_alert(early, date(2026, 12, 5)).send
    due = _candidate(candles=(_candle(date(2026, 12, 6), "39.90"),), last_alert=last, **crypto)
    assert decide_alert(due, date(2026, 12, 6)).reason == REASON_SESSIONS


# --- Kaçan mum ve aynı mum ---------------------------------------------------------


def test_missed_candle_yesterday_breach_alerts_even_after_recovery_today() -> None:
    today = date(2026, 12, 21)
    candles = (_candle(date(2026, 12, 18), "39.80", "40.10"), _candle(today, "42.00", "42.50"))
    candidate = _candidate(candles=candles)
    decision = decide_alert(candidate, today)
    assert decision.send and decision.candle is not None and decision.candle.day == date(2026, 12, 18)
    text = build_stop_message(candidate, decision)
    assert "18.12'de en düşük 39,80 TL ≤ stop 41,20 TL (#12 sinyalinin stopu) (tarama kaçmış olabilir)" in text
    assert "Açılış 40,10 TL stopun altında (gap)" in text


def test_window_reaches_back_five_sessions_at_most_and_not_before_the_episode() -> None:
    today = date(2026, 12, 21)
    old = _candidate(candles=(_candle(date(2026, 12, 14), "39.00"), _candle(today, "42")))
    assert sessions_since("stock", date(2026, 12, 14), today) == 5
    assert not decide_alert(old, today).send
    inside = _candidate(candles=(_candle(date(2026, 12, 15), "39.00"), _candle(today, "42")))
    assert decide_alert(inside, today).send
    before_buy = _candidate(
        episode_start=date(2026, 12, 18), candles=(_candle(date(2026, 12, 17), "39.00"), _candle(today, "42"))
    )
    assert not decide_alert(before_buy, today).send


def test_same_candle_is_not_alerted_twice_across_days() -> None:
    # Kripto 20.12 21:00'te 20.12 mumuyla uyarıldı; 21.12 09:00'da yeni mum yok.
    crypto = dict(symbol="BTC/TRY", asset_type="crypto", quantity=D("0.01"))
    candles = (_candle(date(2026, 12, 20), "39.00"),)
    last = _last(date(2026, 12, 20), "39.00", candle_date=date(2026, 12, 20))
    assert not decide_alert(_candidate(candles=candles, last_alert=last, **crypto), date(2026, 12, 21)).send


def test_window_starts_after_the_last_alert_candle() -> None:
    today = date(2026, 12, 21)
    last = _last(date(2026, 12, 14), "40.00", candle_date=date(2026, 12, 15))
    # 15.12 mumu (38,00) zaten uyarıldı; pencere 16.12'den başlar, oradaki en düşük 39,90.
    candles = (_candle(date(2026, 12, 15), "38.00"), _candle(date(2026, 12, 21), "39.90"))
    decision = decide_alert(_candidate(candles=candles, last_alert=last), today)
    assert decision.reason == REASON_SESSIONS and decision.candle.low == D("39.90")


# --- Mesaj --------------------------------------------------------------------------


def test_message_lines_buttons_and_scale_note_only_when_not_one() -> None:
    today = date(2026, 12, 21)
    candidate = _candidate()
    decision = decide_alert(candidate, today)
    text = build_stop_message(candidate, decision)
    assert text.splitlines() == [
        "🛑 Stop uyarısı: ALARK",
        "21.12'de en düşük 39,80 TL ≤ stop 41,20 TL (#12 sinyalinin stopu)",
        "Elde 15 lot · ort. maliyet 44,00 TL · son kapanış 40,05 TL (21.12) · K/Z -59,25 TL (-%8,98)",
        "Gerçek fiyat, komisyonsuz. Satış kararı senin; yatırım tavsiyesi değildir.",
    ]
    scaled = _candidate(stops=(LinkedStop(signal_id=12, suggested_stop=D("42.08"), scale_factor=D("0.979")),))
    scaled_text = build_stop_message(scaled, decide_alert(scaled, today))
    assert "stop 41,20 TL (#12 sinyalinin stopu; öneri ölçeğinde 42,08 TL, ×0,979)" in scaled_text
    assert stop_keyboard(3, 55) == {
        "inline_keyboard": [[
            {"text": "Sattım", "callback_data": "s:3"},
            {"text": "Tutuyorum (5 seans sustur)", "callback_data": "h:55"},
        ]]
    }


def test_repeat_headers_and_no_stop_message() -> None:
    today = date(2026, 12, 21)
    step = _candidate(candles=(_candle(today, "38.00"),), last_alert=_last(date(2026, 12, 18), "40"))
    assert build_stop_message(step, decide_alert(step, today)).startswith(
        "🛑 Stop uyarısı (tekrar: %3 daha düşük): ALARK"
    )
    assert build_no_stop_message(_candidate(symbol="ASELS.IS", stops=())) == (
        "ℹ️ ASELS için stop yok (elle alım, sinyale bağlı değil); stop uyarısı gelmeyecek."
    )
