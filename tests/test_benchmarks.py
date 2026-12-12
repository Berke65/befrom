"""Kıyas seçimi, stopaj ve EVDS erişimi yokken taramanın sürmesi."""

import json
import subprocess
import sys
import urllib.error
from datetime import date
from decimal import Decimal

from src.data.evds import (
    NOTICE,
    carried_rate,
    net_annual_percent,
    refresh_deposit,
    series_accepted,
)
from src.portfolio.random_book import Eligible, place_random
from tests.memory_repository import MemoryRepository


def test_rank_is_the_same_in_two_processes() -> None:
    code = (
        "from datetime import date\n"
        "from src.portfolio.random_book import rank_symbols\n"
        "print(rank_symbols('seed', date(2026, 12, 12), 'stock', ['B.IS', 'A.IS', 'C.IS']))\n"
    )
    first = subprocess.check_output([sys.executable, "-c", code], text=True)
    second = subprocess.check_output([sys.executable, "-c", code], text=True)
    assert first == second
    assert first.count("A.IS") == 1


def test_zero_signals_create_no_random_positions() -> None:
    repo = MemoryRepository()
    day = date(2026, 12, 7)
    eligible = [_row("A.IS", 1, day)]
    place_random(repo, Decimal("13000"), [], eligible)
    assert repo.list_paper("random") == []


def test_random_count_matches_signals_and_is_not_rerolled() -> None:
    repo = MemoryRepository()
    day = date(2026, 12, 7)
    eligible = [_row("A.IS", 1, day), _row("B.IS", 2, day), _row("C.IS", 3, day)]
    created = [("stock", day), ("stock", day)]
    place_random(repo, Decimal("7800"), created, eligible)
    first = [row.symbol for row in repo.list_paper("random")]
    assert len(first) == 2
    place_random(repo, Decimal("7800"), created, eligible)
    assert [row.symbol for row in repo.list_paper("random")] == first


def test_deposit_is_net_of_withholding() -> None:
    assert net_annual_percent(Decimal("40"), Decimal("0.175")) == Decimal("33.000")


def test_a_weekly_rate_carries_forward() -> None:
    observations = [(date(2026, 12, 4), Decimal("45")), (date(2026, 12, 11), Decimal("44"))]
    assert carried_rate(observations, date(2026, 12, 10)) == Decimal("45")
    assert carried_rate(observations, date(2026, 12, 3)) is None


def test_only_the_one_month_deposit_series_is_accepted() -> None:
    assert series_accepted("1 Aya Kadar Vadeli TL Mevduat", "Haftalık")
    assert not series_accepted("3 Aya Kadar Vadeli TL Mevduat", "Haftalık")
    assert not series_accepted("1 Aya Kadar Vadeli TL Mevduat", "Aylık")


def test_a_failed_evds_call_does_not_raise(monkeypatch) -> None:
    monkeypatch.setenv("EVDS_API_KEY", "ornek")
    monkeypatch.setattr(
        "src.data.evds.urllib.request.urlopen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(urllib.error.URLError("yok")),
    )
    repo = MemoryRepository()
    assert refresh_deposit(repo, date(2026, 12, 12)) == NOTICE
    assert repo.rates == []


def test_a_mismatched_series_is_not_stored(monkeypatch) -> None:
    payload = json.dumps(
        [
            {
                "SERIE_CODE": "TP.TRY.MT01",
                "SERIE_NAME": "Dolar Kuru",
                "FREQUENCY_STR": "Günlük",
            }
        ]
    ).encode()

    class _Body:
        def read(self) -> bytes:
            return payload

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> bool:
            return False

    monkeypatch.setenv("EVDS_API_KEY", "ornek")
    monkeypatch.setattr("src.data.evds.urllib.request.urlopen", lambda *_args, **_kwargs: _Body())
    repo = MemoryRepository()
    assert refresh_deposit(repo, date(2026, 12, 12)) == NOTICE
    assert repo.rates == []


def _row(symbol: str, asset_id: int, day: date) -> Eligible:
    return Eligible(
        symbol=symbol,
        asset_id=asset_id,
        asset_type="stock",
        signal_date=day,
        price=Decimal("10"),
        atr=Decimal("1"),
        source="yahoo",
    )
