"""v2 bootstrap, hüküm ve rapor (D3). Yalnız sentetik veri.

Beklentiler docs/BACKTEST_V2.md'den çıkar; her testte ilgili bölüm anılır.
"""

from __future__ import annotations

import json
import random
from datetime import date
from decimal import Decimal
from fractions import Fraction

import numpy as np
import pytest
from src.backtest.v2 import bootstrap_v2 as bs
from src.backtest.v2 import report, verdict
from src.backtest.v2.verdict import (
    GECTI,
    IZLEMEYE_DEGER,
    KALDI,
    KARARSIZ,
    KARARSIZ_VERI,
    SINANMADI,
    CandidateStats,
    Counts,
    VariantStats,
    YearStat,
)
from tests.v2_rows import HUKUM_DAYS, TEKRAR_DAYS, good, row, rows_for, units, wobble

FAST = 400  # test bootstrap tekrarı (hız); varsayılan 10.000 ayrıca sınanır


# --- elle kurulmuş istatistik (hüküm katmanı) -----------------------------------------------


def est(mean, low, high, metric=bs.RANDOM, n=400) -> bs.Estimate:
    item = bs.ClusterInterval(bs.QUARTER, 24, bs.Interval(low, high))
    return bs.Estimate(metric, n, mean, (item,), item)


def years_of(means: list[float], results: int = 60, start: int = 2021) -> tuple[YearStat, ...]:
    return tuple(YearStat(start + i, results, results, None if m is None else Fraction(m)) for i, m in enumerate(means))


def make(candidate="K1", *, r=(1.0, 0.5, 1.5), d=(3.0, 0.5, 5.5), n=400, n_m=None, broken=0, measurable=None,
         years=None, without_best=None, repeat=0.5, variants=None) -> CandidateStats:
    """r, d: (nokta, alt, üst). variants: {ad: (r, d)} ana dışı varyantlar (varsayılan ana ile aynı)."""
    n_m = n if n_m is None else n_m
    measurable = n + broken if measurable is None else measurable
    years = years_of([1.0] * 6) if years is None else years
    best = verdict.best_years(years)
    without = tuple((y, Fraction(1)) for y in best) if without_best is None else without_best
    variants = variants or {}
    built = {}
    for name in verdict.VARIANTS:
        vr, vd = variants.get(name, (r, d))
        built[name] = VariantStats(name, n, est(*vr, bs.RANDOM, n), est(*vd, bs.DEPOSIT, n_m))
    return CandidateStats(
        candidate=candidate,
        counts=Counts(selections=measurable, dropped=0, unmeasurable=0, broken=broken, results=measurable - broken),
        n=n, n_m=n_m, variants=built, years=years, best_years=best, without_best=without,
        repeat_counts=Counts(100, 0, 0, 0, 100), repeat_random=est(repeat, repeat - 1, repeat + 1),
    )


def v(stats: CandidateStats) -> str:
    return verdict.decide(stats, True).verdict


# --- §9 hüküm sınırları ---------------------------------------------------------------------


def test_each_verdict_from_constructed_stats():
    """§9 sırası: GEÇTİ, KALDI, İZLEMEYE DEĞER, KARARSIZ, KARARSIZ (veri)."""
    assert v(make()) == GECTI
    assert v(make(r=(0.1, -0.05, 0.3))) == KALDI
    assert v(make(d=(1.0, -0.5, 2.0))) == IZLEMEYE_DEGER
    assert v(make(d=(1.0, -0.5, 2.0), repeat=-0.1)) == KARARSIZ
    assert v(make(n=299)) == KARARSIZ_VERI
    assert verdict.decide(make(), False, "sıra K1'de kırıldı").verdict == SINANMADI


@pytest.mark.parametrize("n, expected", [(299, KARARSIZ_VERI), (300, GECTI)])
def test_n_299_and_300(n, expected):
    """§9 KARARSIZ (veri): n < 300."""
    assert v(make(n=n)) == expected


@pytest.mark.parametrize("n_m, expected", [(299, KARARSIZ_VERI), (300, GECTI)])
def test_n_m_299_and_300(n_m, expected):
    """§9 KARARSIZ (veri): n_m < 300."""
    assert v(make(n=400, n_m=n_m)) == expected


def test_random_lower_exactly_zero_is_not_pass():
    """§9 GEÇTİ 1: alt ucu > 0 (tam 0 sağlamaz) → İZLEMEYE DEĞER de değil (1 şart) → KARARSIZ."""
    assert v(make(r=(1.0, 0.0, 2.0))) == KARARSIZ
    assert v(make(r=(1.0, 1e-12, 2.0))) == GECTI


def test_deposit_lower_exactly_zero_is_not_pass():
    """§9 GEÇTİ 2: mevduat alt ucu > 0; tam 0 → GEÇTİ değil, nokta > 0 olduğundan İZLEMEYE DEĞER."""
    assert v(make(d=(1.0, 0.0, 2.0))) == IZLEMEYE_DEGER
    assert v(make(d=(1.0, 1e-12, 2.0))) == GECTI


def test_deposit_point_exactly_zero():
    """§9 İZLEMEYE DEĞER: mevduat nokta tahmini > 0; tam 0 → KARARSIZ."""
    assert v(make(d=(0.0, -1.0, 1.0))) == KARARSIZ
    assert v(make(d=(1e-12, -1.0, 1.0))) == IZLEMEYE_DEGER


@pytest.mark.parametrize("candidate, e", [("K1", 0.5), ("K2", 0.5), ("K3", 1.5)])
def test_economic_threshold_boundary(candidate, e):
    """§9 KALDI: rastgele üst ucu < e. Tam e ve tam üstü KALDI değil; hemen altı KALDI."""
    low = 0.0  # alt ucu 0: GEÇTİ ve İZLEMEYE DEĞER olamaz, sınır yalnız KALDI'yı ayırır
    assert v(make(candidate, r=(0.2, low, e))) == KARARSIZ
    assert v(make(candidate, r=(0.2, low, np.nextafter(e, 9)))) == KARARSIZ
    assert v(make(candidate, r=(0.2, low, np.nextafter(e, -9)))) == KALDI


def test_k3_threshold_is_one_and_a_half_k1_is_half():
    """§9 e: K1/K2 +0,5, K3 +1,5. Üst ucu 1,0: K1'de KALDI değil, K3'te KALDI."""
    assert v(make("K1", r=(0.5, 0.0, 1.0))) == KARARSIZ
    assert v(make("K3", r=(0.5, 0.0, 1.0))) == KALDI


def test_deposit_upper_below_zero_fails():
    """§9 KALDI: mevduat üst ucu < 0; tam 0 KALDI değil."""
    assert v(make(d=(-1.0, -2.0, np.nextafter(0, -1)))) == KALDI
    assert v(make(d=(-1.0, -2.0, 0.0))) == KARARSIZ


def test_gecti_comes_before_kaldi():
    """§9 sırası: GEÇTİ (3) KALDI'dan (4) önce. Bütün GEÇTİ şartları sağlanırsa rastgele üst ucu < e
    olsa da hüküm GEÇTİ'dir (belge metni; KALDI'ya bakılmaz)."""
    assert v(make(r=(0.1, 0.05, 0.3))) == GECTI


def test_kaldi_comes_before_izlemeye_deger():
    """§9 sırası: KALDI (4) İZLEMEYE DEĞER'den (5) önce. Rastgele alt > 0 ama üst < e."""
    stats = make(r=(0.3, 0.1, 0.45), d=(1.0, -0.5, 2.0))
    assert all(verdict.watch_checks(stats).values())
    assert v(stats) == KALDI


def test_data_verdict_comes_before_pass():
    """§9 sırası: KARARSIZ (veri) GEÇTİ'den önce."""
    assert v(make(n=299)) == KARARSIZ_VERI


@pytest.mark.parametrize("results, counted", [(29, False), (30, True)])
def test_year_with_29_and_30_results(results, counted):
    """§9 sayılan yıl: en az 30 resmi sonuç."""
    assert YearStat(2021, results, results, Fraction(1)).counted is counted


def test_year_29_results_does_not_count_against():
    """29 sonuçlu eksi yıl sayılmaz: 5 artı yıl + 1 eksi (29) → 5/5; 30 olsaydı 5/6 yine ≥ %60."""
    years = (*years_of([1.0] * 2), YearStat(2023, 29, 29, Fraction(-1)), *years_of([-1.0] * 3, start=2024))
    # sayılan: 2021, 2022 artı; 2024-2026 eksi → 2/5 = %40 < %60
    assert not verdict.year_share_ok(years)
    years30 = (*years_of([1.0] * 2), YearStat(2023, 30, 30, Fraction(1)), *years_of([-1.0] * 3, start=2024))
    assert verdict.year_share_ok(years30) is False  # 3/6 = %50
    years29 = (*years_of([1.0] * 3), YearStat(2024, 29, 29, Fraction(-1)), *years_of([-1.0] * 2, start=2025))
    assert verdict.year_share_ok(years29) is True  # 3/5 = %60 (29'luk eksi yıl sayılmadı)


@pytest.mark.parametrize("positive, ok", [(4, True), (3, False)])
def test_four_and_three_of_six_years(positive, ok):
    """§9 GEÇTİ 3: pozitif × 100 ≥ 60 × sayılan (6 yılda en az 4)."""
    years = years_of([1.0] * positive + [-1.0] * (6 - positive))
    assert verdict.year_share_ok(years) is ok
    assert (v(make(years=years)) == GECTI) is ok


def test_exactly_sixty_percent_passes():
    """§9 GEÇTİ 3: tam %60 yeter (5 yılda 3)."""
    assert verdict.year_share_ok(years_of([1.0, 1.0, 1.0, -1.0, -1.0]))
    assert not verdict.year_share_ok(years_of([1.0, 1.0, -1.0, -1.0, -1.0]))


def test_no_counted_year_fails_year_rule():
    """§9 GEÇTİ 3: sayılan yıl yoksa sağlanmaz."""
    years = tuple(YearStat(2021 + i, 29, 29, Fraction(1)) for i in range(6))
    assert not verdict.year_share_ok(years)
    assert verdict.best_years(years) == ()
    assert v(make(years=years, without_best=())) != GECTI


def test_zero_mean_year_is_not_positive():
    """§9 GEÇTİ 3: yıllık ortalama > 0; tam 0 artı sayılmaz."""
    assert not YearStat(2021, 30, 30, Fraction(0)).positive


# --- veriden: n, yıllar, en iyi yıl, kırılma payı --------------------------------------------


def compute(rows_by_unit):
    return verdict.compute(rows_by_unit, n_boot=FAST)


def k1(rows_by_unit):
    stats, decisions = compute(rows_by_unit)
    return stats["K1"], decisions[0]


def test_n_299_and_300_from_rows():
    """§9 KARARSIZ (veri) ve §3.6 resmi sonuç = status 'sonuc'; düşen/ölçülemez sayılmaz."""
    base = rows_for(HUKUM_DAYS[:60], 5, good)
    extra = [row(HUKUM_DAYS[0], None, None, status="dusen"), row(HUKUM_DAYS[0], None, None, status="olculemez")]
    s, d = k1(units(base[:299] + extra))
    assert (s.n, d.verdict) == (299, KARARSIZ_VERI)
    s, d = k1(units(base[:300] + extra))
    assert s.n == 300 and d.verdict != KARARSIZ_VERI


def _years_rows(year_values: dict[int, tuple[int, float]]):
    """yıl → (sonuç sayısı, rastgele farkı); mevduat iyi."""
    out = []
    for year, (count, value) in year_values.items():
        days = [d for d in HUKUM_DAYS if d.year == year]
        for i in range(count):
            out.append(row(days[i % len(days)], value, 3.0, symbol=f"S{i:03d}.IS"))
    return out


def test_best_year_removed_exactly_zero():
    """§9 GEÇTİ 4: en iyi yıl çıkarılınca kalan ortalama > 0; tam 0 sağlamaz."""
    rows = _years_rows({2021: (60, 5.0), 2022: (60, 1.0), 2023: (60, -1.0), 2024: (60, 1.0), 2025: (60, -1.0),
                        2026: (60, 0.0)})
    s, _d = k1(units(rows))
    assert s.best_years == (2021,)
    assert s.without_best == ((2021, Fraction(0)),)
    assert not verdict.without_best_ok(s)
    rows = _years_rows({2021: (60, 5.0), 2022: (60, 1.0), 2023: (60, -1.0), 2024: (60, 1.0), 2025: (60, -1.0),
                        2026: (60, 0.0001)})
    s, _d = k1(units(rows))
    assert verdict.without_best_ok(s)


def test_best_year_ignores_uncounted_years():
    """§9 en iyi yıl yalnız sayılan yıllardan; 29 sonuçlu yıl çıkarılmaz ama kalan ortalamada kalır."""
    rows = _years_rows({2021: (29, 50.0), 2022: (60, 2.0), 2023: (60, -1.0)})
    s, _d = k1(units(rows))
    assert s.best_years == (2022,)
    assert s.without_best[0][1] == Fraction(29 * 50 - 60, 89)


def test_best_year_tie_every_tied_year_must_pass():
    """Okuma kararı (D3, kullanıcı onayı): eşit en iyi yılların her biri ayrı ayrı çıkarılır."""
    rows = _years_rows({2021: (30, 2.0), 2022: (60, 2.0), 2023: (30, -3.0)})
    s, _d = k1(units(rows))
    assert s.best_years == (2021, 2022)
    removed = dict(s.without_best)
    assert removed[2021] > 0 and removed[2022] < 0  # yalnız ilk yıl alınsaydı geçerdi
    assert not verdict.without_best_ok(s)


def _break_rows(results: int, broken: int):
    rows = rows_for(HUKUM_DAYS[:100], 4, good)[:results]
    rows += [row(HUKUM_DAYS[i % 100], None, None, status="kirilma", symbol=f"B{i:03d}.IS") for i in range(broken)]
    return rows


def test_break_share_exactly_five_percent_and_just_above():
    """§9 KARARSIZ (veri): kırılma payı > %5 (§3.5 kırılma / ölçülebilir). Tam %5 kalır."""
    s, d = k1(units(_break_rows(380, 20)))  # 20 / 400 = %5
    assert (s.counts.measurable, s.counts.broken, s.counts.break_exceeds) == (400, 20, False)
    assert d.verdict != KARARSIZ_VERI
    s, d = k1(units(_break_rows(380, 21)))  # 21 / 401 > %5
    assert s.counts.break_exceeds and d.verdict == KARARSIZ_VERI


def test_break_share_boundary_in_counts():
    assert not Counts(400, 0, 0, 20, 380).break_exceeds
    assert Counts(401, 0, 0, 21, 380).break_exceeds
    assert not Counts(0, 0, 0, 0, 0).break_exceeds


# --- §7 sabit sıra ------------------------------------------------------------------------


def _all(k1_stats, k2_stats, k3_stats):
    return [d.verdict for d in verdict.decide_all({"K1": k1_stats, "K2": k2_stats, "K3": k3_stats})]


def test_order_not_broken():
    assert _all(make("K1"), make("K2"), make("K3")) == [GECTI, GECTI, GECTI]


def test_order_breaks_at_k1():
    """§7: K1 rastgele alt ucu > 0 değilse K2 ve K3 SINANMADI."""
    out = verdict.decide_all({"K1": make("K1", r=(1.0, 0.0, 2.0)), "K2": make("K2"), "K3": make("K3")})
    assert [d.verdict for d in out] == [KARARSIZ, SINANMADI, SINANMADI]
    assert "K1" in out[1].reasons[0] and "rastgele alt ucu" in out[1].reasons[0]
    assert out[2].reasons == out[1].reasons


def test_order_breaks_at_k2():
    """§7: K1 açar; K2'nin alt ucu ≤ 0 → K3 SINANMADI."""
    out = _all(make("K1"), make("K2", r=(0.1, -0.2, 0.3)), make("K3"))
    assert out == [GECTI, KALDI, SINANMADI]


@pytest.mark.parametrize("field, value", [("n", 299), ("broken", 21)])
def test_order_breaks_on_n_or_break_share(field, value):
    """§7 (Değişiklik kaydı 2): K1 n ≥ 300 ve kırılma payı ≤ %5 de şart."""
    if field == "n":
        first = make("K1", n=value)
    else:
        first = make("K1", n=380, broken=value)
    assert _all(first, make("K2"), make("K3"))[1:] == [SINANMADI, SINANMADI]
    assert _all(make("K1", n=380, broken=20), make("K2"), make("K3"))[1] == GECTI


def test_order_ignores_deposit_and_k1_n_m():
    """§7: mevduat sırayı etkilemez; şart n, kırılma payı ve rastgele alt ucu."""
    first = make("K1", d=(-1.0, -2.0, -0.5), n_m=10)
    assert _all(first, make("K2"), make("K3")) == [KARARSIZ_VERI, GECTI, GECTI]


def test_order_uses_main_not_sensitivity():
    """§7: sıra yalnız ana hesapla ilerler."""
    first = make("K1", variants={"D2": ((1.0, -0.5, 2.0), (3.0, 0.5, 5.5))})
    assert _all(first, make("K2"), make("K3")) == [KARARSIZ, GECTI, GECTI]


# --- §9 duyarlılıklar -----------------------------------------------------------------------


@pytest.mark.parametrize("name", ["D1", "D2", "D3"])
def test_sensitivity_veto(name):
    """§9 GEÇTİ 6: D1-D3'te 1 ve 2; İZLEMEYE DEĞER: rastgele alt > 0 ve mevduat noktası > 0."""
    assert v(make(variants={name: ((1.0, 0.5, 1.5), (1.0, -0.1, 2.0))})) == IZLEMEYE_DEGER
    assert v(make(variants={name: ((1.0, 0.0, 1.5), (3.0, 0.5, 5.5))})) == KARARSIZ
    assert v(make(variants={name: ((1.0, 0.5, 1.5), (0.0, -0.1, 2.0))})) == KARARSIZ


def test_b1_is_information_only():
    """§8: B1 hükmü etkilemez."""
    assert v(make(variants={"B1": ((-5.0, -6.0, -4.0), (-5.0, -6.0, -4.0))})) == GECTI


def test_variant_rows_come_from_variant_columns():
    """§8 D3: satır kümesi <varyant>_included; D3'te çıkan satır D3 aralığına girmez."""
    rows = rows_for(HUKUM_DAYS[:80], 5, good)
    for r in rows[:40]:
        r["D3_included"], r["D3_random_diff"], r["D3_deposit_diff"] = "0", "", ""
    s, _d = k1(units(rows))
    assert s.main.included == 400 and s.variants["D3"].included == 360
    assert s.variants["D3"].random.n == 360


def test_missing_random_or_deposit_drops_only_that_metric():
    """§3.7, §3.8: R_D ya da mevduatı olmayan resmi sonuç yalnız o ölçütten düşer; n'e girer."""
    rows = rows_for(HUKUM_DAYS[:80], 5, good)
    for r in rows[:7]:
        for name in verdict.VARIANTS:
            r[f"{name}_random_diff"] = ""
    for r in rows[7:10]:
        for name in verdict.VARIANTS:
            r[f"{name}_deposit_diff"] = ""
    s, _d = k1(units(rows))
    assert (s.n, s.main.random.n, s.n_m) == (400, 393, 397)


def test_repeat_uses_tekrar_unit():
    """§9 GEÇTİ 5: tekrar döneminin rastgele farkı nokta tahmini > 0."""
    bad = rows_for(TEKRAR_DAYS[:80], 2, lambda d, k: (-0.5, 1.0))
    hukum = rows_for(HUKUM_DAYS, 5, good)
    _s, d = k1(units(hukum, bad))
    assert d.verdict != GECTI and not d.checks["gecti"][verdict.P5]
    zero = rows_for(TEKRAR_DAYS[:80], 2, lambda d, k: (1.0 if k == 0 else -1.0, 1.0))
    _s, d = k1(units(hukum, zero))
    assert not d.checks["gecti"][verdict.P5]  # tam 0 sağlamaz


# --- karşılaştırma yuvarlanmamış değerle ----------------------------------------------------


def test_comparisons_use_unrounded_values():
    """§6: hüküm yuvarlanmamış sınırlarla; dosyaya 6 hane, raporda 3 hane yalnız gösterim."""
    tiny = make(r=(1.0, 4e-7, 2.0))
    assert v(tiny) == GECTI
    near = make("K2", r=(0.2, 0.0, 0.4999999))
    assert v(near) == KALDI
    doc = verdict.verdict_document({"K1": tiny, "K2": near, "K3": make("K3")},
                                   verdict.decide_all({"K1": tiny, "K2": near, "K3": make("K3")}))
    assert doc["candidates"]["K1"]["variants"]["ana"]["random"]["low"] == "0.000000"
    assert doc["candidates"]["K1"]["verdict"] == GECTI
    assert doc["candidates"]["K2"]["variants"]["ana"]["random"]["high"] == "0.500000"
    assert doc["candidates"]["K2"]["verdict"] == KALDI
    assert report.num(4e-7) == "+0,000" and report.num(0.4999999) == "+0,500"


def test_year_mean_is_exact_fraction():
    """Yıl ortalaması tam kesirle: 1e-10 artı yıl artıdır (float yuvarlamasından bağımsız)."""
    rows = _years_rows({2021: (30, 0.0000000001), 2022: (30, 0.0)})
    s, _d = k1(units(rows))
    assert s.years[0].random_mean == Fraction(1, 10**10) and s.years[0].positive
    assert not s.years[1].positive


# --- §6 bootstrap ---------------------------------------------------------------------------


def test_percentiles_hand_example():
    """§6: doğrusal yüzdelik. 0..12 (13 değer): h = 12 × p / 100.
    0,8333… → 0,1; 99,1666… → 11,9; 2,5 → 0,3; 97,5 → 11,7."""
    means = np.arange(13, dtype=np.float64)
    deposit = bs.quantiles(means, bs.DEPOSIT)
    assert deposit.low == pytest.approx(0.1, abs=1e-12) and deposit.high == pytest.approx(11.9, abs=1e-12)
    rnd = bs.quantiles(means, bs.RANDOM)
    assert rnd.low == pytest.approx(0.3, abs=1e-12) and rnd.high == pytest.approx(11.7, abs=1e-12)
    assert bs.LEVELS[bs.DEPOSIT] == (2.5 / 3, 100 - 2.5 / 3)
    assert f"{bs.LEVELS[bs.DEPOSIT][0]:.4f}" == "0.8333" and f"{bs.LEVELS[bs.DEPOSIT][1]:.4f}" == "99.1667"


def test_percentiles_second_hand_example():
    """7 değer [0, 10, 20, 30, 40, 50, 60]: h = 6 × 0,8333…/100 = 0,05 → 0,5; 99,1666… → 59,5."""
    means = np.array([30.0, 0.0, 60.0, 10.0, 50.0, 20.0, 40.0])
    out = bs.quantiles(means, bs.DEPOSIT)
    assert out.low == pytest.approx(0.5, abs=1e-12) and out.high == pytest.approx(59.5, abs=1e-12)


def _slow_interval(values, keys, metric, n_boot):
    """Bağımsız ikinci hesap: Python döngüsü, kesirle ortalama, elle doğrusal yüzdelik.
    Aynı üretecin aynı çekilişi (default_rng(20261224).integers(0, G, (B, G))); kümeler
    v1 bootstrap'ın sırasıyla (repr'e göre)."""
    groups: dict = {}
    for value, key in zip(values, keys, strict=True):
        groups.setdefault(key, []).append(value)
    order = sorted(groups, key=repr)
    rng = np.random.default_rng(20261224)
    picks = rng.integers(0, len(order), size=(n_boot, len(order)))
    means = []
    for draw in picks:
        total, count = 0, 0
        for index in draw:
            members = groups[order[int(index)]]
            total += sum(members)
            count += len(members)
        means.append(Fraction(total, count * 10**10))
    means.sort()

    def pct(p: float) -> float:
        h = (len(means) - 1) * p / 100
        lo = int(np.floor(h))
        hi = min(lo + 1, len(means) - 1)
        return float(means[lo]) + (h - lo) * (float(means[hi]) - float(means[lo]))

    low, high = {bs.RANDOM: (2.5, 97.5), bs.DEPOSIT: (2.5 / 3, 100 - 2.5 / 3)}[metric]
    return pct(low), pct(high)


@pytest.mark.parametrize("metric", [bs.RANDOM, bs.DEPOSIT])
@pytest.mark.parametrize("cluster", [bs.WEEK, bs.MONTH, bs.QUARTER, bs.HALF])
def test_bootstrap_matches_independent_slow_computation(metric, cluster):
    rng = random.Random(5)
    days = [HUKUM_DAYS[rng.randrange(len(HUKUM_DAYS))] for _ in range(300)]
    values = [bs.scaled(Decimal(f"{rng.gauss(0.3, 2):.6f}")) for _ in days]
    keys = [bs.cluster_key(cluster, d) for d in days]
    got = bs.interval(values, keys, metric, n_boot=300)
    low, high = _slow_interval(values, keys, metric, 300)
    assert got.low == pytest.approx(low, abs=1e-12) and got.high == pytest.approx(high, abs=1e-12)


def test_cluster_keys():
    """§6 küme tanımları: ISO haftası (ISO yılı), ay, ⌈ay/3⌉, yarıyıl (ay ≤ 6 → 1)."""
    assert bs.cluster_key(bs.WEEK, date(2021, 1, 3)) == (2020, 53)
    assert bs.cluster_key(bs.MONTH, date(2021, 3, 1)) == (2021, 3)
    assert [bs.cluster_key(bs.QUARTER, date(2021, m, 1))[1] for m in range(1, 13)] == [1] * 3 + [2] * 3 + [3] * 3 + [4] * 3
    assert [bs.cluster_key(bs.HALF, date(2021, m, 1))[1] for m in (6, 7)] == [1, 2]
    assert bs.CLUSTERS == {"K1": ("hafta", "ay", "ceyrek"), "K2": ("hafta", "ay", "ceyrek"), "K3": ("ceyrek", "yariyil")}


def _ci(name, low, high):
    return bs.ClusterInterval(name, 1, bs.Interval(low, high))


def test_widest_and_tie_order():
    """§6: en geniş aralık; eşit genişlikte tablodaki sırada ilk."""
    assert bs.widest([_ci("hafta", 0, 1), _ci("ay", 0, 3), _ci("ceyrek", 0, 2)]).cluster == "ay"
    assert bs.widest([_ci("hafta", 0, 2), _ci("ay", 1, 3), _ci("ceyrek", 0, 1)]).cluster == "hafta"
    assert bs.widest([_ci("hafta", 0, 1), _ci("ay", 1, 3), _ci("ceyrek", -1, 1)]).cluster == "ay"
    assert bs.widest([_ci("ceyrek", 0, 1), _ci("yariyil", 0, 1)]).cluster == "ceyrek"


def test_estimate_picks_widest_of_real_clusters():
    rows = rows_for(HUKUM_DAYS, 5, lambda d, k: (round(1 + wobble(d, k, 1) + (d.month % 3), 6), 1.0))
    values = [bs.scaled(Decimal(r["ana_random_diff"])) for r in rows]
    days = [date.fromisoformat(r["decision_day"]) for r in rows]
    e = bs.estimate(values, days, "K1", bs.RANDOM, n_boot=FAST)
    assert [c.cluster for c in e.clusters] == ["hafta", "ay", "ceyrek"]
    widths = [c.interval.width for c in e.clusters]
    assert e.chosen.cluster == e.clusters[widths.index(max(widths))].cluster
    assert e.clusters[0].groups == len(HUKUM_DAYS)
    k3 = bs.estimate(values, days, "K3", bs.RANDOM, n_boot=FAST)
    assert [c.cluster for c in k3.clusters] == ["ceyrek", "yariyil"]


def test_same_seed_same_result_and_order_independent():
    """§6: her hesap kendi default_rng(20261224) üreteci; sonuç hesaplama ve satır sırasından bağımsız."""
    rows = rows_for(HUKUM_DAYS[:120], 5, good)
    a = verdict.verdict_document(*compute(units(rows)))
    b = verdict.verdict_document(*compute(units(list(reversed(rows)))))
    assert verdict.dumps(a) == verdict.dumps(b)
    first = bs.interval([1, 2, 3, 40, 5], [1, 1, 2, 3, 3], bs.RANDOM)
    bs.interval([9, 9], [1, 2], bs.DEPOSIT)  # araya başka hesap
    assert bs.interval([1, 2, 3, 40, 5], [1, 1, 2, 3, 3], bs.RANDOM) == first


def test_defaults_are_preregistered():
    """§6: 10.000 tekrar, tohum 20261224, doğrusal; §9 sabitleri."""
    assert (bs.N_BOOT, bs.SEED, bs.METHOD) == (10_000, 20261224, "linear")
    assert (verdict.MIN_RESULTS, verdict.MIN_YEAR_RESULTS, verdict.YEAR_SHARE_PCT, verdict.BREAK_SHARE_PCT) == (
        300, 30, 60, 5)
    assert verdict.THRESHOLD == {"K1": 0.5, "K2": 0.5, "K3": 1.5}
    assert verdict.CANDIDATES == ("K1", "K2", "K3")


def test_point_mean_is_scaled_mean():
    """§6: değerler 10 hanede tam sayıya (yarım çifte), toplam tam sayıyla."""
    assert bs.scaled(Decimal("0.00000000005")) == 0 and bs.scaled(Decimal("0.00000000015")) == 2
    assert bs.point_mean([bs.scaled(Decimal("1")), bs.scaled(Decimal("-1"))]) == 0.0


# --- uçtan uca (satırlardan hüküm ve rapor) -------------------------------------------------


def _e2e(hukum, tekrar=None):
    stats, decisions = compute(units(hukum, tekrar))
    return stats, decisions


def test_e2e_gecti():
    _s, d = _e2e(rows_for(HUKUM_DAYS, 5, good))
    assert [x.verdict for x in d] == [GECTI, GECTI, GECTI]


def test_e2e_izlemeye_deger():
    """Rastgele açık artı; mevduat noktası artı ama aralık 0'ı kapsar."""
    def value(d, k):
        swing = 10.0 if HUKUM_DAYS.index(d) % 2 == 0 else -10.0  # hafta hafta ±10: haftalık aralık geniş
        return round(1.0 + wobble(d, k), 6), 0.5 + swing
    rows = rows_for(HUKUM_DAYS, 5, value)
    _s, d = _e2e(rows)
    assert d[0].verdict == IZLEMEYE_DEGER


def test_e2e_kaldi_and_sinanmadi():
    rows = rows_for(HUKUM_DAYS, 5, lambda d, k: (round(wobble(d, k, 0.1), 6), 3.0))
    s, d = _e2e(rows)
    assert s["K1"].main.random.high < 0.5
    assert [x.verdict for x in d] == [KALDI, SINANMADI, SINANMADI]


def test_e2e_kararsiz():
    """Rastgele alt > 0 ve üst ≥ e, ama tekrar dönemi eksi → GEÇTİ ve İZLEMEYE DEĞER değil."""
    bad = rows_for(TEKRAR_DAYS[:80], 2, lambda d, k: (-0.5, 1.0))
    _s, d = _e2e(rows_for(HUKUM_DAYS, 5, good), bad)
    assert d[0].verdict == KARARSIZ


def test_e2e_kararsiz_veri():
    _s, d = _e2e(rows_for(HUKUM_DAYS[:59], 5, good) + rows_for(HUKUM_DAYS[59:60], 4, good))
    assert d[0].verdict == KARARSIZ_VERI and "299" in d[0].reasons[0]
    assert [x.verdict for x in d[1:]] == [SINANMADI, SINANMADI]


def test_e2e_order_breaks_at_k2():
    good_rows = rows_for(HUKUM_DAYS, 5, good)
    weak = rows_for(HUKUM_DAYS, 5, lambda d, k: (round(wobble(d, k, 0.1), 6), 3.0))
    _s, d = _e2e({"K1": good_rows, "K2": weak, "K3": good_rows})
    assert [x.verdict for x in d] == [GECTI, KALDI, SINANMADI]
    assert "K2'de kırıldı" in d[2].reasons[0]


def test_e2e_default_ten_thousand_draws():
    """Varsayılan 10.000 tekrar ile de (hız için küçük veri) aynı tanım çalışır."""
    rows = rows_for(HUKUM_DAYS, 5, good)
    stats, decisions = verdict.compute(units(rows))
    assert decisions[0].verdict == GECTI
    assert stats["K1"].main.random.chosen is not None


# --- rapor ------------------------------------------------------------------------------------


def _render(hukum, tekrar=None, **kw):
    rows_by_unit = units(hukum, tekrar)
    stats, decisions = compute(rows_by_unit)
    return report.render(stats, decisions, rows_by_unit, **kw), stats, decisions


def test_report_contents():
    """§11: hüküm, gerekçe, n, nokta, aralıklar, seçilen küme, yıl tablosu, 2012-2020, duyarlılıklar,
    kırılma payı; SINANMADI gerekçesi; K3 az küme notu."""
    rows = rows_for(HUKUM_DAYS, 5, lambda d, k: (round(wobble(d, k, 0.1), 6), 3.0))
    text, stats, decisions = _render(rows)
    assert "## K1:" in text and "Hüküm: **KALDI**" in text and "Hüküm: **SINANMADI**" in text
    assert "sıra K1'de kırıldı" in text and "Sınanmayan: K2, K3" in text
    assert f"n = {stats['K1'].n}" in text
    assert "Kırılma payı" in text and "Tekrar dönemi (2012-2020)" in text
    assert "**seçildi**" in text and "| 2021 |" in text and "D3 %10,5" in text and "B1" in text
    assert report.FEW_CLUSTERS_NOTE in text
    assert "keşif" in text
    assert text.endswith("\n") and "\r" not in text


def test_report_shows_verdict_from_verdict_module(monkeypatch):
    """Hüküm raporda yeniden hesaplanmaz: render verilen Decision'ı yazar."""
    rows_by_unit = units(rows_for(HUKUM_DAYS, 5, good))
    stats, decisions = compute(rows_by_unit)
    forged = [verdict.Decision(d.candidate, KARARSIZ, ("elle",), True, d.checks) for d in decisions]
    for name in ("decide", "decide_all", "compute", "pass_checks"):
        monkeypatch.setattr(verdict, name, lambda *a, **k: (_ for _ in ()).throw(AssertionError("yeniden hesap")))
    text = report.render(stats, forged, rows_by_unit)
    assert "Hüküm: **KARARSIZ**" in text and "GEÇTİ**" not in text.split("## K1")[1].split("\n")[2]


def test_report_banner_and_determinism():
    rows = rows_for(HUKUM_DAYS, 5, good)
    a, _s, _d = _render(rows, banner="PROVA - sentetik veri")
    b, _s, _d = _render(rows, banner="PROVA - sentetik veri")
    assert a == b and a.startswith("# PROVA - sentetik veri · ")


def test_verdict_document_is_deterministic_json():
    rows = rows_for(HUKUM_DAYS[:100], 5, good)
    doc = verdict.verdict_document(*compute(units(rows)))
    text = verdict.dumps(doc)
    assert json.loads(text)["candidates"]["K1"]["n"] == 500
    assert text == verdict.dumps(verdict.verdict_document(*compute(units(rows))))
    assert doc["parameters"]["percentiles"]["mevduat"] == [2.5 / 3, 100 - 2.5 / 3]


def test_verdict_module_is_pure():
    """verdict.py ve bootstrap_v2.py dosya, ağ ve saat okumaz."""
    import inspect
    for module in (verdict, bs):
        source = inspect.getsource(module)
        for banned in ("open(", "Path(", "datetime.now", "time.time", "date.today", "requests", "socket", "os."):
            assert banned not in source, (module.__name__, banned)
