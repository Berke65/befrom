"""v2 ölçümünün yavaş ama basit ikinci hesabı (docs/BACKTEST_V2.md §3.3-3.8, §8).

Motorun (src/backtest/v2/engine.py, measure.py) ve canlı ölçümün (measure_horizon,
deposit_return_pct, pick_random, allocate) yardımcılarını KULLANMAZ: her şey ön kayıttaki
cümlelerden düz döngülerle yazıldı. Girdi olarak yalnız D1'in kararları (havuz ve seçim)
alınır; seçim D1'de ayrıca sınandı.
"""

from __future__ import annotations

import hashlib
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

FEE = Decimal("0.002")
SLIP = Decimal("0.0045")
WITHHOLDING = Decimal("0.175")
LIMITS: dict[str, Decimal | None] = {
    "ana": Decimal("0.20"), "D1": Decimal("0.20"), "D2": Decimal("0.20"), "D3": Decimal("0.105"), "B1": None,
}
VARIANTS = tuple(LIMITS)
HORIZON = {"K1": 20, "K2": 20, "K3": 60}
STOCK_BUDGET = Decimal("7800")
CAP = Decimal("3250")


def r4(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def r8(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)


def walk(candles, day: date, stop: Decimal, horizon: int):
    """(giriş mumu, çıkış günü, çıkış fiyatı, sebep) ya da None (ölçülemez)."""
    forward = [c for c in candles if c.date > day]
    if not forward:
        return None
    for k, c in enumerate(forward[:horizon], start=1):
        if c.open < stop:
            return forward[0], c.date, c.open, "gap"
        if c.low <= stop:
            return forward[0], c.date, stop, "stop"
        if k == horizon:
            return forward[0], c.date, c.close, "horizon"
    return None


def net(entry: Decimal, exit_price: Decimal, fee: Decimal) -> Decimal:
    return r4((exit_price * (1 - fee) / (entry * (1 + fee)) - 1) * 100)


def deposit(rates, withholding: Decimal, start: date, end: date) -> Decimal | None:
    product = Decimal(1)
    day = start
    while day < end:
        known = [(observed, rate) for observed, rate in rates if observed <= day]
        if not known:
            return None
        observed, rate = max(known, key=lambda item: item[0])
        if (day - observed).days > 21:
            return None
        daily = (1 + rate * (1 - withholding) / 100) ** (Decimal(1) / Decimal(365)) - 1
        product *= 1 + daily
        day += timedelta(days=1)
    return r4((product - 1) * 100)


def max_change(candles, day: date, exit_day: date) -> Decimal | None:
    closes = [c.close for c in candles if day <= c.date <= exit_day]
    changes = [abs(b / a - 1) for a, b in zip(closes, closes[1:], strict=False)]
    return max(changes) if changes else None


def position(candles, rates, day: date, stop: Decimal, horizon: int) -> dict | None:
    path = walk(candles, day, stop, horizon)
    if path is None:
        return None
    entry_bar, exit_day, exit_price, reason = path
    entry = entry_bar.open
    return {
        "entry_date": entry_bar.date, "entry_price": entry, "exit_date": exit_day, "exit_price": exit_price,
        "exit_reason": reason, "net": net(entry, exit_price, FEE), "net_slip": net(entry, exit_price, SLIP),
        "deposit": deposit(rates, WITHHOLDING, entry_bar.date, exit_day),
        "deposit_d1": deposit(rates, Decimal(0), entry_bar.date, exit_day),
        "max_change": max_change(candles, day, exit_day),
    }


def kept(result: dict | None, variant: str) -> bool:
    if result is None:
        return False
    limit = LIMITS[variant]
    return limit is None or result["max_change"] is None or result["max_change"] <= limit


def value(result: dict, variant: str) -> Decimal:
    return result["net_slip"] if variant == "D2" else result["net"]


def deposit_of(result: dict, variant: str) -> Decimal | None:
    return result["deposit_d1"] if variant == "D1" else result["deposit"]


def ranked(seed: str, day: date, symbols: list[str]) -> list[str]:
    return sorted(set(symbols), key=lambda s: hashlib.sha256(f"{seed}|{day.isoformat()}|stock|{s}".encode()).digest())


def amount(count: int) -> Decimal:
    return min(STOCK_BUDGET / count, CAP)


def random_means(decision, count: int, *, candidate: str, series, rates, draws: int, prefix: str,
                 cache: dict) -> dict[str, tuple[int, Decimal | None]]:
    """Varyant başına (kullanılan tekrar, R_D)."""
    pool = {entry.symbol: entry for entry in decision.pool}
    horizon = HORIZON[candidate]
    per_draw: dict[str, list[Decimal]] = {v: [] for v in VARIANTS}
    for i in range(draws):
        chosen = sorted(ranked(f"{prefix}-{i}", decision.day, list(pool))[:count])
        nets: dict[str, list[Decimal]] = {v: [] for v in VARIANTS}
        for symbol in chosen:
            entry = pool[symbol]
            if (amount(count) / entry.price).to_integral_value(rounding=ROUND_DOWN) <= 0:
                continue  # adet 0: düşer
            stop = Decimal(0) if candidate == "K3" else r8(max(Decimal(0), entry.price - 2 * entry.atr))
            key = (symbol, decision.day, stop, horizon)
            if key not in cache:
                cache[key] = position(series[symbol].candles, rates, decision.day, stop, horizon)
            result = cache[key]
            for v in VARIANTS:
                if kept(result, v):
                    nets[v].append(value(result, v))
        for v in VARIANTS:
            if nets[v]:
                per_draw[v].append(sum(nets[v]) / len(nets[v]))
    return {v: (len(per_draw[v]), sum(per_draw[v]) / len(per_draw[v]) if per_draw[v] else None) for v in VARIANTS}


def expected(decisions, series, rates, *, unit: str, candidate: str, start: date, end: date,
             draws: int, prefix: str) -> dict[tuple[date, str], dict]:
    """(karar günü, sembol) → beklenen değerler (düşenler dahil)."""
    out: dict[tuple[date, str], dict] = {}
    cache: dict = {}
    for day in sorted(d for d in decisions if start <= d <= end):
        decision = decisions[day]
        picks = decision.selections[candidate].picks
        signals = [p for p in picks if not (p.quantity <= 0 or p.spent <= 0)]
        randoms = (random_means(decision, len(signals), candidate=candidate, series=series, rates=rates,
                                draws=draws, prefix=prefix, cache=cache) if signals else None)
        for pick in picks:
            if pick.quantity <= 0 or pick.spent <= 0:
                out[(day, pick.symbol)] = {"status": "dusen"}
                continue
            result = position(series[pick.symbol].candles, rates, day, pick.stop, HORIZON[candidate])
            row: dict = {"result": result}
            if result is None:
                row["status"] = "olculemez"
            elif not kept(result, "ana"):
                row["status"] = "kirilma"
            else:
                row["status"] = "sonuc"
            for v in VARIANTS:
                included = kept(result, v)
                used, mean = randoms[v] if randoms else (0, None)
                row[v] = {
                    "included": included,
                    "draws_used": used,
                    "random_mean": mean,
                    "random_diff": value(result, v) - mean if included and mean is not None else None,
                    "deposit_diff": (value(result, v) - deposit_of(result, v)
                                     if included and deposit_of(result, v) is not None else None),
                }
            out[(day, pick.symbol)] = row
    return out
