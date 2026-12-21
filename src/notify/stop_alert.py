"""Gerçek pozisyon stop uyarısı (d dilimi). Saf: saat okumaz, veritabanına dokunmaz.

Yalnız GERÇEKTEN tutulan pozisyonlar (v_positions); gölge ve rastgele defterlere
dokunulmaz. Fiyatlar gerçek ölçektedir (price_history). Sinyalin stopu öneri
ölçeğindedir; gerçek ölçeğe o sinyalin gölge satırındaki scale_factor ile
çevrilir (scale = bugünkü kapanış / çapa; NULL → 1).

Pozisyon dönemi: lot en son sıfıra indikten sonraki işlemler. Önceki dönemin
uyarıları sayılmaz (yeniden alım = temiz sayfa).

Etkin stop: dönemdeki sinyale bağlı alımların stoplarından (gerçek ölçekte)
EN YÜKSEĞİ. Hiç bağlı alım yoksa uyarı yok, dönem başına bir kez "stop yok".

Kırılım penceresi: dönemin son uyarısının mumundan (yoksa dönem başından)
SONRAKİ mumlar, en fazla son 5 seans (kriptoda 5 takvim günü). Tetik: penceredeki
en düşük low ≤ etkin stop.

Tekrar kuralı (decide_alert): aynı TR gününde ve aynı mum için en fazla bir
uyarı; sonra yeniden uyarı ancak en düşük low ≤ son uyarının low'u × 0,97
(basamak, "Tutuyorum" susturmasını deler) ya da son uyarıdan bu yana 5 seans
geçtiyse (susturma da 5 seans).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from src.evaluation.outcomes import uses_calendar_days
from src.evaluation.scale import factor_text
from src.notify.telegram import display_name, fmt_pct, fmt_price, fmt_quantity
from src.notify.tracking import signed_try
from src.validation.calendar import is_session_day

REPEAT_SESSIONS = 5
LOOKBACK_SESSIONS = 5
STEP = Decimal("0.97")

REASON_FIRST = "first"
REASON_STEP = "step"
REASON_SESSIONS = "sessions"


@dataclass(frozen=True)
class LinkedStop:
    """Dönemdeki sinyale bağlı bir alımın stopu (öneri ölçeğinde) ve ölçeği."""

    signal_id: int
    suggested_stop: Decimal
    scale_factor: Decimal | None

    @property
    def factor(self) -> Decimal:
        return Decimal(1) if self.scale_factor is None else Decimal(self.scale_factor)

    @property
    def real_stop(self) -> Decimal:
        return Decimal(self.suggested_stop) * self.factor


@dataclass(frozen=True)
class AlertCandle:
    day: date
    open: Decimal
    low: Decimal


@dataclass(frozen=True)
class LastAlert:
    """Dönemin son 'stop' uyarısı."""

    alert_id: int
    alert_date: date
    candle_date: date
    low: Decimal
    snoozed_on: date | None


@dataclass(frozen=True)
class StopCandidate:
    asset_id: int
    symbol: str
    asset_type: str
    quantity: Decimal
    avg_cost: Decimal
    last_close: Decimal | None
    last_close_date: date | None
    unrealized_pnl: Decimal | None
    unrealized_pnl_pct: Decimal | None
    episode_tx_id: int
    episode_start: date
    stops: tuple[LinkedStop, ...]
    # Dönem başından itibaren mumlar (gerçek ölçek), tarih sırasıyla.
    candles: tuple[AlertCandle, ...]
    last_alert: LastAlert | None
    no_stop_noticed: bool = False


@dataclass(frozen=True)
class AlertDecision:
    send: bool
    reason: str | None = None
    candle: AlertCandle | None = None
    stop: LinkedStop | None = None
    snoozed: bool = False


def effective_stop(stops: tuple[LinkedStop, ...] | list[LinkedStop]) -> LinkedStop | None:
    """Gerçek ölçekte en yüksek stop; eşitlikte en yeni sinyal."""
    if not stops:
        return None
    return max(stops, key=lambda item: (item.real_stop, item.signal_id))


def sessions_since(asset_type: str, start: date, today: date) -> int:
    """start'tan sonra today dahil geçen seans (kripto: takvim günü)."""
    if today <= start:
        return 0
    if uses_calendar_days(asset_type):
        return (today - start).days
    count = 0
    day = start
    while day < today:
        day += timedelta(days=1)
        if is_session_day(day):
            count += 1
    return count


def in_lookback(asset_type: str, day: date, today: date) -> bool:
    """Mum son 5 seansın (kripto 5 günün) içinde mi (today dahil)."""
    return sessions_since(asset_type, day, today) < LOOKBACK_SESSIONS


def breach_window(candidate: StopCandidate, today: date) -> list[AlertCandle]:
    after = candidate.last_alert.candle_date if candidate.last_alert is not None else None
    return [
        candle
        for candle in candidate.candles
        if candle.day >= candidate.episode_start
        and (after is None or candle.day > after)
        and candle.day <= today
        and in_lookback(candidate.asset_type, candle.day, today)
    ]


def decide_alert(candidate: StopCandidate, today: date) -> AlertDecision:
    stop = effective_stop(candidate.stops)
    if stop is None:
        return AlertDecision(send=False)
    window = breach_window(candidate, today)
    if not window:
        return AlertDecision(send=False, stop=stop)
    # En düşük low; eşitlikte en yeni mum.
    lowest = min(window, key=lambda candle: (candle.low, -candle.day.toordinal()))
    if lowest.low > stop.real_stop:
        return AlertDecision(send=False, stop=stop)
    last = candidate.last_alert
    if last is not None and last.alert_date >= today:
        return AlertDecision(send=False, stop=stop)
    if last is None:
        return AlertDecision(send=True, reason=REASON_FIRST, candle=lowest, stop=stop)
    if lowest.low <= Decimal(last.low) * STEP:
        return AlertDecision(send=True, reason=REASON_STEP, candle=lowest, stop=stop)
    kind = candidate.asset_type
    if last.snoozed_on is not None and sessions_since(kind, last.snoozed_on, today) < REPEAT_SESSIONS:
        return AlertDecision(send=False, stop=stop, snoozed=True)
    if sessions_since(kind, last.alert_date, today) >= REPEAT_SESSIONS:
        return AlertDecision(send=True, reason=REASON_SESSIONS, candle=lowest, stop=stop)
    return AlertDecision(send=False, stop=stop)


def _day(value: date) -> str:
    return value.strftime("%d.%m")


def _header(name: str, reason: str | None) -> str:
    if reason == REASON_STEP:
        return f"🛑 Stop uyarısı (tekrar: %3 daha düşük): {name}"
    if reason == REASON_SESSIONS:
        return f"🛑 Stop uyarısı (tekrar: 5 seans geçti): {name}"
    return f"🛑 Stop uyarısı: {name}"


def build_stop_message(candidate: StopCandidate, decision: AlertDecision) -> str:
    assert decision.candle is not None and decision.stop is not None
    kind = candidate.asset_type
    candle = decision.candle
    stop = decision.stop
    name = display_name(candidate.symbol, kind)
    latest = max((item.day for item in candidate.candles), default=candle.day)
    stop_text = f"stop {fmt_price(stop.real_stop, kind)} (#{stop.signal_id} sinyalinin stopu"
    if stop.factor != 1:
        stop_text += f"; öneri ölçeğinde {fmt_price(Decimal(stop.suggested_stop), kind)}, {factor_text(stop.factor)}"
    stop_text += ")"
    breach = f"{_day(candle.day)}'de en düşük {fmt_price(candle.low, kind)} ≤ {stop_text}"
    if candle.day != latest:
        breach += " (tarama kaçmış olabilir)"
    lines = [_header(name, decision.reason), breach]
    if candle.open < stop.real_stop:
        lines.append(f"Açılış {fmt_price(candle.open, kind)} stopun altında (gap)")
    held = (
        f"Elde {fmt_quantity(candidate.quantity, kind, candidate.symbol)} · "
        f"ort. maliyet {fmt_price(candidate.avg_cost, kind)}"
    )
    if candidate.last_close is not None and candidate.last_close_date is not None:
        held += f" · son kapanış {fmt_price(candidate.last_close, kind)} ({_day(candidate.last_close_date)})"
    if candidate.unrealized_pnl is not None and candidate.unrealized_pnl_pct is not None:
        held += f" · K/Z {signed_try(candidate.unrealized_pnl)} ({fmt_pct(candidate.unrealized_pnl_pct)})"
    lines.append(held)
    lines.append("Gerçek fiyat, komisyonsuz. Satış kararı senin; yatırım tavsiyesi değildir.")
    return "\n".join(lines)


def stop_keyboard(asset_id: int, alert_id: int) -> dict:
    return {
        "inline_keyboard": [[
            {"text": "Sattım", "callback_data": f"s:{asset_id}"},
            {"text": "Tutuyorum (5 seans sustur)", "callback_data": f"h:{alert_id}"},
        ]]
    }


def build_no_stop_message(candidate: StopCandidate) -> str:
    name = display_name(candidate.symbol, candidate.asset_type)
    return f"ℹ️ {name} için stop yok (elle alım, sinyale bağlı değil); stop uyarısı gelmeyecek."


def stop_note(label: str, candidates: int, linked: int, no_stop: int, alerts: int, snoozed: int) -> str:
    return (
        f"stop kontrolü ({label}): {candidates} gerçek pozisyon, {linked} bağlı stop, "
        f"{no_stop} stopsuz, {alerts} uyarı, {snoozed} susturulmuş"
    )
