"""f: Yahoo USDTRY=X ile TCMB döviz alış çapraz kontrolü. Sabit saat; ağ yok."""

from __future__ import annotations

import io
import json
import urllib.error
from datetime import date, datetime
from decimal import Decimal

import pytest
import src.data.fx_tcmb as fx_tcmb
from src.config import TIMEZONE, USDTRY_SYMBOL
from src.data.fx_tcmb import FxSkip, fetch_tcmb_usdtry, parse_fx
from src.data.types import Candle
from src.db.models import AssetType
from src.validation.fx_check import (
    FX_ISSUE_TYPE,
    compare,
    fx_series_accepted,
    known_rate,
    note_text,
    tr_fold,
    warning_text,
)
from tests.memory_repository import MemoryRepository

KEY = "gizli-evds-anahtari"


def _tr(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=TIMEZONE)


def _candle(day: date, close: str) -> Candle:
    value = Decimal(close)
    return Candle(date=day, open=value, high=value, low=value, close=value, volume=Decimal(0))


# --- Türkçe harfe dayanıklı seri doğrulama ---------------------------------------------


@pytest.mark.parametrize(
    ("name", "frequency"),
    [
        ("(USD) ABD Doları (Döviz Alış)", "İş Günü"),
        ("(USD) ABD DOLARI (DÖVİZ ALIŞ)", "İŞ GÜNÜ"),
        ("(usd) abd doları (döviz alış)", "iş günü"),
        ("ABD DOLARI DÖVİZ ALIŞ", "GÜNLÜK"),
        ("abd dolari doviz alis", "gunluk"),
        ("US Dollar Buying (ABD Doları Alış)", "Daily"),
    ],
)
def test_series_check_survives_turkish_case(name, frequency) -> None:
    assert fx_series_accepted(name, frequency)


@pytest.mark.parametrize(
    ("name", "frequency"),
    [
        ("(USD) ABD Doları (Döviz Satış)", "İş Günü"),
        ("(USD) ABD Doları (Efektif Alış)", "İş Günü"),
        ("(EUR) Euro (Döviz Alış)", "İş Günü"),
        ("(USD) ABD Doları (Döviz Alış)", "Haftalık"),
        ("", ""),
    ],
)
def test_series_check_rejects_other_series(name, frequency) -> None:
    assert not fx_series_accepted(name, frequency)


def test_tr_fold_maps_dotted_and_dotless_i() -> None:
    assert tr_fold("İŞ GÜNÜ") == tr_fold("iş günü") == "is gunu"
    assert tr_fold("DOLARI") == tr_fold("doları") == "dolari"
    assert tr_fold("ALIŞ") == "alis"


# --- İleriye bakma: ilan saati ---------------------------------------------------------


OBS = [
    (date(2026, 12, 17), Decimal("43.00")),
    (date(2026, 12, 18), Decimal("43.10")),
    (date(2026, 12, 21), Decimal("43.20")),
    (date(2026, 12, 22), Decimal("43.30")),
]


def test_same_day_rate_is_unknown_before_1530() -> None:
    assert known_rate(OBS, date(2026, 12, 22), _tr(2026, 12, 22, 15, 29)) == (
        date(2026, 12, 21), Decimal("43.20"),
    )
    assert known_rate(OBS, date(2026, 12, 22), _tr(2026, 12, 22, 15, 30)) == (
        date(2026, 12, 22), Decimal("43.30"),
    )


def test_rate_after_the_candle_is_never_used() -> None:
    assert known_rate(OBS, date(2026, 12, 21), _tr(2026, 12, 23, 18, 30))[0] == date(2026, 12, 21)


def test_friday_rate_carries_to_a_weekend_candle() -> None:
    result = compare([_candle(date(2026, 12, 20), "43.15")], OBS, _tr(2026, 12, 21, 9))
    assert result.status == "tamam"
    assert result.tcmb_date == date(2026, 12, 18)


def test_more_than_three_days_old_is_skipped_with_both_dates() -> None:
    result = compare([_candle(date(2026, 12, 22), "43.3")], OBS[:2], _tr(2026, 12, 23, 18, 30))
    assert result.status == "atlandı"
    assert result.reason == "TCMB 4 gün eski: 18.12 / Yahoo 22.12"
    assert "atlandı (TCMB 4 gün eski" in note_text(result)


def test_holiday_29_10_carries_the_previous_rate() -> None:
    obs = [(date(2026, 10, 28), Decimal("41.00"))]
    result = compare([_candle(date(2026, 10, 29), "41.10")], obs, _tr(2026, 10, 30, 18, 30))
    assert result.status == "tamam" and result.tcmb_date == date(2026, 10, 28)


# --- Eşik ---------------------------------------------------------------------------


def test_exactly_two_percent_is_not_a_warning() -> None:
    obs = [(date(2026, 12, 22), Decimal("40"))]
    at = _tr(2026, 12, 23, 18, 30)
    assert compare([_candle(date(2026, 12, 22), "40.80")], obs, at).status == "tamam"
    over = compare([_candle(date(2026, 12, 22), "40.804")], obs, at)
    assert over.status == "ayrıştı"
    assert "%2,01 ayrıştı" in warning_text(over)
    assert "(22.12)" in warning_text(over) and "sinyal engellenmedi" in warning_text(over)
    assert note_text(over).startswith("USD/TRY kontrol: AYRIŞTI · Yahoo 22.12 40,8040")
    assert note_text(over).endswith("fiyat kaynağı Yahoo")


# --- EVDS çekimi: beklenen sorunlar FxSkip, süre sınırı ----------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        self.close()


META = [{"SERIE_CODE": "TP.DK.USD.A.YTL", "SERIE_NAME": "(USD) ABD DOLARI (DÖVİZ ALIŞ)", "FREQUENCY_STR": "İŞ GÜNÜ"}]
SERIES = {"items": [
    {"Tarih": "21-12-2026", "TP_DK_USD_A_YTL": "43.2000"},
    {"Tarih": "22-12-2026", "TP_DK_USD_A_YTL": "43,3000"},
    {"Tarih": "19-12-2026", "TP_DK_USD_A_YTL": None},
]}


@pytest.fixture
def evds(monkeypatch):
    clock = _Clock()
    pauses: list[float] = []
    monkeypatch.setattr(fx_tcmb, "_clock", clock)
    monkeypatch.setattr(fx_tcmb, "_pause", lambda seconds: (pauses.append(seconds), setattr(clock, "now", clock.now + seconds)))
    monkeypatch.setenv("EVDS_API_KEY", KEY)
    replies: list = []
    timeouts: list[float] = []

    def fake_urlopen(request, timeout):
        timeouts.append(timeout)
        assert request.get_header("Key") == KEY
        reply = replies.pop(0)
        if callable(reply):
            return reply()
        return _Response(json.dumps(reply).encode())

    monkeypatch.setattr(fx_tcmb, "_urlopen", fake_urlopen)
    return clock, replies, pauses, timeouts


def test_fetch_reads_validated_series(evds, caplog) -> None:
    _clock, replies, _pauses, _timeouts = evds
    replies.extend([META, SERIES])
    with caplog.at_level("INFO"):
        rows = fetch_tcmb_usdtry(date(2026, 12, 23))
    assert rows == [(date(2026, 12, 21), Decimal("43.2000")), (date(2026, 12, 22), Decimal("43.3000"))]
    assert "ad=(USD) ABD DOLARI (DÖVİZ ALIŞ) frekans=İŞ GÜNÜ" in caplog.text
    assert KEY not in caplog.text and "evds3.tcmb.gov.tr/igmevdsms-dis/" not in caplog.text


def test_fetch_without_key_skips(monkeypatch) -> None:
    monkeypatch.delenv("EVDS_API_KEY", raising=False)
    with pytest.raises(FxSkip, match="anahtarı yok"):
        fetch_tcmb_usdtry(date(2026, 12, 23))


def test_unverified_series_is_skipped(evds) -> None:
    _clock, replies, _p, _t = evds
    replies.append([{"SERIE_CODE": "TP.DK.USD.A.YTL", "SERIE_NAME": "ABD Doları (Efektif Alış)", "FREQUENCY_STR": "İş Günü"}])
    with pytest.raises(FxSkip, match=r"seri doğrulanamadı \(ad=ABD Doları \(Efektif Alış\), frekans=İş Günü\)"):
        fetch_tcmb_usdtry(date(2026, 12, 23))


def test_connection_error_is_retried_once_then_skipped(evds) -> None:
    _clock, replies, pauses, _t = evds

    def down():
        raise urllib.error.URLError(TimeoutError("timed out"))

    replies.extend([down, down])
    with pytest.raises(FxSkip, match="EVDS erişilemedi: URLError"):
        fetch_tcmb_usdtry(date(2026, 12, 23))
    assert pauses == [3.0]


def test_http_error_is_skipped_without_retry(evds) -> None:
    _clock, replies, pauses, _t = evds

    def forbidden():
        raise urllib.error.HTTPError("x", 403, "Forbidden", {}, None)

    replies.append(forbidden)
    with pytest.raises(FxSkip, match="EVDS HTTP 403"):
        fetch_tcmb_usdtry(date(2026, 12, 23))
    assert pauses == []


def test_total_budget_is_40_seconds(evds) -> None:
    clock, replies, _p, timeouts = evds

    def slow_meta():
        clock.now += 30
        return _Response(json.dumps(META).encode())

    replies.append(slow_meta)
    with pytest.raises(FxSkip, match="^süre$") as raised:
        replies.append(lambda: (setattr(clock, "now", clock.now + 11), _Response(b"{}"))[1])
        fetch_tcmb_usdtry(date(2026, 12, 23))
    assert raised.value.reason == "süre"
    assert timeouts[0] == 15.0 and timeouts[1] == pytest.approx(10.0)


def test_parse_ignores_bad_rows() -> None:
    assert parse_fx({"items": [{"Tarih": "bad", "TP_DK_USD_A_YTL": "1"}, {"Tarih": "22-12-2026", "TP_DK_USD_A_YTL": "0"}]}) == []


# --- runner.attach_fx_check ----------------------------------------------------------


def _repo_with_usdtry(close: str = "43.40") -> tuple[MemoryRepository, int]:
    repo = MemoryRepository()
    asset = repo.add_asset(symbol=USDTRY_SYMBOL, name="Dolar/TL", asset_type=AssetType.commodity, is_benchmark=True)
    repo.upsert_prices(asset.id, [_candle(date(2026, 12, 21), "43.25"), _candle(date(2026, 12, 22), close)])
    return repo, asset.id


AT = _tr(2026, 12, 23, 18, 30)


@pytest.mark.parametrize(
    "reason", ["EVDS erişilemedi: URLError", "seri doğrulanamadı (ad=-, frekans=-)", "süre", "EVDS HTTP 403"]
)
def test_expected_evds_problems_only_leave_a_note(monkeypatch, reason) -> None:
    import src.jobs.runner as runner

    def skip(_today):
        raise FxSkip(reason)

    monkeypatch.setattr(runner, "fetch_tcmb_usdtry", skip)
    repo, _ = _repo_with_usdtry()
    text, outgoing, failure = runner.attach_fx_check(repo, AT)
    assert failure is None and outgoing is None
    assert text == f"USD/TRY kontrol: atlandı ({reason}) · fiyat kaynağı Yahoo"
    assert repo.issues == []


def test_divergence_records_unblocking_issue_and_warns_once_per_candle(monkeypatch) -> None:
    import src.jobs.runner as runner

    monkeypatch.setattr(runner, "fetch_tcmb_usdtry", lambda _today: [(date(2026, 12, 22), Decimal("42.00"))])
    repo, asset_id = _repo_with_usdtry("43.40")
    text, outgoing, failure = runner.attach_fx_check(repo, AT)
    assert failure is None and "AYRIŞTI" in text
    assert outgoing is not None and outgoing.label == "kur uyarısı"
    assert repo.issues == [{
        "asset_id": asset_id,
        "issue_date": date(2026, 12, 22),
        "issue_type": FX_ISSUE_TYPE,
        "details": {
            "left_source": "Yahoo USDTRY=X",
            "right_source": "TCMB döviz alış",
            "left_date": "2026-12-22",
            "right_date": "2026-12-22",
            "left_close": "43.40",
            "right_close": "42.00",
            "gap_pct": format(abs(Decimal("43.40") / Decimal("42.00") - 1) * 100, "f"),
        },
        "excluded_until": None,
    }]
    assert not repo.is_signal_blocked(asset_id, date(2026, 12, 23))
    assert all(price.close != Decimal("42.00") for price in repo.get_prices(asset_id))
    # Aynı mum için ikinci koşu: kayıt ve uyarı tekrarlanmaz.
    _text, again, _failure = runner.attach_fx_check(repo, AT)
    assert again is None and len(repo.issues) == 1


def test_unexpected_code_error_goes_to_errors(monkeypatch) -> None:
    import src.jobs.runner as runner

    def broken(_today):
        raise KeyError("beklenmeyen")

    monkeypatch.setattr(runner, "fetch_tcmb_usdtry", broken)
    repo, _ = _repo_with_usdtry()
    text, outgoing, failure = runner.attach_fx_check(repo, AT)
    assert outgoing is None and text.startswith("USD/TRY kontrol: hata")
    assert failure is not None and failure["stage"] == "kur_kontrol"
