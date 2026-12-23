"""F3-a veri yoklaması: geriye dönük test için veri var mı, ne kalitede?

Getiri, sinyal ya da puan HESAPLAMAZ; yalnız veri varlığı ve kalitesi. Canlı
veritabanına bağlanmaz (workflow'a veritabanı adresi verilmez). Bir kaynak alınamazsa
koşu durmaz, satıra "alınamadı" yazılır.

Çalıştırma: python -m src.backtest.probe --out probe_out
Çıktı: probe.md, probe.csv, manifest.json; GITHUB_STEP_SUMMARY varsa özet oraya da.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import subprocess
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from src.config import (
    BENCHMARK_SYMBOLS,
    GOLD_FUTURES_SYMBOL,
    GOLD_SYMBOL,
    MIN_HISTORY_BARS,
    SILVER_FUTURES_SYMBOL,
    SILVER_SYMBOL,
    USDTRY_SYMBOL,
    XU100_SYMBOL,
    assets_csv_path,
)
from src.data.types import Candle
from src.validation.calendar import is_session_day
from src.validation.quality import _jump_limit

logger = logging.getLogger(__name__)

# Kıyas ve hesap girdileri: evrende değil, ama test bunlara muhtaç.
INPUT_SYMBOLS = (XU100_SYMBOL, USDTRY_SYMBOL, SILVER_FUTURES_SYMBOL)
# 27.07.2020: Borsa İstanbul endeksleri 100'e bölündü; Yahoo'da sıçrama görünüyor mu?
XU100_SPLIT_WINDOW = (date(2020, 7, 20), date(2020, 8, 3))
BINANCE_PAGE = 1000
TOP_JUMPS = 3
DEPOSIT_START = "01-01-2000"


@dataclass(frozen=True)
class UniverseItem:
    symbol: str
    asset_type: str
    role: str  # "evren" | "girdi"


def load_universe(path: Path | None = None) -> list[UniverseItem]:
    """Evren = canlı taramanın taradığı varlıklar: aktif ve kıyas olmayanlar
    (runner._scan: list_active(...) if not is_benchmark). Endeks, kur, vadeli
    ve pasif satırlar evrene girmez; gerekenler ayrıca "girdi" olarak yoklanır."""
    from src.data.seed import to_storage_symbol

    items: list[UniverseItem] = []
    with (path or assets_csv_path()).open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            asset_type = row["tür"].strip()
            symbol = to_storage_symbol(row["kod"], asset_type)
            active = row.get("aktif", "").strip() == "1"
            if active and symbol not in BENCHMARK_SYMBOLS:
                items.append(UniverseItem(symbol, asset_type, "evren"))
    for symbol in INPUT_SYMBOLS:
        items.append(UniverseItem(symbol, "stock" if symbol == XU100_SYMBOL else "commodity", "girdi"))
    return items


@dataclass
class SeriesReport:
    symbol: str
    asset_type: str
    role: str
    source: str
    status: str  # "tamam" | "alınamadı"
    reason: str = ""
    first_date: str = ""
    last_date: str = ""
    bars: int = 0
    missing_days: int = 0
    missing_basis: str = ""
    duplicate_dates: int = 0
    invalid_bars: int = 0
    zero_volume_bars: int = 0
    jump_limit_pct: str = ""
    jumps: int = 0
    top_jumps: list[str] = field(default_factory=list)
    first_decision_date: str = ""

    def row(self) -> dict:
        data = asdict(self)
        data["top_jumps"] = "; ".join(self.top_jumps)
        return data


def _expected_day(day: date, basis: str) -> bool:
    if basis == "takvim":
        return True
    if basis == "hafta içi":
        return day.weekday() < 5
    return is_session_day(day)


def missing_basis(symbol: str, asset_type: str) -> str:
    """Eksik gün tabanı: BIST mumu TR seans günü, kripto her gün, ABD vadeli/kur hafta içi."""
    if asset_type == "crypto":
        return "takvim"
    if asset_type == "stock":
        return "seans"
    return "hafta içi"


def inspect_series(
    candles: list[Candle], *, symbol: str, asset_type: str, role: str, source: str
) -> SeriesReport:
    """Saf: mum listesinin kapsam ve kalite özeti. Getiri hesaplamaz."""
    report = SeriesReport(symbol=symbol, asset_type=asset_type, role=role, source=source, status="tamam")
    if not candles:
        report.status = "alınamadı"
        report.reason = "boş seri"
        return report
    ordered = sorted(candles, key=lambda candle: candle.date)
    dates = [candle.date for candle in ordered]
    unique = sorted(set(dates))
    report.duplicate_dates = len(dates) - len(unique)
    report.first_date = unique[0].isoformat()
    report.last_date = unique[-1].isoformat()
    report.bars = len(unique)
    basis = missing_basis(symbol, asset_type)
    report.missing_basis = basis
    present = set(unique)
    day = unique[0]
    while day <= unique[-1]:
        if day not in present and _expected_day(day, basis):
            report.missing_days += 1
        day += timedelta(days=1)
    for candle in ordered:
        prices = (candle.open, candle.high, candle.low, candle.close)
        if any(not value.is_finite() or value <= 0 for value in prices) or not (
            candle.low <= min(candle.open, candle.close) and max(candle.open, candle.close) <= candle.high
        ):
            report.invalid_bars += 1
        if candle.volume <= 0:
            report.zero_volume_bars += 1
    limit = _jump_limit("commodity" if symbol in (SILVER_SYMBOL, SILVER_FUTURES_SYMBOL, USDTRY_SYMBOL) else asset_type)
    report.jump_limit_pct = format(limit * 100, "f")
    moves: list[tuple[Decimal, date]] = []
    for previous, current in zip(ordered, ordered[1:], strict=False):
        if previous.close > 0 and current.close > 0:
            change = current.close / previous.close - 1
            if abs(change) > limit:
                moves.append((change, current.date))
    report.jumps = len(moves)
    moves.sort(key=lambda item: abs(item[0]), reverse=True)
    report.top_jumps = [f"{day.isoformat()} {change * 100:+.1f}%" for change, day in moves[:TOP_JUMPS]]
    if len(unique) >= MIN_HISTORY_BARS:
        report.first_decision_date = unique[MIN_HISTORY_BARS - 1].isoformat()
    return report


def failed(item: UniverseItem, source: str, reason: str) -> SeriesReport:
    return SeriesReport(
        symbol=item.symbol, asset_type=item.asset_type, role=item.role, source=source,
        status="alınamadı", reason=reason[:200],
    )


def xu100_split_note(candles: list[Candle]) -> str:
    """2020 endeks bölünmesi Yahoo serisinde ×100 sıçrama olarak duruyor mu?"""
    start, end = XU100_SPLIT_WINDOW
    window = sorted((c for c in candles if start <= c.date <= end), key=lambda c: c.date)
    if len(window) < 2:
        return "XU100 2020 bölünmesi: pencerede mum yok, kontrol edilemedi"
    ratios = [
        (cur.close / prev.close, cur.date)
        for prev, cur in zip(window, window[1:], strict=False)
        if prev.close > 0 and cur.close > 0
    ]
    if not ratios:
        return "XU100 2020 bölünmesi: kontrol edilemedi"
    # En büyük oynama hem yukarı (×100) hem aşağı (÷100) için aynı ölçüyle seçilir.
    ratio, day = max(ratios, key=lambda item: max(item[0], 1 / item[0]))
    if ratio < Decimal("0.2") or ratio > Decimal("5"):
        return f"XU100 2020 bölünmesi: SERİDE KIRILMA VAR ({day.isoformat()} oran {ratio:.4f}); dönem bu tarihten sonra başlamalı"
    return f"XU100 2020 bölünmesi: seride kırılma görünmüyor (pencerede en büyük günlük oran {ratio:.4f}, {day.isoformat()})"


# --- Kaynaklar (testlerde değiştirilir) ------------------------------------------------


def fetch_yahoo_max(symbol: str) -> list[Candle]:
    import yfinance as yf

    from src.data.retry import with_retry
    from src.data.stocks import candles_from_ohlcv_frame, extract_symbol_frame

    raw = with_retry(
        lambda: yf.download(
            tickers=[symbol], period="max", interval="1d", auto_adjust=True,
            progress=False, group_by="ticker", threads=False,
        )
    )
    return candles_from_ohlcv_frame(extract_symbol_frame(raw, symbol))


def fetch_binance_all(symbol: str) -> list[Candle]:
    """data-api.binance.vision günlük mumları, en eskiden bugüne sayfalayarak."""
    from src.data.crypto import BINANCE_KLINES_URL, _get, _parse_rows, pair_id

    rows: list[list] = []
    start = 0
    for _page in range(20):
        payload = _get(
            BINANCE_KLINES_URL,
            {"symbol": pair_id(symbol), "interval": "1d", "startTime": start, "limit": BINANCE_PAGE},
        ).json()
        if not isinstance(payload, list) or not payload:
            break
        rows.extend(payload)
        if len(payload) < BINANCE_PAGE:
            break
        start = int(payload[-1][0]) + 1
    if not rows:
        raise RuntimeError("Binance mum dönmedi")
    return _parse_rows(rows, source="binance")


def fetch_deposit_all() -> tuple[str, list[tuple[date, Decimal]]]:
    """EVDS mevduat serisi 2000'den; veritabanına yazmaz. Anahtar loglanmaz."""
    from src.data.evds import SERIES, _fetch, describe_series, parse_observations, series_accepted

    key = os.environ.get("EVDS_API_KEY", "").strip()
    if not key:
        raise RuntimeError("EVDS anahtarı yok")
    meta = _fetch(f"serieList/type=json&code={SERIES}", key, kind="serieList")
    name, frequency = describe_series(meta)
    if not series_accepted(name, frequency):
        raise RuntimeError(f"seri doğrulanamadı (ad={name or '-'}, frekans={frequency or '-'})")
    end = datetime.now(UTC).strftime("%d-%m-%Y")
    payload = _fetch(
        f"series={SERIES}&startDate={DEPOSIT_START}&endDate={end}&type=json",
        key, kind="series", span=f"{DEPOSIT_START}..{end}",
    )
    return f"{name} / {frequency}", parse_observations(payload)


def deposit_report(observations: list[tuple[date, Decimal]]) -> dict:
    if not observations:
        return {"status": "alınamadı", "reason": "boş seri"}
    ordered = sorted(observations)
    gaps = [
        (later[0] - earlier[0]).days
        for earlier, later in zip(ordered, ordered[1:], strict=False)
    ]
    long_gaps = [
        f"{earlier[0].isoformat()}→{later[0].isoformat()}"
        for earlier, later in zip(ordered, ordered[1:], strict=False)
        if (later[0] - earlier[0]).days > 21
    ]
    return {
        "status": "tamam",
        "first_date": ordered[0][0].isoformat(),
        "last_date": ordered[-1][0].isoformat(),
        "observations": len(ordered),
        "max_gap_days": max(gaps) if gaps else 0,
        "gaps_over_21_days": long_gaps[:10],
        "gaps_over_21_days_count": len(long_gaps),
    }


# --- Koşu ---------------------------------------------------------------------------


@dataclass
class Sources:
    yahoo: Callable[[str], list[Candle]] = fetch_yahoo_max
    binance: Callable[[str], list[Candle]] = fetch_binance_all
    deposit: Callable[[], tuple[str, list[tuple[date, Decimal]]]] = fetch_deposit_all


def probe(universe: list[UniverseItem], sources: Sources) -> tuple[list[SeriesReport], dict]:
    """Her varlığı ayrı dener; biri düşerse diğerleri sürer."""
    from src.data.commodities import silver_gram_candles

    reports: list[SeriesReport] = []
    cache: dict[str, list[Candle]] = {}
    extra: dict = {}

    def yahoo(symbol: str) -> list[Candle]:
        if symbol not in cache:
            cache[symbol] = sources.yahoo(symbol)
        return cache[symbol]

    for item in universe:
        try:
            if item.asset_type == "crypto":
                source, candles = "binance", sources.binance(item.symbol)
            elif item.symbol == SILVER_SYMBOL:
                source = "yahoo SI=F × USDTRY=X"
                candles = silver_gram_candles(yahoo(SILVER_FUTURES_SYMBOL), yahoo(USDTRY_SYMBOL))
            else:
                source, candles = "yahoo", yahoo(item.symbol)
        except Exception as exc:
            logger.warning("%s alınamadı: %s", item.symbol, type(exc).__name__)
            reports.append(failed(item, "binance" if item.asset_type == "crypto" else "yahoo", f"{type(exc).__name__}: {exc}"))
            continue
        report = inspect_series(candles, symbol=item.symbol, asset_type=item.asset_type, role=item.role, source=source)
        reports.append(report)
        if item.symbol == XU100_SYMBOL and candles:
            extra["xu100_split"] = xu100_split_note(candles)
    if "xu100_split" not in extra:
        extra["xu100_split"] = "XU100 2020 bölünmesi: XU100 alınamadı, kontrol edilemedi"
    try:
        label, observations = sources.deposit()
        extra["deposit"] = {"series": label, **deposit_report(observations)}
    except Exception as exc:
        extra["deposit"] = {"status": "alınamadı", "reason": f"{type(exc).__name__}: {exc}"[:200]}
    return reports, extra


def _class_summary(reports: list[SeriesReport]) -> list[dict]:
    groups: dict[str, list[SeriesReport]] = {}
    for report in reports:
        if report.role != "evren":
            continue
        groups.setdefault(report.asset_type, []).append(report)
    labels = {"stock": "Hisse", "commodity": "Gümüş", "crypto": "Kripto"}
    rows = []
    for asset_type in ("stock", "commodity", "crypto"):
        group = groups.get(asset_type, [])
        ok = [r for r in group if r.status == "tamam"]
        firsts = sorted(r.first_date for r in ok)
        decisions = sorted(r.first_decision_date for r in ok if r.first_decision_date)
        rows.append({
            "sınıf": labels[asset_type],
            "varlık": len(group),
            "alınan": len(ok),
            "alınamadı": len(group) - len(ok),
            "en eski ilk mum": firsts[0] if firsts else "-",
            "medyan ilk mum": firsts[len(firsts) // 2] if firsts else "-",
            "en geç ilk mum": firsts[-1] if firsts else "-",
            "medyan ilk karar günü (250 mum)": decisions[len(decisions) // 2] if decisions else "-",
            "sıçrama içeren varlık": sum(1 for r in ok if r.jumps),
            "geçersiz mum içeren varlık": sum(1 for r in ok if r.invalid_bars),
        })
    return rows


def _table(rows: list[dict]) -> str:
    if not rows:
        return "_(satır yok)_\n"
    headers = list(rows[0])
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    for row in rows:
        lines.append("| " + " | ".join(str(row[h]) for h in headers) + " |")
    return "\n".join(lines) + "\n"


def summary_markdown(reports: list[SeriesReport], extra: dict, started: str, elapsed: float) -> str:
    inputs = [
        {
            "girdi": r.symbol, "durum": r.status if r.status == "tamam" else f"alınamadı ({r.reason})",
            "ilk mum": r.first_date or "-", "son mum": r.last_date or "-", "mum": r.bars,
            "eksik gün": f"{r.missing_days} ({r.missing_basis})" if r.status == "tamam" else "-",
            "sıçrama": r.jumps, "en büyükler": "; ".join(r.top_jumps) or "-",
        }
        for r in reports if r.role == "girdi"
    ]
    failures = [f"- {r.symbol}: {r.reason}" for r in reports if r.status != "tamam"]
    deposit = extra.get("deposit", {})
    deposit_line = (
        f"{deposit.get('series', '')}: ilk {deposit.get('first_date')}, son {deposit.get('last_date')}, "
        f"{deposit.get('observations')} gözlem, en uzun boşluk {deposit.get('max_gap_days')} gün, "
        f"21 günden uzun boşluk {deposit.get('gaps_over_21_days_count')}"
        if deposit.get("status") == "tamam"
        else f"alınamadı ({deposit.get('reason', '')})"
    )
    parts = [
        "# F3-a veri yoklaması",
        "",
        f"Başlangıç (UTC): {started} · süre {elapsed:.0f} sn. Getiri, sinyal ya da puan hesaplanmadı.",
        "",
        "## Evren (aktif, kıyas olmayan)",
        "",
        _table(_class_summary(reports)),
        "## Kıyas ve hesap girdileri",
        "",
        _table(inputs),
        f"- {extra.get('xu100_split', '')}",
        f"- Mevduat (EVDS): {deposit_line}",
        "",
        "## Alınamayanlar",
        "",
        "\n".join(failures) if failures else "_(yok)_",
        "",
        "Ayrıntı: probe.csv (varlık başına satır), manifest.json.",
        "",
    ]
    return "\n".join(parts)


def _commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except Exception:
        return os.environ.get("GITHUB_SHA", "bilinmiyor")


def write_outputs(out: Path, reports: list[SeriesReport], extra: dict, started: str, elapsed: float) -> str:
    out.mkdir(parents=True, exist_ok=True)
    rows = [report.row() for report in reports]
    with (out / "probe.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["symbol"])
        writer.writeheader()
        writer.writerows(rows)
    markdown = summary_markdown(reports, extra, started, elapsed)
    (out / "probe.md").write_text(markdown, encoding="utf-8")
    manifest = {
        "kind": "F3-a veri yoklaması",
        "started_utc": started,
        "elapsed_seconds": round(elapsed, 1),
        "commit": _commit(),
        "universe": sum(1 for r in reports if r.role == "evren"),
        "inputs": [r.symbol for r in reports if r.role == "girdi"],
        "failed": [r.symbol for r in reports if r.status != "tamam"],
        "extra": extra,
        "excluded_from_universe": sorted({GOLD_SYMBOL, GOLD_FUTURES_SYMBOL} | set(BENCHMARK_SYMBOLS)),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(markdown)
    return markdown


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="F3-a veri yoklaması (yalnız veri, getiri yok)")
    parser.add_argument("--out", default="probe_out")
    args = parser.parse_args(argv)
    from src.logging_setup import setup_logging

    setup_logging()
    started = datetime.now(UTC).isoformat(timespec="seconds")
    clock = time.monotonic()
    reports, extra = probe(load_universe(), Sources())
    write_outputs(Path(args.out), reports, extra, started, time.monotonic() - clock)
    logger.info("yoklama bitti: %s seri, %s alınamadı", len(reports), sum(r.status != "tamam" for r in reports))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
