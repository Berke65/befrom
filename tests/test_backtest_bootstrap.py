"""F3-e kümeli bootstrap: bilinen örnekler ve tanım (docs/BACKTEST.md §6, Değişiklik kaydı F3-e)."""

from __future__ import annotations

import random
import statistics
from decimal import Decimal

import numpy as np
import pytest
from src.backtest import bootstrap
from src.backtest.bootstrap import Interval, distribution, interval, scaled, wider


def _values(*items: str) -> list[int]:
    return [scaled(Decimal(item)) for item in items]


def test_parameters_match_backtest_md() -> None:
    assert (bootstrap.SEED, bootstrap.N_BOOT, bootstrap.PERCENTILES, bootstrap.METHOD) == (
        20261224, 10_000, (2.5, 97.5), "linear")


def test_known_example_two_single_clusters() -> None:
    """Kümeler {0} ve {1}: tekrar ortalaması 0, ½, 1 (olasılık ¼, ½, ¼) → aralık tam [0, 1]."""
    result = interval(_values("0", "1"), ["a", "b"])
    assert (result.low, result.high) == (0.0, 1.0)
    means = distribution(_values("0", "1"), ["a", "b"])
    shares = {value: float(np.mean(means == value)) for value in (0.0, 0.5, 1.0)}
    assert shares == pytest.approx({0.0: 0.25, 0.5: 0.5, 1.0: 0.25}, abs=0.02)


def test_known_example_pooled_mean_weights_cluster_size() -> None:
    """A = [0, 0, 0], B = [1]. Gözlem ortalaması: AA 0, AB ¼, BB 1 (¼, ½, ¼).

    Küme ortalamalarının ortalaması olsaydı AB ½ olurdu; tanımı ayırır (yanıt 2).
    """
    means = distribution(_values("0", "0", "0", "1"), ["A", "A", "A", "B"])
    assert set(np.unique(means)) == {0.0, 0.25, 1.0}
    assert float(np.median(means)) == 0.25
    result = interval(_values("0", "0", "0", "1"), ["A", "A", "A", "B"])
    assert (result.low, result.high) == (0.0, 1.0)


def test_vectorized_equals_plain_loop_with_the_same_seed() -> None:
    rng = random.Random(7)
    values = _values(*[f"{rng.uniform(-5, 5):.4f}" for _ in range(60)])
    keys = [rng.randrange(15) for _ in range(60)]
    fast = distribution(values, keys, n_boot=500)
    # Düz döngü: aynı üreteçten aynı çekiş, toplam ve sayı tek tek.
    order = sorted(set(keys), key=repr)
    sums = {k: sum(v for v, key in zip(values, keys, strict=True) if key == k) for k in order}
    counts = {k: keys.count(k) for k in order}
    picks = np.random.default_rng(bootstrap.SEED).integers(0, len(order), size=(500, len(order)))
    slow = [
        sum(sums[order[i]] for i in row) / (sum(counts[order[i]] for i in row) * bootstrap.SCALE)
        for row in picks
    ]
    assert list(fast) == slow


def test_large_independent_sample_matches_normal_approximation() -> None:
    rng = random.Random(11)
    raw = [rng.gauss(1.0, 4.0) for _ in range(400)]
    values = _values(*[f"{x:.6f}" for x in raw])
    result = interval(values, list(range(400)))
    mean = statistics.fmean(raw)
    half = 1.96 * statistics.stdev(raw) / 400**0.5
    assert result.low == pytest.approx(mean - half, abs=0.05 * half)
    assert result.high == pytest.approx(mean + half, abs=0.05 * half)


def test_same_input_same_result_and_input_order_does_not_matter() -> None:
    values = _values("1.5", "-2", "0.25", "3", "-1", "0.75")
    keys = [(2024, 1), (2024, 1), (2024, 2), (2024, 3), (2024, 3), (2024, 4)]
    first = interval(values, keys)
    assert interval(values, keys) == first
    assert interval(list(reversed(values)), list(reversed(keys))) == first


def test_scaled_is_exact_to_ten_digits() -> None:
    assert scaled(Decimal("1.23456789012")) == 12345678901
    assert scaled(Decimal("-0.00000000005")) == 0  # yarım çifte
    assert bootstrap.point_mean([scaled(Decimal("-0.000000001"))]) == -1e-9


def test_wider_takes_the_wider_and_weekly_on_tie() -> None:
    narrow, wide = Interval(-1.0, 1.0), Interval(-2.0, 1.5)
    assert wider(narrow, wide) == ("aylik", wide)
    assert wider(wide, narrow) == ("haftalik", wide)
    assert wider(narrow, Interval(0.0, 2.0)) == ("haftalik", narrow)


def test_empty_sample_raises() -> None:
    with pytest.raises(ValueError):
        interval([], [])
