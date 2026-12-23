"""F3-a veri yoklaması: sahte kaynaklarla, ağsız ve gerçek saatten bağımsız."""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal

from src.backtest import probe as probe_module
from src.backtest.probe import (
    Sources,
    UniverseItem,
    inspect_series,
    load_universe,
    probe,
    write_outputs,
    xu100_split_note,
)
from src.config import SILVER_SYMBOL, USDTRY_SYMBOL, XU100_SYMBOL
from src.data.types import Candle


def _bar(day: date, close: str, volume: str = "100") -> Candle:
    value = Decimal(close)
    return Candle(date=day, open=value, high=value, low=value, close=value, volume=Decimal(volume))


def _weekdays(start: date, count: int, close: str = "10") -> list[Candle]:
    bars, day = [], start
    while len(bars) < count:
        if day.weekday() < 5:
            bars.append(_bar(day, close))
        day += timedelta(days=1)
    return bars


# --- Evren -------------------------------------------------------------------------


def test_universe_is_the_live_scan_set_plus_separate_inputs() -> None:
    """Canlı BIST taraması 101 = 100 aktif hisse + gram gümüş; kripto 10.
    XU100, USDTRY, SI=F, GC=F, XAU_GRAM pasif/kıyas: evrene girmez."""
    items = load_universe()
    universe = [item for item in items if item.role == "evren"]
    by_type = {kind: sum(1 for item in universe if item.asset_type == kind) for kind in ("stock", "commodity", "crypto")}
    assert by_type == {"stock": 100, "commodity": 1, "crypto": 10}
    symbols = {item.symbol for item in universe}
    assert SILVER_SYMBOL in symbols
    assert not symbols & {"XU100.IS", "USDTRY=X", "SI=F", "GC=F", "XAU_GRAM"}
    assert [item.symbol for item in items if item.role == "girdi"] == ["XU100.IS", "USDTRY=X", "SI=F"]


# --- Kalite özeti --------------------------------------------------------------------


def test_inspect_counts_coverage_gaps_bad_bars_and_jumps() -> None:
    bars = _weekdays(date(2024, 1, 1), 300)
    bars[10] = _bar(bars[10].date, "11.5")  # +%15 sonra -%13
    del bars[20]  # bir hafta içi gün eksik
    bars[30] = Candle(date=bars[30].date, open=Decimal("10"), high=Decimal("9"), low=Decimal("8"),
                      close=Decimal("10"), volume=Decimal("0"))
    report = inspect_series(bars, symbol="X.IS", asset_type="stock", role="evren", source="yahoo")
    assert report.status == "tamam"
    assert report.first_date == "2024-01-01" and report.bars == 299
    assert report.missing_basis == "seans"
    assert report.missing_days >= 1  # silinen gün (+ TR tatilleri)
    assert report.invalid_bars == 1 and report.zero_volume_bars == 1
    assert report.jumps == 2 and report.top_jumps[0].endswith("+15.0%")
    assert report.first_decision_date  # 250. mum


def test_crypto_missing_days_use_the_calendar() -> None:
    bars = [_bar(date(2024, 1, 1) + timedelta(days=offset), "10") for offset in range(10)]
    del bars[4]
    report = inspect_series(bars, symbol="BTC/TRY", asset_type="crypto", role="evren", source="binance")
    assert (report.missing_days, report.missing_basis, report.first_decision_date) == (1, "takvim", "")


def test_xu100_split_is_flagged_both_ways() -> None:
    before = [_bar(date(2020, 7, 23), "110000"), _bar(date(2020, 7, 24), "111000")]
    broken = before + [_bar(date(2020, 7, 27), "1115")]
    smooth = [_bar(date(2020, 7, 23), "1100"), _bar(date(2020, 7, 24), "1110"), _bar(date(2020, 7, 27), "1115")]
    assert "KIRILMA VAR (2020-07-27" in xu100_split_note(broken)
    assert "kırılma görünmüyor" in xu100_split_note(smooth)
    assert "kontrol edilemedi" in xu100_split_note([])


# --- Koşu: biri düşünce diğerleri sürer, getiri yok ---------------------------------------


def _sources(fail: set[str]) -> Sources:
    def yahoo(symbol: str) -> list[Candle]:
        if symbol in fail:
            raise ConnectionError("yahoo kapalı")
        close = "40" if symbol == USDTRY_SYMBOL else "30"
        return _weekdays(date(2024, 1, 1), 260, close)

    def binance(symbol: str) -> list[Candle]:
        if symbol in fail:
            raise RuntimeError("HTTP 400")
        return [_bar(date(2024, 1, 1) + timedelta(days=offset), "5") for offset in range(260)]

    def deposit():
        if "deposit" in fail:
            raise RuntimeError("EVDS anahtarı yok")
        return "mevduat / haftalık", [(date(2024, 1, 5), Decimal("40")), (date(2024, 3, 1), Decimal("41"))]

    return Sources(yahoo=yahoo, binance=binance, deposit=deposit)


UNIVERSE = [
    UniverseItem("AAA.IS", "stock", "evren"),
    UniverseItem("BBB.IS", "stock", "evren"),
    UniverseItem(SILVER_SYMBOL, "commodity", "evren"),
    UniverseItem("BTC/TRY", "crypto", "evren"),
    UniverseItem(XU100_SYMBOL, "stock", "girdi"),
    UniverseItem(USDTRY_SYMBOL, "commodity", "girdi"),
    UniverseItem("SI=F", "commodity", "girdi"),
]


def test_one_failure_does_not_stop_the_run() -> None:
    reports, extra = probe(UNIVERSE, _sources({"BBB.IS", "BTC/TRY", "deposit"}))
    status = {report.symbol: report.status for report in reports}
    assert status == {
        "AAA.IS": "tamam", "BBB.IS": "alınamadı", SILVER_SYMBOL: "tamam", "BTC/TRY": "alınamadı",
        XU100_SYMBOL: "tamam", USDTRY_SYMBOL: "tamam", "SI=F": "tamam",
    }
    assert next(r for r in reports if r.symbol == "BBB.IS").reason == "ConnectionError: yahoo kapalı"
    assert extra["deposit"]["status"] == "alınamadı"


def test_outputs_land_in_files_and_the_step_summary(tmp_path, monkeypatch) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setattr(probe_module, "_commit", lambda: "abc123")
    reports, extra = probe(UNIVERSE, _sources({"BBB.IS"}))
    markdown = write_outputs(tmp_path / "out", reports, extra, "2026-12-23T10:00:00+00:00", 12.0)
    assert summary.read_text(encoding="utf-8") == markdown
    assert "| Hisse | 2 | 1 | 1 |" in markdown
    assert "- BBB.IS: ConnectionError: yahoo kapalı" in markdown
    assert "ilk 2024-01-05, son 2024-03-01, 2 gözlem, en uzun boşluk 56 gün" in markdown
    assert "Getiri, sinyal ya da puan hesaplanmadı" in markdown
    manifest = json.loads((tmp_path / "out" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["commit"] == "abc123" and manifest["failed"] == ["BBB.IS"]
    assert (tmp_path / "out" / "probe.csv").read_text(encoding="utf-8").startswith("symbol,")


def test_probe_never_touches_the_database_or_returns() -> None:
    """Yoklama modülü canlı veritabanı, puanlama ya da ölçüm kodunu içe aktarmaz."""
    import inspect

    source = inspect.getsource(probe_module)
    for forbidden in ("src.db", "get_session_factory", "DATABASE_URL", "score_latest", "measure_horizon", "compute_indicators"):
        assert forbidden not in source
