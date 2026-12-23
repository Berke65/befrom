"""g4: token ve ping adresi hiçbir log, hata kaydı ya da traceback'te görünmez;
Telegram yeniden denemesi bugünkü gibi sürer; gönderim parça ve message_id ile loglanır."""

from __future__ import annotations

import io
import logging

import pytest
import requests
from src.notify import telegram
from src.notify.healthchecks import ping_url
from src.notify.redact import redact
from src.notify.telegram import Outgoing, TelegramError, send_outgoing

TOKEN = "123456789:AAH-secretTokenValue_xyz"
CHAT = "-1009876543210"
URL_PATH = f"/bot{TOKEN}/sendMessage"
PING = "https://hc-ping.com/1b2c3d4e-5f60-4a7b-8c9d-0e1f2a3b4c5d"


class _Resp:
    def __init__(self, status: int, body: dict | None) -> None:
        self.status_code = status
        self._body = body

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(
                f"{self.status_code} Client Error: x for url: https://api.telegram.org{URL_PATH}",
                response=self,
            )

    def json(self) -> dict:
        if self._body is None:
            raise ValueError("no json")
        return self._body


def _ok(message_id: int) -> _Resp:
    return _Resp(200, {"ok": True, "result": {"message_id": message_id}})


@pytest.fixture
def no_sleep(monkeypatch) -> list[float]:
    delays: list[float] = []
    monkeypatch.setattr("src.data.retry.time.sleep", lambda seconds: delays.append(seconds))
    return delays


def _formatted_logs(caplog) -> str:
    """Kayıtları üretimdeki biçimleyiciyle (traceback dahil) metne çevirir."""
    from src.logging_setup import _IstanbulFormatter

    formatter = _IstanbulFormatter("%(levelname)s %(name)s: %(message)s")
    return "\n".join(formatter.format(record) for record in caplog.records)


def _assert_clean(text: str) -> None:
    assert TOKEN not in text
    assert TOKEN.split(":")[1] not in text
    assert CHAT not in text
    assert "1b2c3d4e-5f60" not in text


# --- redact --------------------------------------------------------------------------


def test_redact_masks_bot_token_and_ping_addresses() -> None:
    assert redact(f"url: https://api.telegram.org{URL_PATH}") == "url: https://api.telegram.org/bot***/sendMessage"
    assert redact(f"{PING}/fail") == "https://hc-ping.com/***"
    assert "1b2c3d4e" not in redact("Max retries exceeded with url: /1b2c3d4e-5f60-4a7b-8c9d-0e1f2a3b4c5d/fail")
    assert redact("sıradan metin 42") == "sıradan metin 42"


# --- Telegram: her hata türü maskelenir, traceback dahil ------------------------------


@pytest.mark.parametrize(
    "failure",
    [
        lambda: _Resp(401, {"ok": False, "description": "Unauthorized"}),
        lambda: (_ for _ in ()).throw(
            requests.Timeout(f"HTTPSConnectionPool(host='api.telegram.org'): Read timed out. (url: {URL_PATH})")
        ),
        lambda: (_ for _ in ()).throw(
            requests.ConnectionError(f"Max retries exceeded with url: {URL_PATH} (Caused by NewConnectionError)")
        ),
    ],
    ids=["http-401", "timeout", "connection"],
)
def test_telegram_failures_never_carry_the_token(monkeypatch, no_sleep, caplog, failure) -> None:
    def fake_post(url, json, timeout):
        assert TOKEN in url  # adres gerçekten token taşıyor
        result = failure()
        return next(result) if hasattr(result, "__next__") else result

    monkeypatch.setattr(telegram.requests, "post", fake_post)
    with caplog.at_level(logging.INFO), pytest.raises(TelegramError) as raised:
        send_outgoing(TOKEN, CHAT, [Outgoing(text="karne", label="karne")])
    error = raised.value
    _assert_clean(str(error))
    assert error.__cause__ is None and error.__suppress_context__  # zincir kesik
    try:
        raise error
    except TelegramError:
        logging.getLogger("src.jobs.runner").exception("Telegram gönderilemedi")
    text = _formatted_logs(caplog)
    _assert_clean(text)
    assert "Ağ çağrısı başarısız (1/3)" in text  # yeniden deneme uyarısı da temiz
    assert len(no_sleep) == 2


def test_formatter_masks_traceback_and_chained_errors() -> None:
    from src.logging_setup import _IstanbulFormatter

    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(_IstanbulFormatter("%(message)s"))
    log = logging.getLogger("test.redact.chain")
    log.addHandler(handler)
    log.propagate = False
    try:
        try:
            raise requests.ConnectionError(f"url: {URL_PATH}")
        except requests.ConnectionError as inner:
            raise RuntimeError(f"ping {PING} düştü") from inner
    except RuntimeError:
        log.exception("hata %s", f"https://api.telegram.org{URL_PATH}")
    finally:
        log.removeHandler(handler)
    output = stream.getvalue()
    assert "Traceback" in output and "ConnectionError" in output
    _assert_clean(output)


def test_runner_error_records_are_masked() -> None:
    import inspect

    import src.jobs.runner as runner

    source = inspect.getsource(runner)
    assert "str(exc)[:500]" not in source.replace("redact(str(exc))[:500]", "")


# --- Healthchecks --------------------------------------------------------------------


@pytest.mark.parametrize(
    "error",
    [
        requests.HTTPError("500 Server Error for url: " + PING + "/fail"),
        requests.ConnectionError("Max retries exceeded with url: /1b2c3d4e-5f60-4a7b-8c9d-0e1f2a3b4c5d/fail"),
    ],
    ids=["http", "connection"],
)
def test_healthchecks_warning_never_shows_the_ping_address(monkeypatch, caplog, error) -> None:
    def fake_get(url, timeout):
        raise error

    monkeypatch.setattr("src.notify.healthchecks.requests.get", fake_get)
    with caplog.at_level(logging.INFO):
        ping_url(PING, "fail", "report")
    text = _formatted_logs(caplog)
    assert "Healthchecks pingi başarısız (report/fail)" in text
    assert PING not in text and "1b2c3d4e" not in text


def test_missing_ping_address_is_logged_as_skipped(caplog) -> None:
    with caplog.at_level(logging.INFO):
        ping_url(None, "success", "report")
    assert "HC_PING_REPORT tanımlı değil, ping atlandı (report/success)" in caplog.text


# --- Yeniden deneme bugünkü gibi ----------------------------------------------------


def test_timeout_then_500_then_success_is_retried_like_before(monkeypatch, no_sleep, caplog) -> None:
    replies = iter([
        requests.Timeout("Read timed out"),
        _Resp(500, {"ok": False, "description": "Internal"}),
        _ok(812),
    ])

    def fake_post(url, json, timeout):
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(telegram.requests, "post", fake_post)
    with caplog.at_level(logging.INFO):
        send_outgoing(TOKEN, CHAT, [Outgoing(text="karne metni", label="karne")])
    assert no_sleep == [2.0, 4.0]
    assert "Telegram gönderildi: karne, 1 parça, message_id=[812]" in caplog.text
    _assert_clean(_formatted_logs(caplog))


def test_429_is_retried_three_times_then_raises_masked(monkeypatch, no_sleep) -> None:
    calls: list[str] = []

    def fake_post(url, json, timeout):
        calls.append(url)
        return _Resp(429, {"ok": False, "description": "Too Many Requests: retry after 3"})

    monkeypatch.setattr(telegram.requests, "post", fake_post)
    with pytest.raises(TelegramError) as raised:
        send_outgoing(TOKEN, CHAT, [Outgoing(text="x")])
    assert len(calls) == 3 and no_sleep == [2.0, 4.0]
    assert "HTTP 429: Too Many Requests" in str(raised.value)
    _assert_clean(str(raised.value))


def test_ok_false_is_retried_like_before(monkeypatch, no_sleep) -> None:
    replies = iter([_Resp(200, {"ok": False, "description": "flood"}), _ok(5)])
    monkeypatch.setattr(telegram.requests, "post", lambda url, json, timeout: next(replies))
    linked, _cleared = send_outgoing(TOKEN, CHAT, [Outgoing(text="x", signal_id=9)])
    assert linked == [(9, 5)] and no_sleep == [2.0]


# --- Gönderim logu -------------------------------------------------------------------


def test_send_log_has_label_parts_and_message_ids_but_no_secrets(monkeypatch, caplog) -> None:
    ids = iter([101, 102])
    monkeypatch.setattr(telegram.requests, "post", lambda url, json, timeout: _ok(next(ids)))
    with caplog.at_level(logging.INFO):
        send_outgoing(TOKEN, CHAT, [
            Outgoing(text="a" * 5000, label="karne"),
            Outgoing(text="   ", label="tarama"),
        ])
    assert "Telegram gönderildi: karne, 2 parça, message_id=[101, 102]" in caplog.text
    assert "Telegram: boş mesaj atlandı: tarama" in caplog.text
    _assert_clean(caplog.text)
