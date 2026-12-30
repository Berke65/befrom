"""v2 hüküm testleri için sentetik signals.csv satırları (gerçek veri YOK).

Satırlar output.SIGNAL_COLUMNS düzeninde metindir (CSV'den okunmuş gibi). Varsayılan:
bütün varyantlar ana hesapla aynı değeri taşır; override ile değiştirilir.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal

from src.backtest.v2.output import SIGNAL_COLUMNS
from src.backtest.v2.verdict import CANDIDATES, VARIANTS, unit_name


def mondays(start: date, end: date) -> list[date]:
    day = start + timedelta(days=(7 - start.weekday()) % 7)
    out = []
    while day <= end:
        out.append(day)
        day += timedelta(days=7)
    return out


HUKUM_DAYS = mondays(date(2021, 1, 1), date(2026, 11, 20))
TEKRAR_DAYS = mondays(date(2012, 1, 1), date(2020, 12, 31))


def text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    return format(Decimal(str(value)), "f")


def row(day: date, random_diff, deposit_diff, *, status: str = "sonuc", symbol: str = "S00.IS",
        net="1.0", variants: dict[str, dict] | None = None) -> dict[str, str]:
    record = {column: "" for column in SIGNAL_COLUMNS}
    record.update({"decision_day": day.isoformat(), "status": status, "symbol": symbol, "year": str(day.year)})
    if status in ("sonuc", "kirilma"):
        record.update({"net_return_pct": text(net), "max_drawdown_pct": "-2.0", "benchmark_return_pct": "0.5",
                       "exit_reason": "horizon"})
    for name in VARIANTS:
        included = status == "sonuc" or (name == "B1" and status == "kirilma")
        values = {"included": included, "random_diff": random_diff if included else None,
                  "deposit_diff": deposit_diff if included else None}
        values.update((variants or {}).get(name, {}))
        for key, value in values.items():
            record[f"{name}_{key}"] = text(value)
    return record


def rows_for(days: list[date], per_day: int, value: Callable[[date, int], tuple]) -> list[dict[str, str]]:
    """value(gün, sıra) → (rastgele farkı, mevduat farkı)."""
    out = []
    for day in days:
        for k in range(per_day):
            random_diff, deposit_diff = value(day, k)
            out.append(row(day, random_diff, deposit_diff, symbol=f"S{k:02d}.IS"))
    return out


def wobble(day: date, k: int, size: float = 0.3) -> float:
    """Deterministik, ortalaması ~0 küçük oynama."""
    return size * (((day.toordinal() * 7 + k * 13) % 11) - 5) / 5


def good(day: date, k: int) -> tuple:
    return (round(1.0 + wobble(day, k), 6), round(3.0 + wobble(day, k, 1.0), 6))


def units(hukum: dict[str, list] | list, tekrar: dict[str, list] | list | None = None) -> dict[str, list]:
    """Aday başına aynı ya da ayrı satırlar."""
    default_tekrar = rows_for(TEKRAR_DAYS[:80], 2, good)
    out = {}
    for candidate in CANDIDATES:
        out[unit_name(candidate, "hukum")] = hukum[candidate] if isinstance(hukum, dict) else hukum
        t = default_tekrar if tekrar is None else (tekrar[candidate] if isinstance(tekrar, dict) else tekrar)
        out[unit_name(candidate, "tekrar")] = t
    return out
