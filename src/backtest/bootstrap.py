"""Tarihe göre kümeli bootstrap (docs/BACKTEST.md §6).

- Her tekrarda gözlenen küme sayısı kadar küme yerine konarak çekilir; o tekrarın değeri
  çekilen kümelerdeki BÜTÜN gözlemlerin ortalamasıdır (büyük küme daha ağır; Değişiklik
  kaydı F3-e).
- %95 aralık: yüzdelik 2,5 ve 97,5, doğrusal (numpy.percentile method="linear").
- Tohum default_rng(20261224); her bootstrap çağrısı kendi üretecini bu tohumla kurar, yani
  her (sınıf, ölçüt, kümeleme, duyarlılık) hesabı hesaplama sırasından bağımsızdır.

Platformdan bağımsız sonuç için toplamlar tam sayıyla yapılır: değerler 10 ondalık hanede
tam sayıya çevrilir (SCALE), küme ve tekrar toplamları int64'te kesindir, ortalama tek bir
IEEE bölmesidir. Hüküm bu (yuvarlanmamış) sınırlarla verilir; dosyaya yazarken yuvarlanır.
"""

from __future__ import annotations

from collections.abc import Hashable, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal

import numpy as np

SEED = 20261224
N_BOOT = 10_000
PERCENTILES = (2.5, 97.5)
METHOD = "linear"
DIGITS = 10
SCALE = 10**DIGITS
_QUANT = Decimal(1).scaleb(-DIGITS)


def scaled(value: Decimal) -> int:
    """Decimal → 10 ondalık hanede tam sayı (yarım çifte yuvarlama)."""
    return int((value.quantize(_QUANT, rounding=ROUND_HALF_EVEN) * SCALE).to_integral_value())


@dataclass(frozen=True)
class Interval:
    low: float
    high: float

    @property
    def width(self) -> float:
        return self.high - self.low


def _clusters(values: Sequence[int], keys: Sequence[Hashable]) -> tuple[np.ndarray, np.ndarray]:
    sums: dict[Hashable, int] = {}
    counts: dict[Hashable, int] = {}
    for value, key in zip(values, keys, strict=True):
        sums[key] = sums.get(key, 0) + int(value)
        counts[key] = counts.get(key, 0) + 1
    order = sorted(sums, key=repr)  # küme sırası sabit (sözlük sırasından bağımsız)
    return (
        np.array([sums[key] for key in order], dtype=np.int64),
        np.array([counts[key] for key in order], dtype=np.int64),
    )


def distribution(
    values: Sequence[int], keys: Sequence[Hashable], *, n_boot: int = N_BOOT, seed: int = SEED
) -> np.ndarray:
    """Tekrar başına ortalama (yüzde puanı, float64). values: scaled() tam sayıları."""
    if not values:
        raise ValueError("boş örnek")
    sums, counts = _clusters(values, keys)
    rng = np.random.default_rng(seed)
    k = len(sums)
    picks = rng.integers(0, k, size=(n_boot, k))
    draw_sums = sums[picks].sum(axis=1)
    draw_counts = counts[picks].sum(axis=1)
    return draw_sums / (draw_counts.astype(np.float64) * SCALE)


def interval(
    values: Sequence[int], keys: Sequence[Hashable], *, n_boot: int = N_BOOT, seed: int = SEED
) -> Interval:
    means = distribution(values, keys, n_boot=n_boot, seed=seed)
    low, high = np.percentile(means, PERCENTILES, method=METHOD)
    return Interval(float(low), float(high))


def point_mean(values: Sequence[int]) -> float:
    return sum(int(v) for v in values) / (len(values) * SCALE)


def wider(weekly: Interval, monthly: Interval) -> tuple[str, Interval]:
    """Hükümde kullanılan: daha geniş olan; eşitse haftalık."""
    if monthly.width > weekly.width:
        return "aylik", monthly
    return "haftalik", weekly
