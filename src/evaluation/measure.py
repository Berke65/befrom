"""TEK ÖLÇÜM TANIMI. Bütün getiri hesapları bu modülden geçer.

Giriş: sinyal mumundan sonraki ilk mumun AÇILIŞI (signal.price giriş değildir).
Çıkış, mum mum ilerlerken ilk tutan kural:
  1. açılış stopun altındaysa (gap): o mumun açılışı
  2. low stopa değdiyse (low <= stop): stop fiyatı
  3. ufuk mumunda: ufuk mumunun kapanışı
Ufuk: hisse ve gümüşte sinyalden sonraki N. mum (işlem günü), kriptoda sinyal
gününden N takvim günü sonraki mum.

Komisyon tek yön oranla (c) iki kez düşülür:
  giriş maliyeti = giriş × (1 + c), çıkış geliri = çıkış × (1 − c).
Kıyas komisyonsuzdur: kıyas varlığının giriş günündeki açılışından (o gün mum
yoksa önceki kapanıştan) çıkış günündeki kapanışına.
Başarı: net getiri > 0 VE net getiri > kıyas getirisi.
Mevduat: giriş ile çıkış arasındaki takvim günleri, stopaj sonrası günlük
bileşik; başarıya girmez, karne ve Faz 3 için saklanır.

RESMİ SONUÇ (is_final): gölge vadesi. Hisse ve gümüşte 20 işlem günü, kriptoda
30 takvim günü satırı; öncesinde stop/gap olduysa bu satır o çıkışı taşır.
Sinyal başına tek resmi satır vardır ve gölge portföyün (shadow.advance)
sonucuyla birebir aynıdır. ROADMAP'teki "50-100 sonuç" kuralı, karne ve
Faz 3 sayımları YALNIZ is_final=true satırları sayar. 5/10 (kripto 7/14)
satırları ara bilgidir.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from src.config import DEFAULT_FEE_RATES, MEASURE_VERSION
from src.data.evds import daily_factor
from src.data.types import Candle
from src.evaluation.outcomes import horizons_for, uses_calendar_days

_ONE = Decimal("1")
DEPOSIT_RATE_MAX_AGE_DAYS = 21
"""Mevduat hesabında taşınan haftalık oran, ilgili günden en fazla bu kadar takvim
günü eski olabilir; daha eskiyse sonuç NULL (eski oranla dolu görünmesin)."""
_HUNDRED = Decimal("100")


def pct4(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def money2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def rate6(value: Decimal) -> Decimal:
    return Decimal(value).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


def final_horizon(asset_type: str) -> int:
    return max(horizons_for(asset_type))


def fee_rate_for(repo, asset_type: str) -> Decimal:
    """settings tablosundaki tek yön oran; satır yoksa varsayılan."""
    raw = repo.get_setting(f"fee_rate_{asset_type}")
    if raw is None or not str(raw).strip():
        return rate6(DEFAULT_FEE_RATES[asset_type])
    return rate6(Decimal(str(raw).strip()))


def forward_candles(candles: list[Candle], signal_date: date) -> list[Candle]:
    return sorted(
        (candle for candle in candles if candle.date > signal_date),
        key=lambda candle: candle.date,
    )


@dataclass(frozen=True)
class HorizonBound:
    end: Candle | None
    """Ufuk mumu. Yoksa ufuk henüz gelmedi (ya da kriptoda o günün mumu eksik)."""
    limit: date | None
    """Bu tarihten sonraki mumlar yürüyüşe girmez (kriptoda hedef gün)."""


def horizon_bound(
    asset_type: str, signal_date: date, candles: list[Candle], horizon: int
) -> HorizonBound:
    forward = forward_candles(candles, signal_date)
    if uses_calendar_days(asset_type):
        target = signal_date + timedelta(days=horizon)
        end = next((candle for candle in forward if candle.date == target), None)
        return HorizonBound(end=end, limit=target)
    if len(forward) < horizon:
        return HorizonBound(end=None, limit=None)
    end = forward[horizon - 1]
    return HorizonBound(end=end, limit=end.date)


@dataclass(frozen=True)
class Walk:
    entry: Candle | None
    exit_date: date | None
    exit_price: Decimal | None
    exit_reason: str | None
    held: tuple[Candle, ...]
    """Girişten çıkışa (ya da eldeki son muma) kadar tutulan mumlar."""


def walk(candles: list[Candle], signal_date: date, stop: Decimal, bound: HorizonBound) -> Walk:
    forward = forward_candles(candles, signal_date)
    if not forward:
        return Walk(None, None, None, None, ())
    held: list[Candle] = []
    for candle in forward:
        if bound.limit is not None and candle.date > bound.limit:
            break
        held.append(candle)
        if candle.open < stop:
            return Walk(forward[0], candle.date, candle.open, "gap", tuple(held))
        if candle.low <= stop:
            return Walk(forward[0], candle.date, stop, "stop", tuple(held))
        if bound.end is not None and candle.date == bound.end.date:
            return Walk(forward[0], candle.date, candle.close, "horizon", tuple(held))
    return Walk(forward[0], None, None, None, tuple(held))


def gross_return_pct(entry: Decimal, exit_price: Decimal) -> Decimal:
    return (exit_price / entry - _ONE) * _HUNDRED


def net_return_pct(entry: Decimal, exit_price: Decimal, fee: Decimal) -> Decimal:
    return (exit_price * (_ONE - fee) / (entry * (_ONE + fee)) - _ONE) * _HUNDRED


def net_pnl_try(quantity: Decimal, entry: Decimal, exit_price: Decimal, fee: Decimal) -> Decimal:
    return quantity * (exit_price * (_ONE - fee) - entry * (_ONE + fee))


def benchmark_return_pct(
    benchmark: list[Candle], entry_date: date, exit_date: date
) -> Decimal | None:
    """Komisyonsuz. Giriş günü açılışı (yoksa önceki kapanış) → çıkış günü kapanışı."""
    ordered = sorted(benchmark, key=lambda candle: candle.date)
    same_day = next((candle for candle in ordered if candle.date == entry_date), None)
    if same_day is not None:
        start = same_day.open
    else:
        prior = [candle.close for candle in ordered if candle.date < entry_date]
        start = prior[-1] if prior else None
    closes = [candle.close for candle in ordered if candle.date <= exit_date]
    end = closes[-1] if closes else None
    if start is None or end is None or start <= 0:
        return None
    return gross_return_pct(start, end)


def _fresh_rate(ordered: list[tuple[date, Decimal]], day: date) -> Decimal | None:
    """day'e kadarki son gözlem; DEPOSIT_RATE_MAX_AGE_DAYS'ten eskiyse None.

    evds.carried_rate'in yaşsız davranışına dokunulmaz; sınır yalnız mevduattadır.
    """
    found: tuple[date, Decimal] | None = None
    for observed, rate in ordered:
        if observed > day:
            break
        found = (observed, rate)
    if found is None or (day - found[0]).days > DEPOSIT_RATE_MAX_AGE_DAYS:
        return None
    return found[1]


def deposit_return_pct(
    rates: list[tuple[date, Decimal]],
    withholding: Decimal,
    start: date,
    end: date,
) -> Decimal | None:
    """Giriş-çıkış arası net mevduat. Her takvim günü o güne taşınan haftalık oranla
    (evds.daily_factor, stopaj sonrası) bileşiklenir. Bir günün oranı yoksa ya da
    taşınan oran DEPOSIT_RATE_MAX_AGE_DAYS'ten eskiyse None."""
    days = (end - start).days
    if days <= 0:
        return Decimal("0")
    if not rates:
        return None
    ordered = sorted(rates, key=lambda item: item[0])
    factor = _ONE
    cache: dict[Decimal, Decimal] = {}
    for offset in range(days):
        rate = _fresh_rate(ordered, start + timedelta(days=offset))
        if rate is None:
            return None
        if rate not in cache:
            cache[rate] = daily_factor(rate, withholding)
        factor *= _ONE + cache[rate]
    return (factor - _ONE) * _HUNDRED


@dataclass(frozen=True)
class HorizonResult:
    horizon_days: int
    is_final: bool
    entry_date: date
    entry_price: Decimal
    exit_date: date
    exit_price: Decimal
    exit_reason: str
    gross_return_pct: Decimal
    net_return_pct: Decimal
    net_pnl_try: Decimal
    max_gain_pct: Decimal
    max_drawdown_pct: Decimal
    benchmark_return_pct: Decimal | None
    deposit_return_pct: Decimal | None
    is_success: bool
    fee_rate: Decimal
    calc_version: int = MEASURE_VERSION


def measure_horizon(
    *,
    asset_type: str,
    signal_date: date,
    stop: Decimal,
    quantity: Decimal,
    candles: list[Candle],
    horizon: int,
    benchmark: list[Candle],
    fee: Decimal,
    rates: list[tuple[date, Decimal]],
    withholding: Decimal,
) -> HorizonResult | None:
    """Ufuk dolmadıysa ve öncesinde stop/gap yoksa None."""
    bound = horizon_bound(asset_type, signal_date, candles, horizon)
    path = walk(candles, signal_date, stop, bound)
    if path.entry is None or path.exit_reason is None or path.exit_date is None:
        return None
    entry = path.entry.open
    exit_price = path.exit_price
    if entry <= 0 or exit_price is None:
        return None
    net = net_return_pct(entry, exit_price, fee)
    bench = benchmark_return_pct(benchmark, path.entry.date, path.exit_date)
    highest = max(candle.high for candle in path.held)
    lowest = min(candle.low for candle in path.held)
    deposit = deposit_return_pct(rates, withholding, path.entry.date, path.exit_date)
    return HorizonResult(
        horizon_days=horizon,
        is_final=horizon == final_horizon(asset_type),
        entry_date=path.entry.date,
        entry_price=entry,
        exit_date=path.exit_date,
        exit_price=exit_price,
        exit_reason=path.exit_reason,
        gross_return_pct=pct4(gross_return_pct(entry, exit_price)),
        net_return_pct=pct4(net),
        net_pnl_try=money2(net_pnl_try(quantity, entry, exit_price, fee)),
        max_gain_pct=pct4(gross_return_pct(entry, highest)),
        max_drawdown_pct=pct4(gross_return_pct(entry, lowest)),
        benchmark_return_pct=None if bench is None else pct4(bench),
        deposit_return_pct=None if deposit is None else pct4(deposit),
        is_success=bool(net > 0 and bench is not None and net > bench),
        fee_rate=fee,
    )


@dataclass(frozen=True)
class Mark:
    """Gölge/rastgele pozisyonun bugünkü değeri. Kapanmışsa çıkış fiyatıyla."""

    mark_date: date
    mark_price: Decimal
    max_high: Decimal
    min_low: Decimal
    fee_rate: Decimal
    net_return_pct: Decimal
    net_pnl_try: Decimal
    benchmark_return_pct: Decimal | None
    calc_version: int = MEASURE_VERSION
    scale_factor: Decimal = Decimal("1")


@dataclass(frozen=True)
class StoredResult:
    """signal_results'ta duran satırın karşılaştırma için gereken alanları."""

    fee_rate: Decimal
    calc_version: int
    is_final: bool
    exit_reason: str
    exit_date: date
    net_return_pct: Decimal
    entry_date: date | None = None
    deposit_return_pct: Decimal | None = None


RESULT_CHANGE_PCT = Decimal("0.01")
"""Resmi satırda net getiri bundan çok değişirse "Sonuç düzeltildi" bildirilir."""


def result_changed(stored: StoredResult, fresh: HorizonResult) -> bool:
    return (
        stored.exit_reason != fresh.exit_reason
        or stored.exit_date != fresh.exit_date
        or abs(Decimal(stored.net_return_pct) - fresh.net_return_pct) >= RESULT_CHANGE_PCT
    )


def mark_position(
    *,
    status: str,
    entry_date: date | None,
    entry_price: Decimal | None,
    exit_date: date | None,
    exit_price: Decimal | None,
    quantity: Decimal,
    candles: list[Candle],
    benchmark: list[Candle],
    fee: Decimal,
    today: date,
) -> Mark | None:
    if entry_date is None or entry_price is None or entry_price <= 0:
        return None
    if status == "closed" and exit_date is not None and exit_price is not None:
        last_day, price = exit_date, exit_price
    else:
        last_day, price = None, None
    upper = last_day if last_day is not None else today
    held = sorted(
        (candle for candle in candles if entry_date <= candle.date <= upper),
        key=lambda candle: candle.date,
    )
    if not held:
        return None
    if price is None or last_day is None:
        last_day, price = held[-1].date, held[-1].close
    bench = benchmark_return_pct(benchmark, entry_date, last_day)
    return Mark(
        mark_date=last_day,
        mark_price=price,
        max_high=max(candle.high for candle in held),
        min_low=min(candle.low for candle in held),
        fee_rate=fee,
        net_return_pct=pct4(net_return_pct(entry_price, price, fee)),
        net_pnl_try=money2(net_pnl_try(quantity, entry_price, price, fee)),
        benchmark_return_pct=None if bench is None else pct4(bench),
    )


def needs_recalc(fee_rate: Decimal | None, calc_version: int | None, fee: Decimal) -> bool:
    if fee_rate is None or calc_version is None:
        return True
    return calc_version != MEASURE_VERSION or rate6(fee_rate) != rate6(fee)
