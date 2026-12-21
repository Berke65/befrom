"""EVDS bağlantı hatası: açık timeout, tek yeniden deneme, sebep logu. Ağ ve gerçek saat yok."""

import io
import json
import logging
import socket
import urllib.error
from datetime import date

import pytest
from src.data import evds, evds_probe
from src.data.evds import NOTICE, describe_series, parse_observations, refresh_deposit
from tests.memory_repository import MemoryRepository

KEY = "gizli-anahtar-123"


class _Response:
    def __init__(self, body: bytes, status: int = 200):
        self._body = body
        self.status = status
        self.headers = {"Content-Type": "application/json"}

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> bool:
        return False


@pytest.fixture
def fake_time(monkeypatch):
    """Her saat okuması 21 sn ilerler; beklemeler kaydedilir, uyunmaz."""
    ticks = iter(range(0, 10_000, 21))
    pauses: list[float] = []
    monkeypatch.setattr(evds, "_clock", lambda: float(next(ticks)))
    monkeypatch.setattr(evds, "_pause", pauses.append)
    return pauses


def _logs(caplog) -> str:
    return "\n".join(record.getMessage() for record in caplog.records)


def test_timeout_is_explicit_and_logged_with_reason_host_and_duration(
    monkeypatch, caplog, fake_time
) -> None:
    caplog.set_level(logging.INFO, logger="src.data.evds")
    seen: list[tuple[str, object]] = []

    def _timeout(request, timeout):
        seen.append((request.full_url, timeout))
        raise urllib.error.URLError(TimeoutError("timed out"))

    monkeypatch.setenv("EVDS_API_KEY", KEY)
    monkeypatch.setattr("src.data.evds.urllib.request.urlopen", _timeout)
    assert refresh_deposit(MemoryRepository(), date(2026, 12, 20)) == NOTICE

    assert [timeout for _url, timeout in seen] == [evds.TIMEOUT_SECONDS] * 2
    assert fake_time == [evds.RETRY_PAUSE_SECONDS]
    logs = _logs(caplog)
    assert "deneme=1/2 host=evds3.tcmb.gov.tr süre=21.0s timeout=15s" in logs
    assert "deneme=2/2" in logs
    assert "hata=URLError sebep=TimeoutError: timed out" in logs
    assert "EVDS erişilemedi: URLError sebep=TimeoutError: timed out host=evds3.tcmb.gov.tr" in logs
    assert KEY not in logs
    assert "serieList/type=json" not in logs
    assert "https://" not in logs


def test_second_attempt_succeeds_after_a_connection_error(monkeypatch, caplog, fake_time) -> None:
    caplog.set_level(logging.INFO, logger="src.data.evds")
    meta = json.dumps([{
        "Serie_Code": "TP.TRY.MT01",
        "Serie_Name": "1 Aya Kadar Vadeli TL Mevduat Faizi",
        "Frequency_Str": "Haftalık",
    }]).encode()
    data = json.dumps({"items": [{"Tarih": "12-12-2026", "TP_TRY_MT01": "44.90"}]}).encode()
    answers: list[object] = [
        urllib.error.URLError(ConnectionResetError(104, "Connection reset by peer")),
        _Response(meta),
        _Response(data),
    ]

    def _answer(_request, timeout):
        item = answers.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setenv("EVDS_API_KEY", KEY)
    monkeypatch.setattr("src.data.evds.urllib.request.urlopen", _answer)
    repo = MemoryRepository()
    assert refresh_deposit(repo, date(2026, 12, 20)) is None
    assert len(repo.rates) == 1
    assert fake_time == [evds.RETRY_PAUSE_SECONDS]
    assert "sebep=ConnectionResetError: [Errno 104] Connection reset by peer" in _logs(caplog)


def test_http_403_is_not_retried(monkeypatch, fake_time) -> None:
    calls: list[int] = []

    def _refuse(request, timeout):
        calls.append(1)
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, io.BytesIO(b""))

    monkeypatch.setenv("EVDS_API_KEY", KEY)
    monkeypatch.setattr("src.data.evds.urllib.request.urlopen", _refuse)
    assert refresh_deposit(MemoryRepository(), date(2026, 12, 20)) == NOTICE
    assert calls == [1]
    assert fake_time == []


def test_key_inside_a_reason_is_hidden(monkeypatch, caplog, fake_time) -> None:
    caplog.set_level(logging.INFO, logger="src.data.evds")
    monkeypatch.setenv("EVDS_API_KEY", KEY)
    monkeypatch.setattr(
        "src.data.evds.urllib.request.urlopen",
        lambda *_a, **_k: (_ for _ in ()).throw(urllib.error.URLError(f"bozuk {KEY}")),
    )
    assert refresh_deposit(MemoryRepository(), date(2026, 12, 20)) == NOTICE
    logs = _logs(caplog)
    assert KEY not in logs
    assert "bozuk ***" in logs


def test_serie_list_has_no_date_range_by_design(monkeypatch, caplog, fake_time) -> None:
    caplog.set_level(logging.INFO, logger="src.data.evds")
    urls: list[str] = []

    def _record(request, timeout):
        urls.append(request.full_url)
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, io.BytesIO(b""))

    monkeypatch.setenv("EVDS_API_KEY", KEY)
    monkeypatch.setattr("src.data.evds.urllib.request.urlopen", _record)
    refresh_deposit(MemoryRepository(), date(2026, 12, 20))
    assert urls == [
        "https://evds3.tcmb.gov.tr/igmevdsms-dis/serieList/type=json&code=TP.TRY.MT01"
    ]
    assert "tür=serieList seri=TP.TRY.MT01 aralık=yok (meta veri)" in _logs(caplog)


def test_field_names_are_read_case_insensitively() -> None:
    assert describe_series([{"Serie_Code": "TP.TRY.MT01", "Serie_Name": "a", "Frequency_Str": "b"}]) == ("a", "b")
    assert parse_observations([{"TARIH": "05-12-2026", "tp_try_mt01": "45"}])[0][1] == 45


def _ticks():
    values = iter([0.0, 0.05, 1.0, 1.2, 2.0, 17.0])
    return lambda: next(values)


def test_probe_reports_ip_tcp_and_http_code_without_a_key() -> None:
    def _forbidden(url, timeout):
        assert "key" not in url
        raise urllib.error.HTTPError(url, 403, "Forbidden", {}, io.BytesIO(b""))

    result = evds_probe.probe(
        "evds3",
        "evds3.tcmb.gov.tr",
        "/igmevdsms-dis/serieList/type=json&code=TP.TRY.MT01",
        resolve=lambda host: "185.98.252.184",
        connect=lambda host, timeout: None,
        get=_forbidden,
        clock=_ticks(),
    )
    assert result.line() == (
        "evds3 host=evds3.tcmb.gov.tr ip=185.98.252.184 tcp=ok 0.05s http=403 0.20s"
    )


def test_probe_reports_a_blocked_connection() -> None:
    def _hang(host, timeout):
        raise TimeoutError("timed out")

    def _no_http(url, timeout):
        raise urllib.error.URLError(TimeoutError("timed out"))

    result = evds_probe.probe(
        "evds3",
        "evds3.tcmb.gov.tr",
        "/",
        resolve=lambda host: "185.98.252.184",
        connect=_hang,
        get=_no_http,
        clock=iter([0.0, 15.0, 15.0, 30.0]).__next__,
    )
    assert result.connect == "hata 15.0s (TimeoutError: timed out)"
    assert result.http == "hata 15.0s (TimeoutError: timed out)"


def test_probe_reports_missing_dns() -> None:
    def _nodns(host):
        raise socket.gaierror(-2, "Name or service not known")

    result = evds_probe.probe("x", "yok.example", "/", resolve=_nodns)
    assert result.ip.startswith("yok (gaierror")
    assert result.connect == "-"
