"""F3-c: saf seçim fonksiyonu. Saat okumaz, veritabanı yerine bellekteki portla çalışır."""

from __future__ import annotations

import ast
import inspect
from datetime import date, datetime
from decimal import Decimal

from src.config import TIMEZONE
from src.db.models import AssetType
from src.jobs import selection
from src.jobs.selection import DayInputs, select_day, signal_values
from src.portfolio.random_book import pick_random
from tests.memory_repository import MemoryRepository
from tests.test_scan_freeze import WEIGHTS, _series

DAY = date(2026, 12, 22)
NOW = datetime(2026, 12, 22, 18, 30, tzinfo=TIMEZONE)


class _MemoryPort:
    """Geriye dönük testin kullanacağı türden bellek portu."""

    def __init__(self, series: dict[int, list], recent: set[int] | None = None) -> None:
        self.series = series
        self.recent = recent or set()
        self.blocked: set[int] = set()
        self.remembered: list[tuple[str, list[str]]] = []
        self.calls: list[str] = []

    def candles(self, asset, asset_type):
        self.calls.append(f"candles:{asset.symbol}")
        return list(self.series[asset.id])

    def is_blocked(self, asset_id, today):
        return asset_id in self.blocked

    def remember_issues(self, asset, issues, today):
        self.remembered.append((asset.symbol, [issue.issue_type for issue in issues]))
        for issue in issues:
            if issue.excluded_until is not None:
                self.blocked.add(asset.id)

    def weights(self, asset_type):
        return dict(WEIGHTS)

    def has_recent_signal(self, asset_id, since):
        self.calls.append(f"recent:{asset_id}")
        return asset_id in self.recent

    def holdings(self):
        self.calls.append("holdings")
        return []


def _assets():
    repo = MemoryRepository()
    plan = {
        "AAA.IS": _series(DAY, "100", "1.001", spike=True),
        "BBB.IS": _series(DAY, "50", "1.001"),
        "GGG.IS": _series(DAY, "100", "1.003"),
        "JJJ.IS": _series(DAY, "100", "1.001", jump="1.12"),
    }
    assets = [repo.add_asset(symbol=s, name=s, asset_type=AssetType.stock) for s in plan]
    return assets, {asset.id: plan[asset.symbol] for asset in assets}


def _inputs(assets) -> DayInputs:
    return DayInputs(assets=assets, now=NOW, today=DAY, budget=Decimal("50000"),
                     fetched_issues={}, failed_symbols=set())


def test_selection_module_never_reads_the_clock_or_the_database() -> None:
    tree = ast.parse(inspect.getsource(selection))
    calls = {
        f"{node.func.value.id}.{node.func.attr}"
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
    }
    assert not calls & {"datetime.now", "date.today", "time.time", "time.monotonic"}
    source = inspect.getsource(selection)
    assert "get_session_factory" not in source and ".session" not in source


def test_memory_port_runs_the_same_chain_in_the_same_order() -> None:
    assets, series = _assets()
    port = _MemoryPort(series)
    result = select_day(_inputs(assets), port)
    assert [item.symbol for item, _packed in result.funded] == ["AAA.IS", "BBB.IS"]
    assert port.remembered == [("JJJ.IS", ["suspicious_move"])]
    # Son 10 gün kontrolü yalnız eşiği geçenler için ve döngü içinde; pozisyonlar döngüden sonra.
    assert port.calls == [
        "candles:AAA.IS", "recent:1", "candles:BBB.IS", "recent:2",
        "candles:GGG.IS", "candles:JJJ.IS", "holdings",
    ]
    assert {item.symbol for item in result.eligible} == {"AAA.IS", "BBB.IS", "GGG.IS"}
    price, stop, low = signal_values(*result.funded[0])
    assert (str(price), low) == ("129.6756", False) and stop < price


def test_backtest_style_memory_blocks_the_next_day_and_respects_cooldown() -> None:
    assets, series = _assets()
    port = _MemoryPort(series, recent={1})
    first = select_day(_inputs(assets), port)
    assert [item.symbol for item, _p in first.funded] == ["BBB.IS"]  # AAA son 10 günde sinyalli
    assert 4 in port.blocked  # JJJ sıçraması bellekte engel oldu


def test_dropped_lists_zero_quantity_allocations_without_logging_them() -> None:
    repo = MemoryRepository()
    rich = repo.add_asset(symbol="FFF.IS", name="FFF", asset_type=AssetType.stock)
    port = _MemoryPort({rich.id: _series(DAY, "20000", "1.001", spike=True)})
    result = select_day(_inputs([rich]), port)
    assert [item.symbol for item in result.dropped] == ["FFF.IS"]


def test_pick_random_is_pure_and_seeded() -> None:
    assets, series = _assets()
    result = select_day(_inputs(assets), _MemoryPort(series))
    counts = {("stock", DAY): 2}
    first = pick_random("tohum-1", Decimal("50000"), counts, set(), result.eligible, [])
    again = pick_random("tohum-1", Decimal("50000"), counts, set(), result.eligible, [])
    other = pick_random("tohum-2", Decimal("50000"), counts, set(), result.eligible, [])
    assert first == again and len(first) == 2
    assert all(state.book == "random" and state.signal_date == DAY for state in first)
    assert pick_random("tohum-1", Decimal("50000"), counts, {("stock", DAY)}, result.eligible, []) == []
    assert isinstance(other, list)
