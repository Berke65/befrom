"""Geriye dönük test motoru (F3-d). docs/BACKTEST.md bağlayıcıdır.

Tek kod: günün kararı canlıdaki select_day, sinyal kaydı canlıdaki gibi (adet ve
harcama > 0), rastgele canlıdaki pick_random, ölçüm canlıdaki measure_horizon.
Veritabanına bağlanmaz; SelectionPort burada bellekte, canlı repository'nin
anlamıyla uygulanır (is_signal_blocked, has_recent_signal; gerçek pozisyon yok).

Birimler bağımsız ve boş durumla başlar (BIST hüküm, BIST bilgi, kripto hüküm).
Tarama anı: hisse ve gümüş D 18:30 TR; kripto D+1 09:00 TR (karar günü = mum tarihi).
Mum penceresi: hisse ve gümüş D'den 2 takvim yılı sonrası; kripto son 500 mum.
"""

from __future__ import annotations

import logging
from bisect import bisect_right
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from src.backtest.positions import PositionResult, Series, measure_position
from src.backtest.randoms import RandomDay, random_day
from src.config import (
    BENCHMARK_BY_TYPE,
    DEFAULT_RULE_WEIGHTS,
    MEASURE_VERSION,
    OHLCV_LIMIT,
    TIMEZONE,
)
from src.data.candles import closed_candles
from src.db.models import Asset
from src.db.repository import asset_type_value
from src.jobs.runner import _money, _price  # canlı kayıt yuvarlaması (8 hane / 2 hane)
from src.jobs.selection import DayInputs, DaySelection, select_day, signal_values
from src.portfolio.budget import Holding
from src.portfolio.random_book import Eligible
from src.validation.calendar import is_session_day
from src.validation.quality import QualityIssue

BIST_SCAN_AT = time(18, 30)
CRYPTO_SCAN_AT = time(9, 0)
STOCK_WINDOW_YEARS = 2
CRYPTO_WINDOW_BARS = OHLCV_LIMIT  # canlı Binance indirmesi: 500 mum


@dataclass(frozen=True)
class Unit:
    name: str
    scan: str
    """'bist' (hisse + gümüş, canlıdaki gibi tek tarama) ya da 'crypto'."""
    period: str
    """Hisse ve kripto satırlarının dönemi: 'hukum' ya da 'bilgi'. Gümüş her zaman 'bilgi'."""
    start: date
    end: date


UNITS: tuple[Unit, ...] = (
    Unit("bist_hukum", "bist", "hukum", date(2021, 1, 1), date(2026, 11, 20)),
    Unit("bist_bilgi", "bist", "bilgi", date(2012, 1, 1), date(2020, 12, 31)),
    Unit("kripto_hukum", "crypto", "hukum", date(2022, 3, 1), date(2026, 11, 20)),
)


@dataclass(frozen=True)
class BacktestConfig:
    budget: Decimal = Decimal("13000")
    draws: int = 1000
    random_prefix: str = "befrom-f3-20261223"
    withholding: Decimal = Decimal("0.175")
    withholding_alt: Decimal = Decimal("0")
    jump_limit_pct: Decimal = Decimal("10.5")
    """Duyarlılık 2, yalnız hisse (BACKTEST.md §8)."""


@dataclass
class MarketData:
    """Tek indirme anının verisi. series: sembol → seri (sinyal varlıkları ve kıyaslar)."""

    series: dict[str, Series]
    rates: list[tuple[date, Decimal]]


@dataclass(frozen=True)
class SignalRow:
    unit: str
    period: str
    asset_type: str
    symbol: str
    decision_day: date
    scan_at: datetime
    signal_date: date
    score: Decimal
    price: Decimal
    stop: Decimal
    quantity: Decimal
    low_confidence: bool


@dataclass
class DayRow:
    unit: str
    decision_day: date
    asset_type: str
    scanned: int = 0
    eligible: int = 0
    skipped_short: int = 0
    blocked: int = 0
    issues: dict[str, int] = field(default_factory=dict)
    funded: int = 0
    signals: int = 0
    dropped: int = 0
    errors: int = 0
    silver_cut_changed: bool = False
    """Yalnız hisse satırında: gümüş ilk 5'te iken gümüşsüz aynı günün hisse sinyalleri farklı."""


@dataclass
class UnitResult:
    unit: Unit
    signals: list[tuple[SignalRow, PositionResult, RandomDay | None]]
    days: list[DayRow]
    pool: list[tuple[str, date, str, Decimal, PositionResult, int]]
    """(sınıf, gün, sembol, stop, ölçüm, seçilme sayısı): randoms.csv."""
    manifest: dict


def shift_years(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 Şubat → 28 Şubat
        return day.replace(year=day.year + years, day=28)


def scan_moment(scan: str, day: date) -> datetime:
    if scan == "crypto":
        return datetime.combine(day + timedelta(days=1), CRYPTO_SCAN_AT, tzinfo=TIMEZONE)
    return datetime.combine(day, BIST_SCAN_AT, tzinfo=TIMEZONE)


def decision_days(unit: Unit) -> list[date]:
    days: list[date] = []
    day = unit.start
    while day <= unit.end:
        if unit.scan == "crypto" or is_session_day(day):
            days.append(day)
        day += timedelta(days=1)
    return days


def window(series: Series, asset_type: str, now: datetime, decision_day: date) -> list:
    """Canlıdaki closed_candles(..., now) + pencere. Kesim ikili aramayla."""
    local = now.astimezone(TIMEZONE).date()
    head = series.candles[: bisect_right(series.dates, local)]
    if asset_type == "crypto":
        return closed_candles(head[-(CRYPTO_WINDOW_BARS + 1) :], asset_type=asset_type, now=now)[
            -CRYPTO_WINDOW_BARS:
        ]
    first = shift_years(decision_day, -STOCK_WINDOW_YEARS)
    start = bisect_right(series.dates, first)
    return closed_candles(head[start:], asset_type=asset_type, now=now)


@contextmanager
def quiet_logs():
    """select_day her varlık-gün için log yazar; koşu boyunca kapatılır, sonra geri açılır."""
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        yield
    finally:
        logging.disable(previous)


class _Port:
    """SelectionPort, bellekte; canlı Repository'nin anlamıyla."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.now: datetime | None = None
        self.decision_day: date | None = None
        self.blocked_count = 0
        self.issue_counts: dict[str, int] = {}

    def candles(self, asset: Asset, asset_type: str):
        return window(self.engine.data.series[asset.symbol], asset_type, self.now, self.decision_day)

    def is_blocked(self, asset_id: int, today: date) -> bool:
        until = self.engine.excluded_until.get(asset_id)
        return until is not None and until >= today

    def remember_issues(self, asset: Asset, issues: list[QualityIssue], today: date) -> None:
        self.blocked_count += 1
        for issue in issues:
            self.issue_counts[issue.issue_type] = self.issue_counts.get(issue.issue_type, 0) + 1
            if issue.excluded_until is None:
                continue
            known = self.engine.excluded_until.get(asset.id)
            if known is None or issue.excluded_until > known:
                self.engine.excluded_until[asset.id] = issue.excluded_until

    def weights(self, asset_type: str) -> dict[str, Decimal]:
        return dict(DEFAULT_RULE_WEIGHTS)

    def has_recent_signal(self, asset_id: int, since: date) -> bool:
        return any(day >= since for day in self.engine.signal_dates.get(asset_id, ()))

    def holdings(self) -> list[Holding]:
        return []


class _DryPort(_Port):
    """Gümüş karşı-olgusu: aynı durum, hiçbir şey yazmaz."""

    def __init__(self, engine: Engine, now: datetime, decision_day: date) -> None:
        super().__init__(engine)
        self.now = now
        self.decision_day = decision_day

    def remember_issues(self, asset: Asset, issues: list[QualityIssue], today: date) -> None:
        return None


def _saved(selection: DaySelection) -> list[tuple]:
    """Canlıdaki gibi: adet ve harcama > 0 olanlar sinyal olur (runner._scan)."""
    return [
        (item, packed)
        for item, packed in selection.funded
        if item.quantity > 0 and item.spent_try > 0
    ]


def _stock_key(saved: list[tuple]) -> list[tuple]:
    return [
        (item.symbol, item.quantity, *signal_values(item, packed)[:2])
        for item, packed in saved
        if item.asset_type == "stock"
    ]


class Engine:
    def __init__(self, unit: Unit, assets: list[Asset], data: MarketData, config: BacktestConfig) -> None:
        wanted = {"crypto"} if unit.scan == "crypto" else {"stock", "commodity"}
        self.unit = unit
        self.assets = [asset for asset in assets if asset_type_value(asset.asset_type) in wanted]
        self.data = data
        self.config = config
        self.excluded_until: dict[int, date] = {}
        self.signal_dates: dict[int, list[date]] = {}
        self.signals: list[SignalRow] = []
        self.days: list[DayRow] = []
        self.eligible: dict[tuple[str, date], list[Eligible]] = {}
        self.counts: dict[tuple[str, date], int] = {}
        self._port = _Port(self)

    # --- karar ------------------------------------------------------------------------

    def decide(self, day: date) -> list[SignalRow]:
        """Tek karar günü. Yalnız D'ye kadar (tarama anında kapanmış) mumlar okunur."""
        now = scan_moment(self.unit.scan, day)
        today = now.date()
        port = self._port
        port.now, port.decision_day = now, day
        port.blocked_count, port.issue_counts = 0, {}
        inputs = DayInputs(
            assets=self.assets,
            now=now,
            today=today,
            budget=self.config.budget,
            fetched_issues={},
            failed_symbols=set(),
        )
        selection = select_day(inputs, port)
        saved = _saved(selection)
        silver_changed = False
        if self.unit.scan == "bist" and any(item.asset_type == "commodity" for item, _ in selection.funded):
            dry = select_day(
                replace(inputs, assets=[a for a in self.assets if asset_type_value(a.asset_type) != "commodity"]),
                _DryPort(self, now, day),
            )
            silver_changed = _stock_key(_saved(dry)) != _stock_key(saved)
        rows: list[SignalRow] = []
        for item, packed in saved:
            asset, _result, bar_day, _source = packed
            price, stop, low_confidence = signal_values(item, packed)
            row = SignalRow(
                unit=self.unit.name,
                period="bilgi" if item.asset_type == "commodity" else self.unit.period,
                asset_type=item.asset_type,
                symbol=item.symbol,
                decision_day=day,
                scan_at=now,
                signal_date=bar_day,
                # Canlı _save_signal'ın yazdığı değerler; gölge ölçüm kayıtlı stopu kullanır.
                score=_money(item.score),
                price=_price(price),
                stop=_price(stop),
                quantity=_price(item.quantity),
                low_confidence=low_confidence,
            )
            rows.append(row)
            self.signal_dates.setdefault(asset.id, []).append(bar_day)
            key = (item.asset_type, bar_day)
            self.counts[key] = self.counts.get(key, 0) + 1
        for key in {(row.asset_type, row.signal_date) for row in rows}:
            self.eligible[key] = [item for item in selection.eligible if (item.asset_type, item.signal_date) == key]
        self.signals.extend(rows)
        self._day_rows(day, selection, saved, port, silver_changed)
        return rows

    def _day_rows(self, day, selection: DaySelection, saved, port: _Port, silver_changed: bool) -> None:
        types = sorted({asset_type_value(asset.asset_type) for asset in self.assets})
        if not types:
            return
        for asset_type in types:
            row = DayRow(unit=self.unit.name, decision_day=day, asset_type=asset_type)
            row.scanned = sum(1 for a in self.assets if asset_type_value(a.asset_type) == asset_type)
            row.eligible = sum(1 for item in selection.eligible if item.asset_type == asset_type)
            row.funded = sum(1 for item, _ in selection.funded if item.asset_type == asset_type)
            row.signals = sum(1 for item, _ in saved if item.asset_type == asset_type)
            row.dropped = row.funded - row.signals
            row.silver_cut_changed = silver_changed and asset_type == "stock"
            self.days.append(row)
        # Sınıfa bölünmeyen sayımlar ilk satırda (F3-e toplar).
        first = self.days[-len(types)]
        first.skipped_short = len(selection.skipped_short)
        first.blocked = port.blocked_count
        first.issues = dict(sorted(port.issue_counts.items()))
        first.errors = len(selection.errors)

    def run_decisions(self) -> None:
        with quiet_logs():
            for day in decision_days(self.unit):
                self.decide(day)

    # --- ölçüm ------------------------------------------------------------------------

    def _benchmark(self, asset_type: str) -> Series | None:
        return self.data.series.get(BENCHMARK_BY_TYPE[asset_type])

    def measure(self) -> UnitResult:
        types = {asset.symbol: asset_type_value(asset.asset_type) for asset in self.assets}
        cache: dict[tuple[str, date, Decimal], PositionResult] = {}

        def measured(symbol: str, day: date, stop: Decimal, quantity: Decimal) -> PositionResult:
            key = (symbol, day, stop)
            if key not in cache:
                asset_type = types[symbol]
                cache[key] = measure_position(
                    asset_type=asset_type,
                    series=self.data.series[symbol],
                    signal_date=day,
                    stop=stop,
                    quantity=quantity,
                    benchmark=self._benchmark(asset_type),
                    rates=self.data.rates,
                    withholding=self.config.withholding,
                    withholding_alt=self.config.withholding_alt,
                )
            return cache[key]

        randoms: dict[tuple[str, date], RandomDay] = {}
        pool: list = []
        for (asset_type, day), count in sorted(self.counts.items()):
            summary, picked = random_day(
                asset_type=asset_type,
                day=day,
                count=count,
                eligible=self.eligible.get((asset_type, day), []),
                budget=self.config.budget,
                draws=self.config.draws,
                prefix=self.config.random_prefix,
                measure=measured,
                jump_limit_pct=self.config.jump_limit_pct if asset_type == "stock" else None,
            )
            randoms[(asset_type, day)] = summary
            pool.extend((asset_type, day, symbol, stop, result, times) for symbol, stop, result, times in picked)
        signals = [
            (row, measured(row.symbol, row.signal_date, row.stop, row.quantity), randoms.get((row.asset_type, row.signal_date)))
            for row in self.signals
        ]
        return UnitResult(unit=self.unit, signals=signals, days=self.days, pool=pool, manifest=self.manifest())

    def manifest(self) -> dict:
        return {
            "unit": self.unit.name,
            "scan": self.unit.scan,
            "period": self.unit.period,
            "start": self.unit.start.isoformat(),
            "end": self.unit.end.isoformat(),
            "measure_version": MEASURE_VERSION,
            "budget": format(self.config.budget, "f"),
            "draws": self.config.draws,
            "random_prefix": self.config.random_prefix,
            "withholding": format(self.config.withholding, "f"),
            "withholding_alt": format(self.config.withholding_alt, "f"),
            "jump_limit_pct": format(self.config.jump_limit_pct, "f"),
            "bist_scan_at": BIST_SCAN_AT.isoformat(),
            "crypto_scan_at": CRYPTO_SCAN_AT.isoformat() + " (D+1)",
            "stock_window_years": STOCK_WINDOW_YEARS,
            "crypto_window_bars": CRYPTO_WINDOW_BARS,
            "assets": sorted(asset.symbol for asset in self.assets),
        }

    def run(self) -> UnitResult:
        self.run_decisions()
        with quiet_logs():
            return self.measure()
