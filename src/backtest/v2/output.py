"""v2 ara çıktısı (docs/BACKTEST_V2.md §11): birim başına signals.csv, days.csv, randoms.csv,
manifest.json. Hüküm ve rapor (D3) bu dosyaları okur.

- Biçim deterministik: aynı veri ve tohum bayt bayt aynı dosyaları verir (süre yazılmaz,
  satırlar karar günü ve sembolle sıralı, LF satır sonu). Hücre biçimi v1 output.cell.
- Yazım bütün ya da hiç: önce yanındaki "<klasör>.yaziliyor" klasörüne yazılır, bitince
  adı değiştirilir; hata olursa geçici klasör silinir ve hata (mesajı değiştirilmeden)
  yukarı gider. Hedef klasör varsa yazılmaz.
"""

from __future__ import annotations

import csv
import json
import os
import shutil
from pathlib import Path

from src.backtest.output import cell
from src.backtest.v2.engine import Result, SignalRecord, UnitResult
from src.backtest.v2.measure import VARIANTS

BASE_COLUMNS = (
    "unit", "candidate", "period", "decision_day", "iso_year", "iso_week", "month", "quarter", "half", "year",
    "symbol", "rs", "price", "stop", "quantity", "status",
    "entry_date", "entry_price", "exit_date", "exit_price", "exit_reason",
    "net_return_pct", "net_return_pct_slip", "max_gain_pct", "max_drawdown_pct", "benchmark_return_pct",
    "deposit_return_pct", "deposit_return_pct_d1", "max_daily_close_change_pct",
    "random_count", "random_draws",
)
VARIANT_FIELDS = ("included", "random_draws_used", "random_mean_pct", "random_diff", "deposit_diff")
SIGNAL_COLUMNS = BASE_COLUMNS + tuple(f"{v.name}_{name}" for v in VARIANTS for name in VARIANT_FIELDS)
DAY_COLUMNS = (
    "unit", "decision_day", "pool", "excluded", "regime_blocked", "picks", "signals", "dropped", "random_count",
)
POOL_COLUMNS = (
    "day", "symbol", "stop", "quantity", "dropped", "times_picked", "measurable", "exit_reason",
    "net_return_pct", "net_return_pct_slip", "max_daily_close_change_pct",
)
PENDING_SUFFIX = ".yaziliyor"


def _pct(value) -> object:
    """Oran → yüzde, yuvarlanmadan."""
    return None if value is None else value * 100


def signal_record(row: SignalRecord) -> dict[str, object]:
    day = row.decision_day
    iso = day.isocalendar()
    m = row.measured
    record: dict[str, object] = {
        "unit": row.unit, "candidate": row.candidate, "period": row.period, "decision_day": day,
        "iso_year": iso.year, "iso_week": iso.week, "month": day.strftime("%Y-%m"),
        "quarter": (day.month + 2) // 3, "half": 1 if day.month <= 6 else 2, "year": day.year,
        "symbol": row.symbol, "rs": row.rs, "price": row.price, "stop": row.stop, "quantity": row.quantity,
        "status": row.status,
        "random_count": None if row.random is None else row.random.count,
        "random_draws": None if row.random is None else row.random.draws,
    }
    if m is not None and m.measurable:
        record.update({
            "entry_date": m.entry_date, "entry_price": m.entry_price, "exit_date": m.exit_date,
            "exit_price": m.exit_price, "exit_reason": m.exit_reason, "net_return_pct": m.net,
            "net_return_pct_slip": m.net_slip, "max_gain_pct": m.max_gain, "max_drawdown_pct": m.max_drawdown,
            "benchmark_return_pct": m.benchmark, "deposit_return_pct": m.deposit,
            "deposit_return_pct_d1": m.deposit_d1, "max_daily_close_change_pct": _pct(m.max_change),
        })
    for variant in VARIANTS:
        metric = row.metric(variant)
        record.update({
            f"{variant.name}_included": metric.included,
            f"{variant.name}_random_draws_used": None if row.random is None else row.random.used(variant.name),
            f"{variant.name}_random_mean_pct": metric.random_mean,
            f"{variant.name}_random_diff": metric.random_diff,
            f"{variant.name}_deposit_diff": metric.deposit_diff,
        })
    return record


def _write_csv(path: Path, columns: tuple[str, ...], rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([cell(row.get(column)) for column in columns])


def _write_json(path: Path, document: dict) -> None:
    path.write_bytes((json.dumps(document, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def write_unit(folder: Path, result: UnitResult) -> None:
    folder.mkdir(parents=True)
    signals = sorted(result.signals, key=lambda row: (row.decision_day, row.symbol))
    _write_csv(folder / "signals.csv", SIGNAL_COLUMNS, [signal_record(row) for row in signals])
    _write_csv(folder / "days.csv", DAY_COLUMNS, [
        {column: getattr(day, column) for column in DAY_COLUMNS}
        for day in sorted(result.days, key=lambda item: item.decision_day)
    ])
    _write_csv(folder / "randoms.csv", POOL_COLUMNS, [
        {
            "day": p.day, "symbol": p.symbol, "stop": p.stop, "quantity": p.quantity, "dropped": p.dropped,
            "times_picked": p.times_picked, "measurable": p.measurable, "exit_reason": p.exit_reason,
            "net_return_pct": None if p.measured is None else p.measured.net,
            "net_return_pct_slip": None if p.measured is None else p.measured.net_slip,
            "max_daily_close_change_pct": None if p.measured is None else _pct(p.measured.max_change),
        }
        for p in sorted(result.randoms, key=lambda item: (item.day, item.symbol, item.stop))
    ])
    _write_json(folder / "manifest.json", result.manifest)


def write_result(out: Path, result: Result) -> list[Path]:
    """Her birim out/<birim>/ altına; bütün ya da hiç."""
    out = Path(out)
    if out.exists():
        raise FileExistsError("çıktı klasörü zaten var")
    pending = out.with_name(out.name + PENDING_SUFFIX)
    if pending.exists():
        shutil.rmtree(pending)
    try:
        pending.mkdir(parents=True)
        for name in sorted(result.units):
            write_unit(pending / name, result.units[name])
        os.replace(pending, out)
    except BaseException:
        shutil.rmtree(pending, ignore_errors=True)
        raise
    return [out / name for name in sorted(result.units)]
