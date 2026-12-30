"""v2 kümeli bootstrap (docs/BACKTEST_V2.md §6).

- Değerler: ölçütün sinyal başına değerleri (yüzde puanı), 10 ondalık hanede tam sayıya
  çevrilir (yarım çifte; v1 bootstrap.scaled). Toplamlar tam sayıyla yapılır.
- Kümeler karar gününden: K1/K2 hafta (ISO yılı, hafta), ay (yıl, ay), çeyrek (yıl, ⌈ay/3⌉);
  K3 çeyrek, yarıyıl (yıl, ay ≤ 6 ise 1, değilse 2).
- Tekrar: G küme yerine koyarak eşit olasılıkla çekilir; tekrar değeri çekilen kümelerdeki
  bütün gözlemlerin ortalaması. 10.000 tekrar. Her hesap kendi default_rng(20261224)
  üretecini kurar (v1 bootstrap.distribution; §16.3 kural tanımı orada, kopyalanmaz).
- Yüzdelik doğrusal: %95 → 2,5 ve 97,5; %98,33 → 2,5/3 ve 100 − 2,5/3.
- Hüküm aralığı: en geniş (üst − alt); eşit genişlikte tablodaki sırada ilk küme.

Saf hesap: dosya, ağ ve saat okumaz. Sınırlar yuvarlanmaz; yuvarlama yalnız yazımda.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np

from src.backtest import bootstrap as v1

SEED = v1.SEED
N_BOOT = v1.N_BOOT
METHOD = v1.METHOD
scaled = v1.scaled
point_mean = v1.point_mean

RANDOM = "rastgele"
DEPOSIT = "mevduat"
LEVELS: dict[str, tuple[float, float]] = {
    RANDOM: (2.5, 97.5),
    DEPOSIT: (2.5 / 3, 100 - 2.5 / 3),
}
"""Ölçüt → (alt, üst) yüzdelik. Rastgele %95; mevduat %98,33 (Bonferroni, 3 aday)."""

WEEK, MONTH, QUARTER, HALF = "hafta", "ay", "ceyrek", "yariyil"
CLUSTERS: dict[str, tuple[str, ...]] = {
    "K1": (WEEK, MONTH, QUARTER),
    "K2": (WEEK, MONTH, QUARTER),
    "K3": (QUARTER, HALF),
}
"""Aday → kümeler, §6 tablosundaki sırayla (eşitlikte ilk olan seçilir)."""


def cluster_key(name: str, day: date) -> tuple[int, int]:
    if name == WEEK:
        iso = day.isocalendar()
        return (iso.year, iso.week)
    if name == MONTH:
        return (day.year, day.month)
    if name == QUARTER:
        return (day.year, (day.month + 2) // 3)
    if name == HALF:
        return (day.year, 1 if day.month <= 6 else 2)
    raise ValueError("bilinmeyen küme")


@dataclass(frozen=True)
class Interval:
    low: float
    high: float

    @property
    def width(self) -> float:
        return self.high - self.low


@dataclass(frozen=True)
class ClusterInterval:
    cluster: str
    groups: int
    """Küme sayısı G."""
    interval: Interval


@dataclass(frozen=True)
class Estimate:
    """Bir ölçütün (aday, varyant) nokta tahmini ve bütün kümelerdeki aralıkları."""

    metric: str
    n: int
    mean: float | None
    clusters: tuple[ClusterInterval, ...]
    chosen: ClusterInterval | None
    """Hüküm aralığı: en geniş; n = 0 ise None."""

    @property
    def low(self) -> float | None:
        return None if self.chosen is None else self.chosen.interval.low

    @property
    def high(self) -> float | None:
        return None if self.chosen is None else self.chosen.interval.high


def quantiles(means: np.ndarray, metric: str) -> Interval:
    low, high = np.percentile(means, LEVELS[metric], method=METHOD)
    return Interval(float(low), float(high))


def interval(values: Sequence[int], keys: Sequence, metric: str, *, n_boot: int = N_BOOT,
             seed: int = SEED) -> Interval:
    """values: scaled() tam sayıları; keys: değer başına küme anahtarı."""
    return quantiles(v1.distribution(values, keys, n_boot=n_boot, seed=seed), metric)


def widest(items: Sequence[ClusterInterval]) -> ClusterInterval:
    """En geniş aralık; eşit genişlikte sıradaki ilk."""
    best = items[0]
    for item in items[1:]:
        if item.interval.width > best.interval.width:
            best = item
    return best


def estimate(values: Sequence[int], days: Sequence[date], candidate: str, metric: str, *,
             n_boot: int = N_BOOT, seed: int = SEED) -> Estimate:
    """Adayın bütün kümeleriyle aralıklar ve en geniş olanı. values ile days aynı sırada."""
    if len(values) != len(days):
        raise ValueError("değer ve gün sayısı farklı")
    if not values:
        return Estimate(metric=metric, n=0, mean=None, clusters=(), chosen=None)
    items = []
    for name in CLUSTERS[candidate]:
        keys = [cluster_key(name, day) for day in days]
        items.append(ClusterInterval(name, len(set(keys)),
                                     interval(values, keys, metric, n_boot=n_boot, seed=seed)))
    return Estimate(metric=metric, n=len(values), mean=point_mean(values), clusters=tuple(items),
                    chosen=widest(items))
