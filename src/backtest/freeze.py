"""F3-e veri dondurma: gerçek (indirme) ya da prova (sentetik) paket.

Sinyal, puan ya da getiri HESAPLAMAZ: motor, ölçüm, seçim ve puanlama modülleri burada
içe aktarılmaz (tests/test_backtest_freeze.py denetler). Yalnız veri indirir, sabit
kesimde keser, kalite özetini (probe.inspect_series) ve dosya özetlerini yazar.

Kesim (BACKTEST.md Değişiklik kaydı, F3-e): bütün seriler ve mevduat için 2026-12-22
dahil; başlangıç tam geçmiş (Yahoo period=max, Binance en eski). Kesimden sonraki mumlar
atılır, böylece indirme günü değişse de kapsam aynı kalır. Gerçek dondurma, XU100 ve
BTC/TRY'de kesimden en az 2 gün sonraki mumu görmeden paket yazmaz (kesim mumları
kesinleşmiş olsun).

Bir seri alınamazsa ya da son karar gününün ufku kesim içinde tamamlanmıyorsa paket
YAZILMAZ, koşu kırmızı biter (kısmi paket yok).

Çalıştırma: python -m src.backtest.freeze --mode prova|gercek --out frozen_out
Çıktı: frozen_out/bundle/ (paket), frozen_out/frozen.json (commit edilecek beklenen özet),
frozen_out/quality.md; GITHUB_STEP_SUMMARY varsa özet oraya da.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from src.backtest.bundle import (
    RUN_INFO,
    UniverseEntry,
    check_bundle,
    csv_text,
    expected_document,
    json_text,
    raw_symbols,
    write_bundle,
    write_text_lf,
)
from src.config import SILVER_FUTURES_SYMBOL, SILVER_SYMBOL, USDTRY_SYMBOL, XU100_SYMBOL
from src.data.commodities import silver_gram_candles
from src.data.types import Candle

CUTOFF = date(2026, 12, 22)
LAST_DECISION_DAY = date(2026, 11, 20)
STOCK_HORIZON_BARS = 20  # config.STOCK_HORIZONS son ufku (hisse ve gümüş)
CRYPTO_HORIZON_DAYS = 30  # config.CRYPTO_HORIZONS son ufku
DEPOSIT_MAX_AGE_DAYS = 21  # measure.DEPOSIT_RATE_MAX_AGE_DAYS
FRESH_DAYS = 2
CRYPTO_REFERENCE = "BTC/TRY"


class FreezeError(RuntimeError):
    pass


def truncate(candles: list[Candle], cutoff: date = CUTOFF) -> list[Candle]:
    return sorted((c for c in candles if c.date <= cutoff), key=lambda c: c.date)


def truncate_rates(rates: list[tuple[date, Decimal]], cutoff: date = CUTOFF) -> list[tuple[date, Decimal]]:
    return sorted(item for item in rates if item[0] <= cutoff)


def _bars_after(dates: list[date], day: date) -> list[date]:
    return [d for d in dates if d > day]


def horizon_problems(data, cutoff: date = CUTOFF, last_day: date = LAST_DECISION_DAY) -> list[str]:
    """Son karar gününün resmi ufku kesim içinde tamam mı? Yalnız tarih sayar (getiri yok).

    data: .series (sembol → .dates) ve .rates. Kaynak seriler: XU100 (hisse seansı), gram
    gümüş (varsa), BTC/TRY (kripto takvim günü); mevduat 21 gün yaş sınırı.
    """
    problems: list[str] = []
    needed: list[date] = []
    series = data.series
    for symbol in (XU100_SYMBOL, SILVER_SYMBOL):
        if symbol not in series:
            if symbol == XU100_SYMBOL:
                problems.append("XU100 yok")
            continue
        after = [d for d in _bars_after(series[symbol].dates, last_day) if d <= cutoff]
        if len(after) < STOCK_HORIZON_BARS:
            problems.append(f"{symbol}: son karar gününden sonra {len(after)} mum (gereken {STOCK_HORIZON_BARS})")
        else:
            needed.append(after[STOCK_HORIZON_BARS - 1])
    if CRYPTO_REFERENCE in series:
        target = last_day + timedelta(days=CRYPTO_HORIZON_DAYS)
        if target > cutoff or target not in set(series[CRYPTO_REFERENCE].dates):
            problems.append(f"{CRYPTO_REFERENCE}: {target.isoformat()} mumu yok")
        else:
            needed.append(target)
    if needed:
        latest = max(needed)
        observed = [day for day, _ in data.rates if day <= latest]
        if not observed or (latest - max(observed)).days > DEPOSIT_MAX_AGE_DAYS:
            problems.append(f"mevduat: {latest.isoformat()} için {DEPOSIT_MAX_AGE_DAYS} günden taze gözlem yok")
    return problems


# --- kaynaklar ---------------------------------------------------------------------------


@dataclass
class Sources:
    universe: Callable[[], list[UniverseEntry]]
    yahoo: Callable[[str], list[Candle]]
    binance: Callable[[str], list[Candle]]
    deposit: Callable[[], tuple[str, list[tuple[date, Decimal]]]]


def real_universe() -> list[UniverseEntry]:
    from src.backtest.probe import load_universe

    return [UniverseEntry(item.symbol, item.asset_type, item.role) for item in load_universe()]


def real_sources() -> Sources:
    from src.backtest import probe

    return Sources(real_universe, probe.fetch_yahoo_max, probe.fetch_binance_all, probe.fetch_deposit_all)


def quality_text(universe: list[UniverseEntry], series: dict[str, list[Candle]]) -> tuple[str, list]:
    """quality.csv metni ve raporlar (kesilmiş seriler; gram gümüş kurulmuş)."""
    from src.backtest.probe import inspect_series

    reports = []
    for item in universe:
        if item.symbol == SILVER_SYMBOL:
            candles = silver_gram_candles(series[SILVER_FUTURES_SYMBOL], series[USDTRY_SYMBOL])
            source = "SI=F × USDTRY=X"
        else:
            candles = series[item.symbol]
            source = "binance" if item.asset_type == "crypto" else "yahoo"
        reports.append(inspect_series(candles, symbol=item.symbol, asset_type=item.asset_type,
                                      role=item.role, source=source))
    for symbol in (SILVER_FUTURES_SYMBOL,):
        if symbol in series and all(item.symbol != symbol for item in universe):
            reports.append(inspect_series(series[symbol], symbol=symbol, asset_type="commodity",
                                          role="girdi", source="yahoo"))
    rows = [report.row() for report in reports]
    columns = tuple(rows[0]) if rows else ("symbol",)
    return csv_text(columns, [tuple(row[c] for c in columns) for row in rows]), reports


def download(sources: Sources, universe: list[UniverseEntry], *, check_fresh: bool,
             cutoff: date = CUTOFF) -> tuple[dict[str, list[Candle]], str, list[tuple[date, Decimal]]]:
    """Ham serileri indirir ve keser. Bir seri bile alınamazsa FreezeError (paket yok)."""
    kinds = {item.symbol: item.asset_type for item in universe}
    series: dict[str, list[Candle]] = {}
    failures: list[str] = []
    for symbol in raw_symbols(universe):
        try:
            candles = sources.binance(symbol) if kinds.get(symbol) == "crypto" else sources.yahoo(symbol)
        except Exception as exc:  # noqa: BLE001 - kaynak hatası; sonra toplu durulur
            failures.append(f"{symbol}: {type(exc).__name__}")
            continue
        if not candles:
            failures.append(f"{symbol}: boş seri")
            continue
        dates = [c.date for c in candles]
        if len(set(dates)) != len(dates):
            failures.append(f"{symbol}: tekrar eden tarih")
            continue
        if check_fresh and symbol in (XU100_SYMBOL, CRYPTO_REFERENCE) and max(dates) < cutoff + timedelta(days=FRESH_DAYS):
            failures.append(f"{symbol}: kesimden {FRESH_DAYS} gün sonrası mumu yok (son {max(dates).isoformat()})")
            continue
        series[symbol] = truncate(candles, cutoff)
    try:
        label, rates = sources.deposit()
    except Exception as exc:  # noqa: BLE001
        failures.append(f"mevduat: {type(exc).__name__}")
        label, rates = "", []
    if failures:
        raise FreezeError("veri eksik, paket yazılmadı: " + "; ".join(failures))
    return series, label, truncate_rates(rates, cutoff)


def freeze(out: Path, sources: Sources, *, mode: str, check_fresh: bool, cutoff: date = CUTOFF,
           last_day: date = LAST_DECISION_DAY) -> dict:
    """Paketi out/bundle'a yazar, doğrular; frozen.json belgesini döner."""
    universe = sources.universe()
    series, label, rates = download(sources, universe, check_fresh=check_fresh, cutoff=cutoff)
    quality, _reports = quality_text(universe, series)
    folder = out / "bundle"
    write_bundle(folder, mode=mode, cutoff=cutoff, universe=universe, series=series, deposit=rates,
                  quality=quality, deposit_label=label)
    document = expected_document(folder)
    check_bundle(folder, document, universe=universe,
                 horizon_check=lambda view, cut: horizon_problems(view, cut, last_day))
    return document


def _commit() -> str:
    sha = os.environ.get("GITHUB_SHA", "").strip()
    if sha:
        return sha
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except Exception:  # noqa: BLE001
        return "bilinmiyor"


def summary_markdown(document: dict, quality_csv: Path, mode: str) -> str:
    import csv

    with quality_csv.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    by_type: dict[str, list[dict]] = {}
    for row in rows:
        by_type.setdefault(row["asset_type"] + (" (girdi)" if row["role"] == "girdi" else ""), []).append(row)
    lines = [
        f"## Veri dondurma ({'PROVA, sentetik' if mode == 'prova' else 'GERÇEK'})",
        "",
        f"Kesim {document['cutoff']} (dahil). Sinyal, puan ya da getiri hesaplanmadı.",
        "",
        "| Sınıf | Seri | İlk mum (en eski) | Son mum (en geç) | Sıçrama içeren | Geçersiz mum içeren |",
        "|---|---|---|---|---|---|",
    ]
    for kind, items in sorted(by_type.items()):
        firsts = sorted(r["first_date"] for r in items if r["first_date"])
        lasts = sorted(r["last_date"] for r in items if r["last_date"])
        lines.append(
            f"| {kind} | {len(items)} | {firsts[0] if firsts else '-'} | {lasts[-1] if lasts else '-'} | "
            f"{sum(int(r['jumps'] or 0) > 0 for r in items)} | {sum(int(r['invalid_bars'] or 0) > 0 for r in items)} |"
        )
    lines += [
        "",
        f"Paket özeti (data_manifest.json sha256): `{document['bundle_sha256']}`",
        "",
        f"Dosya sayısı: {len(document['files'])}. Dosya özetleri frozen.json'da.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="F3-e veri dondurma (getiri yok)")
    parser.add_argument("--mode", choices=("prova", "gercek"), required=True)
    parser.add_argument("--out", default="frozen_out")
    parser.add_argument("--expect", help="prova: üretilen paket bu belgeyle (prova_frozen.json) aynı olmalı")
    args = parser.parse_args(argv)
    if args.mode == "gercek" and os.environ.get("ONAY", "") != "GERCEK DONDURMA":
        print("gerçek dondurma için onay metni tam olarak 'GERCEK DONDURMA' olmalı", file=sys.stderr)
        return 1
    out = Path(args.out)
    started = datetime.now(UTC)
    clock = time.monotonic()
    if args.mode == "gercek":
        if started.date() < CUTOFF + timedelta(days=FRESH_DAYS):
            print(f"gerçek dondurma {CUTOFF + timedelta(days=FRESH_DAYS)} öncesinde yapılamaz", file=sys.stderr)
            return 1
        sources = real_sources()
    else:
        from src.backtest.synth import prova_sources

        sources = prova_sources()
    try:
        document = freeze(out, sources, mode=args.mode, check_fresh=args.mode == "gercek")
    except Exception as exc:  # noqa: BLE001
        print(f"dondurma durdu: {exc}", file=sys.stderr)
        return 1
    if args.expect:
        import json

        expected = json.loads(Path(args.expect).read_text(encoding="utf-8"))
        if (expected.get("bundle_sha256"), expected.get("files")) != (document["bundle_sha256"], document["files"]):
            print("prova paketi beklenen özetle (prova_frozen.json) aynı değil", file=sys.stderr)
            return 1
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    frozen = {
        **({"freeze_run_id": int(run_id)} if run_id.isdigit() else {}),
        "freeze_commit": _commit(),
        "artifact": "backtest-frozen" if args.mode == "gercek" else "prova-frozen",
        **document,
    }
    write_text_lf(out / "frozen.json", json_text(frozen))
    write_text_lf(out / "bundle" / RUN_INFO, json_text({
        "started_utc": started.isoformat(timespec="seconds"),
        "elapsed_seconds": round(time.monotonic() - clock, 1),
        "commit": frozen["freeze_commit"],
        "mode": args.mode,
    }))
    markdown = summary_markdown(document, out / "bundle" / "quality.csv", args.mode)
    write_text_lf(out / "quality.md", markdown)
    summary = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary:
        with open(summary, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(markdown)
    print(f"dondurma bitti: {len(document['files'])} dosya, paket {document['bundle_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
