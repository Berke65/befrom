"""Geriye dönük test ara çıktısı (F3-d yazar, F3-e okur).

Birim başına bir klasör: signals.csv, days.csv, randoms.csv, manifest.json.
Biçim deterministik: aynı veri ve tohum bayt bayt aynı dosyaları verir (süre yazılmaz).
Ondalıklar format(x, "f"), tarihler ISO, boş değer boş hücre. Kural adları yazılmaz
(kural bazında başarı gösterilmez, BACKTEST.md §7).
"""

from __future__ import annotations

import csv
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from src.backtest.engine import UnitResult

SIGNAL_COLUMNS = (
    "unit", "period", "asset_type", "symbol", "decision_day", "scan_at", "signal_date",
    "iso_year", "iso_week", "month", "year",
    "score", "price", "stop", "quantity", "low_confidence",
    "measurable", "entry_date", "entry_price", "exit_date", "exit_price", "exit_reason",
    "net_return_pct", "max_gain_pct", "max_drawdown_pct", "benchmark_return_pct",
    "deposit_return_pct", "deposit_return_pct_alt", "max_daily_close_change_pct",
    "random_count", "random_draws", "random_draws_used", "random_mean_net_pct",
    "random_draws_used_ex_jump", "random_mean_net_pct_ex_jump",
)
DAY_COLUMNS = (
    "unit", "decision_day", "asset_type", "scanned", "eligible", "skipped_short", "blocked",
    "issues", "funded", "signals", "dropped", "errors", "silver_cut_changed",
)
POOL_COLUMNS = (
    "asset_type", "signal_date", "symbol", "stop", "times_picked", "measurable",
    "exit_reason", "net_return_pct", "max_daily_close_change_pct",
)


def cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return json.dumps(value, sort_keys=True, ensure_ascii=False)
    return str(value)


def signal_records(result: UnitResult) -> list[dict[str, object]]:
    records = []
    for row, measured, random in result.signals:
        iso = row.signal_date.isocalendar()
        records.append(
            {
                "unit": row.unit, "period": row.period, "asset_type": row.asset_type,
                "symbol": row.symbol, "decision_day": row.decision_day, "scan_at": row.scan_at,
                "signal_date": row.signal_date, "iso_year": iso.year, "iso_week": iso.week,
                "month": row.signal_date.strftime("%Y-%m"), "year": row.signal_date.year,
                "score": row.score, "price": row.price, "stop": row.stop,
                "quantity": row.quantity, "low_confidence": row.low_confidence,
                "measurable": measured.measurable, "entry_date": measured.entry_date,
                "entry_price": measured.entry_price, "exit_date": measured.exit_date,
                "exit_price": measured.exit_price, "exit_reason": measured.exit_reason,
                "net_return_pct": measured.net_return_pct, "max_gain_pct": measured.max_gain_pct,
                "max_drawdown_pct": measured.max_drawdown_pct,
                "benchmark_return_pct": measured.benchmark_return_pct,
                "deposit_return_pct": measured.deposit_return_pct,
                "deposit_return_pct_alt": measured.deposit_return_pct_alt,
                "max_daily_close_change_pct": measured.max_daily_close_change_pct,
                "random_count": None if random is None else random.count,
                "random_draws": None if random is None else random.draws,
                "random_draws_used": None if random is None else random.draws_used,
                "random_mean_net_pct": None if random is None else random.mean_net_pct,
                "random_draws_used_ex_jump": None if random is None else random.draws_used_ex_jump,
                "random_mean_net_pct_ex_jump": None if random is None else random.mean_net_pct_ex_jump,
            }
        )
    return records


def _write(path: Path, columns: tuple[str, ...], rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([cell(row.get(column)) for column in columns])


def write_unit(out: Path, result: UnitResult) -> Path:
    folder = out / result.unit.name
    folder.mkdir(parents=True, exist_ok=True)
    _write(folder / "signals.csv", SIGNAL_COLUMNS, signal_records(result))
    _write(
        folder / "days.csv",
        DAY_COLUMNS,
        [{column: getattr(row, column) for column in DAY_COLUMNS} for row in result.days],
    )
    _write(
        folder / "randoms.csv",
        POOL_COLUMNS,
        [
            {
                "asset_type": asset_type, "signal_date": day, "symbol": symbol, "stop": stop,
                "times_picked": times, "measurable": measured.measurable,
                "exit_reason": measured.exit_reason, "net_return_pct": measured.net_return_pct,
                "max_daily_close_change_pct": measured.max_daily_close_change_pct,
            }
            for asset_type, day, symbol, stop, measured, times in result.pool
        ],
    )
    # LF her platformda (F3-e: parmak izi ve prova özeti Windows'ta da aynı baytlar).
    (folder / "manifest.json").write_bytes(
        (json.dumps(result.manifest, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    )
    return folder


def read_rows(path: Path) -> list[dict[str, str]]:
    """F3-e için: CSV satırları metin olarak (dönüşüm okuyanda)."""
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))
