"""Geriye dönük test raporu (docs/BACKTEST.md §9, §11, §12).

Sıra: en üstte yazılımcı olmayan biri için 10 satırlık düz Türkçe özet, altında tablolar,
en altta bilinen yanlılıklar (BACKTEST.md §11, olduğu gibi). Kural bazında başarı YOK.
Farklar "puan" (yüzde puanı) ile yazılır; yetersiz hükümde aralık yerine "yeterli sonuç yok".

Rapor yazılmadan önce hüküm CSV'lerden yeniden hesaplanır; kayıtlı verdict.json ile bayt
bayt aynı değilse rapor yazılmaz (check_verdict).

Rapor türü (prova / gerçek) hüküm klasöründeki run_manifest.json'dan (donmuş paketin kipi)
okunur; belirlenemezse ya da koşunun türüyle (TUR) çelişirse rapor yazılmaz (report_kind).
PROVA raporunun başlığında ve özetin hemen üstünde PROVA_BANNER yazar; gerçekte yazmaz.
Tablolardaki adlar okunur Türkçedir; verdict.json'daki adlar değişmez.
"""

from __future__ import annotations

import json
import os
import statistics
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from src.backtest.bundle import BundleError, write_text_lf
from src.backtest.output import read_rows
from src.backtest.verdict import (
    ACIKCA_KOTU,
    BASARILI,
    KARARSIZ,
    MIN_RESULTS,
    VERDICT_NAMES,
    YETERSIZ,
    ClassVerdict,
    Metric,
    compute,
)

BACKTEST_MD = Path(__file__).resolve().parents[2] / "docs" / "BACKTEST.md"
PROVA = "prova"
GERCEK = "gercek"
PROVA_BANNER = "PROVA - sentetik veri, sonuçların anlamı yok"
TITLE = "Geriye dönük test sonucu (F3)"
RUN_KIND_MODE = {"prova": PROVA, "gercek": GERCEK, "rapor": GERCEK}  # koşu türü (TUR) → paket kipi
VARIANT_LABELS = {  # yalnız raporda; verdict.json'daki adlar değişmez
    "ana": "Ana hesap",
    "stopaj_0": "Duyarlılık: mevduat stopajı %0",
    "sicrama_10_5": "Duyarlılık: %10,5 üstü günlük sıçrama çıkarıldı",
}
INTERVAL_LABELS = {"haftalik": "haftalık", "aylik": "aylık"}
SILVER_RANDOM_NOTE = (
    "Gümüşte \"Rastgeleyi yenme\" uygulanmaz: rastgele havuzunda yalnız gümüşün kendisi var "
    "(tek emtia), rastgele seçim her gün aynı varlığı seçer ve fark hep 0 olur "
    "(docs/BACKTEST.md §7: gümüş tek varlık, rastgele havuzu yok)."
)
CLASS_NAMES = {"stock": "Hisse", "crypto": "Kripto", "commodity": "Gümüş"}
MEANING = {
    YETERSIZ: "hüküm için yeterli sonuç yok",
    ACIKCA_KOTU: "kurallar geçmişte rastgele seçimden ya da mevduattan açıkça kötüydü",
    BASARILI: "kurallar geçmişte hem rastgele seçimi hem mevduatı yendi, yılların çoğunda da",
    KARARSIZ: "ne açık bir üstünlük ne de açık bir kötülük görüldü",
}
ACTION = {  # BACKTEST.md §12
    ACIKCA_KOTU: "gerçek para yok; kural değişikliği yeni bir ön kayıt ister, bu testin verisiyle ayarlanmaz",
    KARARSIZ: "canlı izleme sürer, kurallar değişmez",
    BASARILI: "gerçek para için yine 50 canlı resmi sonuç beklenir",
    YETERSIZ: "hüküm yok, canlı izleme sürer",
}


def report_kind(units: Path) -> str:
    """Rapor türü: hüküm klasöründeki run_manifest.json'da donmuş paketin kipi (prova / gercek).

    Belirlenemezse ya da koşunun türüyle (TUR ortam değişkeni, varsa) çelişirse durur.
    """
    path = units / "run_manifest.json"
    try:
        mode = json.loads(path.read_text(encoding="utf-8"))["data"]["mode"]
    except (OSError, ValueError, KeyError, TypeError):
        mode = None
    if mode not in (PROVA, GERCEK):
        raise BundleError("rapor türü (prova / gerçek) belirlenemedi; rapor yazılmadı")
    run_kind = os.environ.get("TUR", "").strip()
    if run_kind and RUN_KIND_MODE.get(run_kind) != mode:
        raise BundleError("rapor türü koşunun türüyle uyuşmuyor; rapor yazılmadı")
    return mode


def readable(text: str) -> str:
    """Hüküm gerekçelerindeki iç adları okunur Türkçeye çevirir (yalnız rapor)."""
    for name in ("sicrama_10_5", "stopaj_0"):
        text = text.replace(name, VARIANT_LABELS[name].removeprefix("Duyarlılık: "))
    return text


def check_verdict(units: Path) -> list[ClassVerdict]:
    """Hükmü CSV'lerden yeniden hesaplar; kayıtlı verdict.json ile bayt bayt aynı olmalı."""
    verdicts, text = compute(units)
    stored = units / "verdict.json"
    if not stored.is_file() or stored.read_bytes() != text.encode("utf-8"):
        raise BundleError("yeniden hesaplanan hüküm kayıtlı verdict.json ile bayt bayt aynı değil; rapor yazılmadı")
    return verdicts


# --- biçim -------------------------------------------------------------------------------


def num(value: float | Decimal | None, digits: int = 2, sign: bool = False) -> str:
    if value is None:
        return "-"
    text = f"{float(value):+.{digits}f}" if sign else f"{float(value):.{digits}f}"
    return text.replace(".", ",")


def pct(part: int, whole: int) -> str:
    return "-" if whole == 0 else num(100 * part / whole, 1)


def _range(metric: Metric) -> str:
    if metric.used is None:
        return "-"
    return f"{num(metric.used.low, sign=True)} ile {num(metric.used.high, sign=True)} puan arasında"


def metric_line(label: str, against: str, verdict: ClassVerdict, which: str) -> str:
    main = verdict.main
    if verdict.verdict == YETERSIZ:
        return f"{label}: {against} göre yeterli sonuç yok ({main.results} sonuç; en az {MIN_RESULTS} gerekir)."
    metric = main.random if which == "random" else main.deposit
    if which == "deposit" and not main.deposit_sufficient:
        return (f"{label}: {against} göre yeterli sonuç yok (mevduatı hesaplanabilen {metric.n} sonuç; "
                f"en az {MIN_RESULTS} gerekir).")
    if metric.n == 0 or metric.used is None:
        return f"{label}: {against} göre yeterli sonuç yok."
    return (f"{label}: {against} göre sinyal başına ortalama fark {num(metric.mean, sign=True)} puan; "
            f"büyük olasılıkla {_range(metric)} ({metric.n} sonuç).")


def bad_sources(verdict: ClassVerdict) -> tuple[bool, bool]:
    """Açıkça kötü hangi ölçütten: (rastgele, mevduat). verdict.base_verdict ile aynı koşullar."""
    main = verdict.main
    random_bad = main.random.used is not None and main.random.used.high < 0
    deposit_bad = main.deposit_sufficient and main.deposit.used is not None and main.deposit.used.high < 0
    return random_bad, deposit_bad


def verdict_line(label: str, verdict: ClassVerdict) -> str:
    name = VERDICT_NAMES[verdict.verdict]
    if verdict.verdict == ACIKCA_KOTU:
        random_bad, deposit_bad = bad_sources(verdict)
        against = {
            (True, True): "hem rastgele seçimden hem mevduattan",
            (True, False): "rastgele seçimden",
            (False, True): "mevduattan",
        }.get((random_bad, deposit_bad))
        if against is None:
            raise BundleError("açıkça kötü hükmünün ölçütü bulunamadı; rapor yazılmadı")
        return f"{label} sonucu: {name} (kurallar geçmişte {against} açıkça kötüydü)."
    if verdict.verdict == YETERSIZ:
        return f"{label} sonucu: {name} ({MEANING[YETERSIZ]}: {verdict.main.results} sonuç var, en az {MIN_RESULTS} gerekir)."
    return f"{label} sonucu: {name} ({MEANING[verdict.verdict]})."


def plain_summary(verdicts: dict[str, ClassVerdict]) -> list[str]:
    """Tam 10 satır, terimsiz."""
    stock, crypto = verdicts["stock"], verdicts["crypto"]
    return [
        "Ne sınandı: bugünkü puan kuralları hissede 2021-2026, kriptoda 2022-2026 geçmişinde, "
        "komisyon dahil; aynı gün rastgele seçilen varlıklarla ve vergisi düşülmüş mevduatla kıyaslandı.",
        verdict_line("Hisse", stock),
        metric_line("Hisse", "rastgele seçime", stock, "random"),
        metric_line("Hisse", "mevduata", stock, "deposit"),
        verdict_line("Kripto", crypto),
        metric_line("Kripto", "rastgele seçime", crypto, "random"),
        metric_line("Kripto", "mevduata", crypto, "deposit"),
        f"Hisse için şimdi ne olacak: {ACTION[stock.verdict]}.",
        f"Kripto için şimdi ne olacak: {ACTION[crypto.verdict]}.",
        "Dikkat: sonuç iyimser okunmalı (bugünkü varlık listesi kullanıldı, batan şirketler yok); "
        "gümüşe hüküm verilmez; bu bir yatırım tavsiyesi değildir.",
    ]


# --- tablolar ----------------------------------------------------------------------------


def _d(text: str) -> Decimal | None:
    return None if text in (None, "") else Decimal(text)


@dataclass
class Stats:
    signals: int
    dropped: int
    unmeasurable: int
    median_net: Decimal | None
    mean_net: Decimal | None
    beat_random: str
    beat_index: str
    beat_deposit: str
    worst_drawdown: Decimal | None
    median_drawdown: Decimal | None
    stop_rate: str
    random_n: int
    random_missing: int


def stats(signals: list[dict[str, str]], dropped: int, random_applies: bool = True) -> Stats:
    measured = [row for row in signals if row["measurable"] == "1" and row["net_return_pct"] != ""]
    nets = [_d(row["net_return_pct"]) for row in measured]
    with_random = [row for row in measured if row["random_mean_net_pct"] != ""]
    beat_random = sum(1 for row in with_random if _d(row["net_return_pct"]) > _d(row["random_mean_net_pct"]))
    beat_index = sum(
        1 for row in measured
        if _d(row["net_return_pct"]) > 0 and row["benchmark_return_pct"] != ""
        and _d(row["net_return_pct"]) > _d(row["benchmark_return_pct"])
    )
    with_deposit = [row for row in measured if row["deposit_return_pct"] != ""]
    beat_deposit = sum(1 for row in with_deposit if _d(row["net_return_pct"]) > _d(row["deposit_return_pct"]))
    drawdowns = [_d(row["max_drawdown_pct"]) for row in measured if row["max_drawdown_pct"] != ""]
    stops = sum(1 for row in measured if row["exit_reason"] in ("stop", "gap"))
    return Stats(
        signals=len(signals), dropped=dropped, unmeasurable=len(signals) - len(measured),
        median_net=statistics.median(nets) if nets else None,
        mean_net=(sum(nets, Decimal(0)) / len(nets)) if nets else None,
        beat_random=pct(beat_random, len(with_random)) if random_applies else "uygulanmaz", beat_index=pct(beat_index, len(measured)),
        beat_deposit=pct(beat_deposit, len(with_deposit)),
        worst_drawdown=min(drawdowns) if drawdowns else None,
        median_drawdown=statistics.median(drawdowns) if drawdowns else None,
        stop_rate=pct(stops, len(measured)), random_n=len(with_random),
        random_missing=len(measured) - len(with_random),
    )


STATS_HEADER = (
    "| {key} | Sinyal | Bütçe/lot yüzünden düşen | Ölçülemeyen | Net medyan % | Net ortalama % | "
    "Rastgeleyi yenme % | Endeksi yenme % | Mevduatı yenme % | En kötü düşüş % | Medyan düşüş % | "
    "Stop/gap % | Rastgele ölçütü n | Rastgele ortalaması yok |"
)


def stats_row(key: str, value: Stats) -> str:
    return (
        f"| {key} | {value.signals} | {value.dropped} | {value.unmeasurable} | {num(value.median_net)} | "
        f"{num(value.mean_net)} | {value.beat_random} | {value.beat_index} | {value.beat_deposit} | "
        f"{num(value.worst_drawdown)} | {num(value.median_drawdown)} | {value.stop_rate} | "
        f"{value.random_n} | {value.random_missing} |"
    )


def stats_table(key: str, groups: list[tuple[str, list[dict[str, str]], int]],
                random_applies: bool = True) -> list[str]:
    header = STATS_HEADER.format(key=key)
    lines = [header, "|" + "---|" * (header.count("|") - 1)]
    for label, rows, dropped in groups:
        lines.append(stats_row(label, stats(rows, dropped, random_applies)))
    return lines


def _dropped(days: list[dict[str, str]], asset_type: str, year: int | None = None) -> int:
    return sum(
        int(row["dropped"] or 0) for row in days
        if row["asset_type"] == asset_type and (year is None or row["decision_day"][:4] == str(year))
    )


def yearly(signals, days, asset_type: str, period: str) -> list[tuple[str, list, int]]:
    rows = [r for r in signals if r["asset_type"] == asset_type and r["period"] == period]
    years = sorted({int(r["decision_day"][:4]) for r in rows} | {
        int(d["decision_day"][:4]) for d in days if d["asset_type"] == asset_type and int(d["dropped"] or 0)
    })
    groups = [(str(y), [r for r in rows if r["decision_day"][:4] == str(y)], _dropped(days, asset_type, y))
              for y in years]
    groups.append(("Toplam", rows, _dropped(days, asset_type)))
    return groups


def interval_table(verdict: ClassVerdict) -> list[str]:
    lines = [
        "| Hesap | Hüküm | Ölçüt | n | Ortalama fark (puan) | Haftalık aralık | Aylık aralık | Kullanılan |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for variant in [verdict.main, *verdict.sensitivities]:
        for label, metric in (("rastgele", variant.random), ("mevduat", variant.deposit)):
            def show(interval):
                return "-" if interval is None else f"{num(interval.low, 3, True)} / {num(interval.high, 3, True)}"

            lines.append(
                f"| {VARIANT_LABELS.get(variant.name, variant.name)} | {VERDICT_NAMES[variant.verdict]} | "
                f"{label} | {metric.n} | {num(metric.mean, 3, True)} | {show(metric.weekly)} | "
                f"{show(metric.monthly)} | {INTERVAL_LABELS.get(metric.used_name, metric.used_name or '-')} |"
            )
    return lines


def years_table(verdict: ClassVerdict) -> list[str]:
    lines = ["| Yıl | Resmi sonuç | Rastgele ölçütü n | Ortalama fark (puan) | Sayıldı (≥ 10) | Pozitif |",
             "|---|---|---|---|---|---|"]
    for year in verdict.main.years:
        lines.append(f"| {year.year} | {year.results} | {year.random_n} | {num(year.random_mean, 3, True)} | "
                     f"{'evet' if year.counted else 'hayır'} | {'evet' if year.positive else 'hayır'} |")
    return lines


def known_biases(path: Path = BACKTEST_MD) -> str:
    """BACKTEST.md §11, olduğu gibi (başlık dahil, sonraki '## ' başlığına kadar)."""
    text = path.read_text(encoding="utf-8")
    start = text.index("## 11.")
    end = text.find("\n## ", start + 1)
    return text[start: end if end != -1 else len(text)].rstrip() + "\n"


def render(hukum: Path, bilgi: Path | None, verdicts: list[ClassVerdict], kind: str) -> str:
    if kind not in (PROVA, GERCEK):
        raise BundleError("rapor türü (prova / gerçek) belirlenemedi; rapor yazılmadı")
    by_class = {v.asset_type: v for v in verdicts}
    stock_signals = read_rows(hukum / "bist_hukum" / "signals.csv")
    stock_days = read_rows(hukum / "bist_hukum" / "days.csv")
    crypto_signals = read_rows(hukum / "kripto_hukum" / "signals.csv")
    crypto_days = read_rows(hukum / "kripto_hukum" / "days.csv")
    if kind == PROVA:
        parts = [f"# {PROVA_BANNER} · {TITLE}", "", "## Özet", "", f"**{PROVA_BANNER}**", ""]
    else:
        parts = [f"# {TITLE}", "", "## Özet", ""]
    parts += [f"{index}. {line}" for index, line in enumerate(plain_summary(by_class), start=1)]
    parts += ["", "## Hüküm", ""]
    for asset_type in ("stock", "crypto"):
        verdict = by_class[asset_type]
        parts += [f"### {CLASS_NAMES[asset_type]}: {VERDICT_NAMES[verdict.verdict]}", ""]
        parts += [f"- {readable(reason)}" for reason in verdict.reasons] + [""]
        parts += [f"Resmi sonuç {verdict.main.results}; rastgele ortalaması olmadığı için rastgele "
                  f"ölçütünden düşen {verdict.main.random_dropped}; mevduatı hesaplanabilen "
                  f"{verdict.main.deposit.n}.", ""]
        jumps = next((s for s in verdict.sensitivities if s.name == "sicrama_10_5"), None)
        if jumps is not None:
            parts += [f"Sıçrama duyarlılığında çıkarılan resmi sonuç: {verdict.main.results - jumps.results} "
                      f"(kalan {jumps.results}).", ""]
        parts += interval_table(verdict) + [""]
        parts += ["Yıl kararlılığı (ana hesap):", ""] + years_table(verdict) + [""]
        if verdict.silver is not None:
            silver = verdict.silver
            parts += [f"Gümüşün ilk 5 kesimini değiştirdiği gün: {silver.changed_days}; hisse sinyali çıkan "
                      f"gün: {silver.stock_signal_days}; pay %{num(silver.pct)} "
                      f"({'%5 sınırını AŞIYOR' if silver.exceeds else '%5 sınırını aşmıyor'}).", ""]
    parts += ["## Tablolar (sınıf ve yıl bazında; kural bazında değil)", ""]
    for label, signals, days, asset_type in (
        ("Hisse, hüküm dönemi", stock_signals, stock_days, "stock"),
        ("Kripto, hüküm dönemi", crypto_signals, crypto_days, "crypto"),
    ):
        parts += [f"### {label}", ""] + stats_table("Yıl", yearly(signals, days, asset_type, "hukum")) + [""]
    parts += ["## Yalnız bilgi (hükme girmez)", "", "### 2026 öncesi ve 2026", ""]
    split = []
    for asset_type, signals in (("stock", stock_signals), ("crypto", crypto_signals)):
        rows = [r for r in signals if r["asset_type"] == asset_type and r["period"] == "hukum"]
        split.append((f"{CLASS_NAMES[asset_type]} 2026 öncesi", [r for r in rows if r["decision_day"] < "2026"], 0))
        split.append((f"{CLASS_NAMES[asset_type]} 2026", [r for r in rows if r["decision_day"] >= "2026"], 0))
    parts += stats_table("Dilim", split) + [""]
    parts += ["### Gümüş (BIST hüküm birimi, hüküm verilmez)", ""]
    parts += stats_table("Yıl", yearly(stock_signals, stock_days, "commodity", "bilgi"), random_applies=False)
    parts += ["", SILVER_RANDOM_NOTE, ""]
    if bilgi is None:
        parts += ["### BIST bilgi birimi (2012-2020)", "", "Bilgi birimi çalışmadı ya da çıktısı yok.", ""]
    else:
        info_signals = read_rows(bilgi / "bist_bilgi" / "signals.csv")
        info_days = read_rows(bilgi / "bist_bilgi" / "days.csv")
        parts += ["### BIST bilgi birimi (2012-2020), hisse", ""]
        parts += stats_table("Yıl", yearly(info_signals, info_days, "stock", "bilgi")) + [""]
        parts += ["### BIST bilgi birimi, gümüş", ""]
        parts += stats_table("Yıl", yearly(info_signals, info_days, "commodity", "bilgi"), random_applies=False)
        parts += ["", SILVER_RANDOM_NOTE, ""]
    parts += [
        "Notlar: \"Endeksi yenme\" canlı başarı tanımıdır (net > 0 ve net > kıyas; kıyası olmayan "
        "başarısız sayılır). Düşüş, tutma süresindeki en düşük noktanın girişe göre yüzdesidir. "
        "Ayrıntı: birim klasörlerindeki signals.csv, days.csv, randoms.csv; verdict.json; run_manifest.json.",
        "",
        "## Bilinen yanlılıklar (docs/BACKTEST.md §11, olduğu gibi)",
        "",
    ]
    return "\n".join(parts) + "\n" + known_biases()


def write_report(hukum: Path, bilgi: Path | None, out: Path, *, summary: bool) -> str:
    kind = report_kind(hukum)
    verdicts = check_verdict(hukum)
    text = render(hukum, bilgi, verdicts, kind)
    write_text_lf(out / "report.md", text)
    path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary and path:
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    return text
