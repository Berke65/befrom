"""Kıyas seçimi, stopaj ve EVDS erişimi yokken taramanın sürmesi."""

import io
import json
import logging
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
    monkeypatch.setattr("src.data.evds._pause", lambda _seconds: None)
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


KEY = "gizli-anahtar-123"


class _Response:
    def __init__(self, body: bytes, status: int = 200, content_type: str = "application/json"):
        self._body = body
        self.status = status
        self.headers = {"Content-Type": content_type}

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> bool:
        return False


def _evds_logs(caplog) -> str:
    return "\n".join(record.getMessage() for record in caplog.records)


def test_evds_http_error_logs_status_and_body_but_never_the_key(monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO, logger="src.data.evds")
    body = f"<html><body>Access denied from your location. key={KEY}</body></html>".encode()

    def _refuse(request, **_kwargs):
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, io.BytesIO(body))

    monkeypatch.setenv("EVDS_API_KEY", KEY)
    monkeypatch.setattr("src.data.evds.urllib.request.urlopen", _refuse)
    repo = MemoryRepository()
    assert refresh_deposit(repo, date(2026, 12, 15)) == NOTICE
    logs = _evds_logs(caplog)
    assert "tür=serieList seri=TP.TRY.MT01" in logs
    assert "key başlığı=var" in logs
    assert "durum=403" in logs
    assert "Access denied from your location" in logs
    assert KEY not in logs
    assert repo.rates == []


def test_evds_non_json_answer_logs_status_and_content_type(monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO, logger="src.data.evds")
    monkeypatch.setenv("EVDS_API_KEY", KEY)
    monkeypatch.setattr(
        "src.data.evds.urllib.request.urlopen",
        lambda *_args, **_kwargs: _Response(b"<html>bakim</html>", content_type="text/html"),
    )
    assert refresh_deposit(MemoryRepository(), date(2026, 12, 15)) == NOTICE
    logs = _evds_logs(caplog)
    assert "JSON değil" in logs
    assert "durum=200" in logs
    assert "içerik=text/html" in logs
    assert "<html>bakim</html>" in logs


def test_evds_success_logs_series_name_frequency_range_and_rows(monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO, logger="src.data.evds")
    meta = json.dumps([{
        "SERIE_CODE": "TP.TRY.MT01",
        "SERIE_NAME": "1 Aya Kadar Vadeli TL Mevduat Faizi",
        "FREQUENCY_STR": "Haftalık",
    }]).encode()
    data = json.dumps({"items": [
        {"Tarih": "05-12-2026", "TP_TRY_MT01": "45.10"},
        {"Tarih": "12-12-2026", "TP_TRY_MT01": "44.90"},
    ]}).encode()
    answers = [_Response(meta), _Response(data)]
    monkeypatch.setenv("EVDS_API_KEY", KEY)
    monkeypatch.setattr(
        "src.data.evds.urllib.request.urlopen", lambda *_args, **_kwargs: answers.pop(0)
    )
    repo = MemoryRepository()
    assert refresh_deposit(repo, date(2026, 12, 15)) is None
    logs = _evds_logs(caplog)
    assert "ad=1 Aya Kadar Vadeli TL Mevduat Faizi frekans=Haftalık" in logs
    assert "tür=series seri=TP.TRY.MT01 aralık=01-01-2024..01-01-2999" in logs
    assert "tür=series durum=200 içerik=application/json satır=2" in logs
    assert "gözlem sayısı 2" in logs
    assert KEY not in logs
    assert len(repo.rates) == 2


def test_evds_without_a_key_says_the_header_is_missing(monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO, logger="src.data.evds")
    monkeypatch.delenv("EVDS_API_KEY", raising=False)
    assert refresh_deposit(MemoryRepository(), date(2026, 12, 15)) == NOTICE
    assert "key başlığı=yok" in _evds_logs(caplog)


def test_evds_sync_turns_logging_on(monkeypatch) -> None:
    from src.data import evds_sync

    calls: list[str] = []

    class _Session:
        def commit(self) -> None:
            calls.append("commit")

        def rollback(self) -> None:
            calls.append("rollback")

        def close(self) -> None:
            calls.append("close")

    monkeypatch.setattr(evds_sync, "setup_logging", lambda: calls.append("logging"))
    monkeypatch.setattr(evds_sync, "get_session_factory", lambda: _Session)
    monkeypatch.setattr(evds_sync, "Repository", lambda session: session)
    monkeypatch.setattr(evds_sync, "refresh_deposit", lambda repo, today: NOTICE)
    assert evds_sync.main() == 0
    assert calls[0] == "logging"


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
