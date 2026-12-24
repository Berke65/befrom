"""Tek veritabanı hatası taramayı düşürmesin (ROADMAP bilinen 1 ve 7), bellekte.

_TxRepo Postgres'in transaction anlamını taklit eder:
  - bir çağrı hata verince transaction bozulur; savepoint dışında sonraki her çağrı
    "current transaction is aborted" ile düşer;
  - savepoint istisnayla kapanırsa içerideki bellek yazmaları geri alınır ve
    transaction yeniden kullanılır;
  - SAVEPOINT'ten önceki flush düşerse geri dönülecek yer yoktur, oturum kullanılamaz;
  - RELEASE düşerse SQLAlchemy savepoint'e geri döner, oturum kullanılır kalır;
  - bağlantı koptuysa (connection_invalidated) hiçbir şey kurtarmaz.
Bellekteki MemoryRepository'nin begin_nested'i hiçbir şey yapmadığı için bu hatalar
orada görünmez. Gerçek Postgres karşılıkları tests/test_db_isolation.py'de (yalnız CI).
"""

from __future__ import annotations

import inspect
import logging
from dataclasses import replace
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
import src.jobs.runner as runner
from sqlalchemy.exc import DataError, InternalError, OperationalError
from src.db.models import AssetType
from src.jobs.runner import _evaluate, _scan
from tests.test_pipeline import _SCALE_NOW, _SCALE_SIGNAL, _SCALE_START, _add_shadow, _bars_from
from tests.test_scan_freeze import (
    BIST_AT,
    BIST_DAY,
    WEIGHTS,
    _capture,
    _FakeSession,
    _feed,
    _freeze,
    _FreezeRepo,
    _series,
    _settings,
)

SLOT = "bist 2026-12-22 18:30"  # BIST_AT'te son deneme değil: gecikme kontrolü koşar


def _db_error(text: str = "test: yazma reddedildi") -> DataError:
    return DataError("INSERT INTO data_quality_issues ...", {}, Exception(text))


def _lost_error() -> OperationalError:
    return OperationalError(
        "SELECT 1", {}, Exception("server closed the connection unexpectedly"),
        connection_invalidated=True,
    )


def _aborted_error() -> InternalError:
    return InternalError(
        "SELECT 1", {},
        Exception("current transaction is aborted, commands ignored until end of transaction block"),
    )


def _lost_in_chain(exc: BaseException | None) -> bool:
    while exc is not None:
        if getattr(exc, "connection_invalidated", False):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


class _TxSavepoint:
    def __init__(self, session: _TxSession) -> None:
        self.session = session
        self.saved: tuple | None = None
        self.number = 0
        self.fail_on_exit: Exception | None = None

    def __enter__(self) -> _TxSavepoint:
        s = self.session
        s.check()
        s.opened += 1
        self.number = s.opened
        if self.number in s.fail_enter:
            # SAVEPOINT'ten önceki flush düştü: geri dönülecek savepoint yok.
            s.is_active = False
            raise s.fail_enter[self.number]
        self.saved = s.repo._snapshot()
        s.stack.append(self)
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        s = self.session
        s.stack.pop()
        if s.lost:
            if exc_type is None:
                raise _lost_error()
            return False
        if exc_type is None and self.fail_on_exit is not None:
            # RELEASE düştü: SQLAlchemy savepoint'e geri döner, oturum kullanılır kalır.
            s.repo._restore(self.saved)
            s.aborted = False
            raise self.fail_on_exit
        if exc_type is not None:
            s.repo._restore(self.saved)
            s.aborted = False
            return False
        if s.aborted:
            raise _aborted_error()
        return False


class _TxSession:
    def __init__(self, repo: _TxRepo) -> None:
        self.repo = repo
        self.aborted = False
        self.lost = False
        self.is_active = True
        self.opened = 0
        self.stack: list[_TxSavepoint] = []
        self.fail_enter: dict[int, Exception] = {}

    def check(self) -> None:
        if self.lost:
            raise _lost_error()
        if self.aborted or not self.is_active:
            raise _aborted_error()

    def begin_nested(self) -> _TxSavepoint:
        return _TxSavepoint(self)


_FREE = frozenset(
    {"add_asset", "fail", "alembic_revision", "claim_slot", "set_slot_status", "start_run", "finish_run"}
)


class _TxRepo(_FreezeRepo):
    """_FreezeRepo + Postgres transaction anlamı + run() için kayıt yüzeyi."""

    def __init__(self) -> None:
        super().__init__()
        self.session = _TxSession(self)
        self.failures: dict[tuple[str, int | None], tuple[int, Exception, str]] = {}
        self.calls: dict[tuple[str, int | None], int] = {}
        self.trace: list[tuple[str, int | None]] = []
        self.finished: list[dict] = []
        self.slot_status: list[tuple[str, str]] = []

    def fail(
        self, name: str, asset_id: int, exc: Exception | None = None, *, nth: int = 1,
        where: str = "call",
    ) -> None:
        """name(asset_id) çağrısının nth'inde: where="call" çağrı düşer; "release" çağrı
        başarılı olur ama içinde bulunduğu savepoint'in RELEASE'i düşer."""
        self.failures[(name, asset_id)] = (nth, exc if exc is not None else _db_error(), where)

    def _snapshot(self) -> tuple:
        return (
            [dict(item) for item in self.issues],
            {key: list(value) for key, value in self.prices.items()},
            dict(self.first_seen),
            dict(self.settings),
        )

    def _restore(self, saved: tuple) -> None:
        issues, prices, first_seen, settings = saved
        self.issues = [dict(item) for item in issues]
        self.prices = {key: list(value) for key, value in prices.items()}
        self.first_seen = dict(first_seen)
        self.settings = dict(settings)

    def __getattribute__(self, name: str):
        attr = object.__getattribute__(self, name)
        if name.startswith("_") or name in _FREE or not inspect.ismethod(attr):
            return attr
        session = object.__getattribute__(self, "session")
        failures = object.__getattribute__(self, "failures")
        calls = object.__getattribute__(self, "calls")
        trace = object.__getattribute__(self, "trace")

        def call(*args, **kwargs):
            first = args[0] if args else None
            asset_id = kwargs.get("asset_id", first if isinstance(first, int) else None)
            key = (name, asset_id)
            trace.append(key)  # düşen çağrılar da: kesintiden sonra deneneni görmek için
            session.check()
            if key in failures:
                calls[key] = calls.get(key, 0) + 1
                nth, exc, where = failures[key]
                if calls[key] == nth:
                    if where == "release":
                        result = attr(*args, **kwargs)
                        if session.stack:
                            session.stack[-1].fail_on_exit = exc
                        return result
                    if getattr(exc, "connection_invalidated", False):
                        session.lost = True
                    else:
                        session.aborted = True
                    raise exc
            return attr(*args, **kwargs)

        return call

    # run() yüzeyi
    def alembic_revision(self) -> str | None:
        from src.db.schema_guard import code_revision

        return code_revision()

    def claim_slot(self, slot: str) -> bool:
        return True

    def set_slot_status(self, slot: str, status: str) -> None:
        self.slot_status.append((slot, status))

    def start_run(self, run_type: str):
        return SimpleNamespace(id=1, run_type=run_type)

    def finish_run(self, run, **kwargs) -> None:
        self.finished.append(dict(kwargs))


# --- Dünya --------------------------------------------------------------------------------


def _signal() -> list:
    return _series(BIST_DAY, "100", "1.001", spike=True)  # puan 7: sinyal


def _jump() -> list:
    return _series(BIST_DAY, "100", "1.001", jump="1.12")  # şüpheli sıçrama: kalite kaydı


def _stale() -> list:
    return _series(date(2026, 12, 18), "100", "1.001")  # bayat


def _world(monkeypatch, plan: dict, *, repo=None, stored: dict | None = None, blocked=()) -> tuple:
    repo = repo if repo is not None else _TxRepo()
    repo.weights["stock"] = dict(WEIGHTS)
    repo.settings["random_seed"] = "dondurma-tohumu"
    ids = {}
    for symbol in plan:
        ids[symbol] = repo.add_asset(symbol=symbol, name=symbol.split(".")[0], asset_type=AssetType.stock).id
    for symbol, bars in (stored or {}).items():
        repo.upsert_prices(ids[symbol], bars)
    for symbol in blocked:
        repo.add_quality_issue(
            asset_id=ids[symbol], issue_date=date(2026, 12, 19), issue_type="suspicious_move",
            details={"change_pct": "15"}, excluded_until=date(2026, 12, 26),
        )
    _feed(monkeypatch, plan)
    _freeze(monkeypatch, BIST_AT)
    return repo, ids


def _signals(repo) -> list[str]:
    by_id = {asset.id: asset.symbol for asset in repo.assets}
    return [by_id[signal.asset_id] for signal in repo.signals]


def _stages(stats) -> list[tuple[str, str]]:
    return [(item["symbol"], item["stage"]) for item in stats.errors]


def _spy_random(monkeypatch) -> list[list[str]]:
    seen: list[list[str]] = []
    real = runner.place_random

    def spy(repo, budget, created, eligible, holdings=None):
        seen.append([item.symbol for item in eligible])
        return real(repo, budget, created, eligible, holdings)

    monkeypatch.setattr(runner, "place_random", spy)
    return seen


def _logged_error(caplog, symbol: str) -> bool:
    return any(
        record.levelno == logging.ERROR and symbol in record.getMessage() and record.exc_info
        for record in caplog.records
    )


def _calls_after(repo: _TxRepo, name: str, asset_id: int) -> list[tuple[str, int | None]]:
    """Düşen çağrıdan sonra denenen repository çağrıları (logdan bağımsız)."""
    index = repo.trace.index((name, asset_id), 0)
    nth = repo.failures[(name, asset_id)][0]
    for _ in range(nth - 1):
        index = repo.trace.index((name, asset_id), index + 1)
    return repo.trace[index + 1 :]


def _scored_failures(caplog) -> list[str]:
    return [record.getMessage() for record in caplog.records if "puanlanamadı" in record.getMessage()]


# --- 1. Kalite kaydı ------------------------------------------------------------------------


def test_quality_write_failure_keeps_the_scan_and_names_the_asset(monkeypatch, caplog) -> None:
    repo, ids = _world(monkeypatch, {"JJJ.IS": _jump(), "AAA.IS": _signal()})
    repo.fail("add_quality_issue", ids["JJJ.IS"])

    with caplog.at_level(logging.INFO):
        stats = _scan(repo, _settings(), "BIST", ["stock"])

    assert _stages(stats) == [("JJJ.IS", "kalite_kayit")]
    assert "reddedildi" in stats.errors[0]["message"]
    assert _signals(repo) == ["AAA.IS"]
    # Seçenek A: "sorun bulundu" uyarısı yine yazılır.
    assert [item["symbol"] for item in stats.warnings] == ["JJJ"]
    assert repo.issues == []
    assert _logged_error(caplog, "JJJ.IS")
    assert _scored_failures(caplog) == []


def test_blocked_asset_whose_exclusion_read_fails_gets_only_an_error_line(monkeypatch) -> None:
    repo, ids = _world(
        monkeypatch, {"KKK.IS": _signal(), "AAA.IS": _signal()}, blocked=("KKK.IS",)
    )
    repo.fail("exclusion_until", ids["KKK.IS"])

    stats = _scan(repo, _settings(), "BIST", ["stock"])

    assert _stages(stats) == [("KKK.IS", "kalite_kayit")]
    # Savepoint geri alındı: içeride üretilecek "... tarihine kadar sinyal yok" uyarısı yok.
    assert stats.warnings == []
    assert _signals(repo) == ["AAA.IS"]


def test_release_failure_is_isolated_like_a_write_failure(monkeypatch) -> None:
    repo, ids = _world(monkeypatch, {"JJJ.IS": _jump(), "AAA.IS": _signal()})
    repo.fail("add_quality_issue", ids["JJJ.IS"], where="release")

    stats = _scan(repo, _settings(), "BIST", ["stock"])

    assert _stages(stats) == [("JJJ.IS", "kalite_kayit")]
    assert [item["symbol"] for item in stats.warnings] == ["JJJ"]
    assert repo.issues == []
    assert _signals(repo) == ["AAA.IS"]


def test_flush_failure_before_the_savepoint_stops_the_scan(monkeypatch) -> None:
    """Geri dönülecek savepoint yoksa transaction gitmiştir: varlık varlık sürmez."""
    repo, _ids = _world(monkeypatch, {"AAA.IS": _signal()})
    repo.session.fail_enter[1] = _db_error("test: flush düştü")

    with pytest.raises(DataError):
        _scan(repo, _settings(), "BIST", ["stock"])


# --- 2. Savepoint geri alınınca bellek kaydı kalmaz; hatasız durumda sıra aynı ----------------


def _scaled(bars: list, factor: str) -> list:
    f = Decimal(factor)
    return [
        replace(bar, open=bar.open * f, high=bar.high * f, low=bar.low * f, close=bar.close * f)
        for bar in bars
    ]


def test_rolled_back_scale_check_leaves_no_log_issue_or_warning(monkeypatch, caplog) -> None:
    stored = _signal()
    repo, ids = _world(
        monkeypatch, {"CCC.IS": _scaled(stored, "0.5"), "AAA.IS": _signal()}, stored={"CCC.IS": stored}
    )
    repo.fail("upsert_prices", ids["CCC.IS"])

    with caplog.at_level(logging.INFO):
        stats = _scan(repo, _settings(), "BIST", ["stock"])

    assert _stages(stats) == [("CCC.IS", "fiyat_kayit")]
    assert repo.issues == []
    assert repo.prices[ids["CCC.IS"]] == stored
    assert not any("fiyat geçmişi" in record.getMessage() for record in caplog.records)
    assert stats.warnings == []
    assert _signals(repo) == ["AAA.IS"]


def _busy_world(monkeypatch, repo) -> tuple:
    stored = _signal()
    return _world(
        monkeypatch,
        {
            "AAA.IS": _signal(),
            "BBB.IS": _series(BIST_DAY, "50", "1.001", spike=True),
            "CCC.IS": _scaled(stored, "0.5"),
            "JJJ.IS": _jump(),
            "KKK.IS": _signal(),
            "QQQ.IS": _stale(),
        },
        repo=repo,
        stored={"CCC.IS": stored},
        blocked=("KKK.IS",),
    )


def test_without_failures_savepoints_change_nothing(monkeypatch, caplog) -> None:
    captures = []
    for repo in (_FreezeRepo(), _TxRepo()):
        repo, _ids = _busy_world(monkeypatch, repo)
        caplog.clear()
        with caplog.at_level(logging.INFO):
            stats = _scan(repo, _settings(), "BIST", ["stock"], defer_bist=True)
        captures.append(_capture(repo, stats, caplog.records))

    plain, isolated = captures
    assert plain["errors"] == []
    assert plain["created"] > 0 and plain["warnings"] and plain["issues"]
    assert isolated == plain


# --- 3. Bağlantı koptuysa yukarı fırlat ------------------------------------------------------


def test_lost_connection_in_the_quality_write_stops_the_scan_at_once(monkeypatch, caplog) -> None:
    repo, ids = _world(monkeypatch, {"JJJ.IS": _jump(), "AAA.IS": _signal()})
    repo.fail("add_quality_issue", ids["JJJ.IS"], _lost_error())

    with caplog.at_level(logging.INFO), pytest.raises(Exception) as caught:
        _scan(repo, _settings(), "BIST", ["stock"])

    assert _lost_in_chain(caught.value)
    assert _calls_after(repo, "add_quality_issue", ids["JJJ.IS"]) == [], "kesintiden sonra varlık okundu"
    assert _scored_failures(caplog) == []


def test_lost_connection_while_storing_prices_stops_the_scan(monkeypatch) -> None:
    repo, ids = _world(monkeypatch, {"AAA.IS": _signal(), "BBB.IS": _signal()})
    repo.fail("upsert_prices", ids["AAA.IS"], _lost_error())

    with pytest.raises(Exception) as caught:
        _scan(repo, _settings(), "BIST", ["stock"])

    assert _lost_in_chain(caught.value)
    assert _calls_after(repo, "upsert_prices", ids["AAA.IS"]) == [], "kesintiden sonra varlık okundu"


def test_lost_connection_in_the_delay_check_stops_the_scan(monkeypatch) -> None:
    repo, ids = _world(monkeypatch, {"AAA.IS": _signal(), "BBB.IS": _signal()})
    repo.fail("get_prices", ids["AAA.IS"], _lost_error(), nth=2)

    with pytest.raises(Exception) as caught:
        _scan(repo, _settings(), "BIST", ["stock"], defer_bist=True)

    assert _lost_in_chain(caught.value)
    assert _calls_after(repo, "get_prices", ids["AAA.IS"]) == [], "kesintiden sonra varlık okundu"


# --- 4. Koşu durumu ve healthchecks ---------------------------------------------------------


def _patch_run(monkeypatch, repo) -> list[str]:
    pings: list[str] = []
    monkeypatch.setattr(runner, "get_session_factory", lambda: _FakeSession)
    monkeypatch.setattr(runner, "Repository", lambda _session: repo)
    monkeypatch.setattr(runner, "get_settings", _settings)
    monkeypatch.setattr(runner, "setup_logging", lambda: None)
    for name in ("seed_assets", "seed_rule_weights", "seed_settings"):
        monkeypatch.setattr(runner, name, lambda _repo: None)
    monkeypatch.setattr(runner, "refresh_deposit", lambda _repo, _today: None)
    monkeypatch.setattr(runner, "sync_shadow", lambda *_a: None)
    monkeypatch.setattr(runner, "sync_random", lambda *_a: None)
    monkeypatch.setattr(runner, "attach_tracking", lambda *_a: None)
    monkeypatch.setattr(runner, "attach_stop_alerts", lambda *_a: ("stop kontrolü: yamalı", None))
    monkeypatch.setattr(runner, "attach_fx_check", lambda *_a: ("USD/TRY kontrol: yamalı", None, None))

    def send(_token, _chat, items, *, sent=None):
        if sent is not None:
            sent.extend(items)
        return [], []

    monkeypatch.setattr(runner, "send_outgoing", send)
    monkeypatch.setattr(runner, "ping_mode", lambda _mode, event, _urls: pings.append(event))
    return pings


def test_quality_write_failure_makes_the_run_partial_and_pings_fail(monkeypatch) -> None:
    repo, ids = _world(monkeypatch, {"JJJ.IS": _jump(), "AAA.IS": _signal()})
    repo.fail("add_quality_issue", ids["JJJ.IS"])
    pings = _patch_run(monkeypatch, repo)

    status = runner.run("bist", slot=SLOT)

    assert status == "partial"
    assert pings == ["fail"]
    finished = repo.finished[-1]
    assert finished["status"] == "partial"
    assert [(item["symbol"], item["stage"]) for item in finished["errors"]] == [("JJJ.IS", "kalite_kayit")]
    assert finished["signals_created"] == 1


def test_every_asset_failing_to_store_prices_is_not_success(monkeypatch) -> None:
    stored = {"AAA.IS": _signal(), "BBB.IS": _signal()}
    repo, ids = _world(monkeypatch, {"AAA.IS": _signal(), "BBB.IS": _signal()}, stored=stored)
    for asset_id in ids.values():
        repo.fail("upsert_prices", asset_id)
    pings = _patch_run(monkeypatch, repo)

    status = runner.run("bist", slot=SLOT)

    assert status == "partial"
    assert pings == ["fail"]
    finished = repo.finished[-1]
    assert finished["status"] == "partial"
    assert [(item["symbol"], item["stage"]) for item in finished["errors"]] == [
        ("AAA.IS", "fiyat_kayit"),
        ("BBB.IS", "fiyat_kayit"),
    ]
    assert finished["signals_created"] == 0
    assert repo.signals == [] and repo.paper == []


def test_every_asset_failing_to_store_prices_with_nothing_stored_defers_but_is_not_success(
    monkeypatch,
) -> None:
    """Saklı fiyat yok → gecikme kontrolü hepsini bayat görür, slot bekler. waiting kaydına
    fiyat_kayit hataları yazılır (Yahoo "fiyat" hataları bugünkü gibi yazılmaz)."""
    repo, ids = _world(monkeypatch, {"AAA.IS": _signal(), "BBB.IS": _signal()})
    for asset_id in ids.values():
        repo.fail("upsert_prices", asset_id)
    pings = _patch_run(monkeypatch, repo)

    status = runner.run("bist", slot=SLOT)

    assert status == "partial"
    assert pings == ["fail"]
    assert repo.slot_status == [(SLOT, "waiting")]
    finished = repo.finished[-1]
    assert finished["status"] == "waiting"
    assert [(item["symbol"], item["stage"]) for item in finished["errors"]] == [
        ("AAA.IS", "fiyat_kayit"),
        ("BBB.IS", "fiyat_kayit"),
    ]


def test_deferral_with_an_unreadable_stock_waits_but_is_not_success(monkeypatch) -> None:
    """2 bayat / 3 okunabilen → ertelenir (okunamayan sayımdan çıkar, taze sayılsa
    ertelenmezdi). waiting kaydına yalnız gecikme hatası yazılır; koşu success değil."""
    repo, ids = _world(
        monkeypatch,
        {"AAA.IS": _stale(), "BBB.IS": _stale(), "CCC.IS": _signal(), "DDD.IS": _signal()},
    )
    repo.fail("get_prices", ids["CCC.IS"], nth=2)  # 1: ölçek kontrolü, 2: gecikme
    pings = _patch_run(monkeypatch, repo)

    status = runner.run("bist", slot=SLOT)

    assert status == "partial"
    assert pings == ["fail"]
    assert repo.slot_status == [(SLOT, "waiting")]
    finished = repo.finished[-1]
    assert finished["status"] == "waiting"
    assert [(item["symbol"], item["stage"]) for item in finished["errors"]] == [("CCC.IS", "gecikme")]
    assert repo.signals == []


def test_lost_connection_fails_the_run_as_today(monkeypatch) -> None:
    repo, ids = _world(monkeypatch, {"JJJ.IS": _jump(), "AAA.IS": _signal()})
    repo.fail("add_quality_issue", ids["JJJ.IS"], _lost_error())
    pings = _patch_run(monkeypatch, repo)

    with pytest.raises(Exception) as caught:
        runner.run("bist", slot=SLOT)

    assert _lost_in_chain(caught.value)
    assert _calls_after(repo, "add_quality_issue", ids["JJJ.IS"]) == [], "kesintiden sonra varlık okundu"
    assert pings == ["fail"]
    assert repo.finished[-1]["status"] == "failed"
    assert (SLOT, "failed") in repo.slot_status


# --- 6. fiyat_kayit / gecikme alan varlık ne sinyale ne rastgele havuza girer -----------------


def test_asset_whose_prices_could_not_be_stored_gets_no_signal_and_no_random_slot(monkeypatch) -> None:
    stored = _signal()
    repo, ids = _world(
        monkeypatch, {"AAA.IS": _signal(), "CCC.IS": _signal()}, stored={"CCC.IS": stored}
    )
    repo.fail("upsert_prices", ids["CCC.IS"])
    seen = _spy_random(monkeypatch)

    stats = _scan(repo, _settings(), "BIST", ["stock"])

    assert _stages(stats) == [("CCC.IS", "fiyat_kayit")]
    assert _signals(repo) == ["AAA.IS"]
    assert seen == [["AAA.IS"]]
    assert all(row.state.asset_id != ids["CCC.IS"] for row in repo.paper)


def test_stock_unreadable_in_the_delay_check_gets_no_signal_and_no_random_slot(monkeypatch) -> None:
    """1 bayat / 2 okunabilen → ertelenmez (okunamayan bayat sayılsaydı ertelenirdi)."""
    repo, ids = _world(
        monkeypatch, {"AAA.IS": _stale(), "CCC.IS": _signal(), "DDD.IS": _signal()}
    )
    repo.fail("get_prices", ids["CCC.IS"], nth=2)  # 1: ölçek kontrolü, 2: gecikme
    seen = _spy_random(monkeypatch)

    stats = _scan(repo, _settings(), "BIST", ["stock"], defer_bist=True)

    assert stats.deferred is False
    assert _stages(stats) == [("CCC.IS", "gecikme")]
    assert _signals(repo) == ["DDD.IS"]
    assert seen == [["DDD.IS"]]
    assert all(row.state.asset_id != ids["CCC.IS"] for row in repo.paper)


# --- 5. Ölçüm: fiyatı yazılamayan varlıktan eksik mumla resmi sonuç yazılmaz ------------------


def _eval_world(monkeypatch, *, stock_bars: int, bench_bars: int):
    repo = _TxRepo()
    stock = repo.add_asset(symbol="AHGAZ.IS", name="Ahlatcı Doğalgaz", asset_type=AssetType.stock)
    bench = repo.add_asset(
        symbol="XU100.IS", name="BIST 100", asset_type=AssetType.stock,
        is_active=False, is_benchmark=True,
    )
    repo.create_signal(
        asset_id=stock.id, signal_date=_SCALE_SIGNAL, price=Decimal("116"), total_score=Decimal("6"),
        triggered_rules=[], indicators_snapshot={}, suggested_amount_try=Decimal("1160"),
        suggested_quantity=Decimal("10"), suggested_stop_price=Decimal("105"),
    )
    _add_shadow(repo, 1)
    repo.upsert_prices(stock.id, _bars_from(_SCALE_START, stock_bars))
    repo.upsert_prices(bench.id, _bars_from(_SCALE_START, bench_bars))
    full = _bars_from(_SCALE_START, 40)
    _feed(monkeypatch, {stock.symbol: full, bench.symbol: full})
    return repo, stock, bench


def _control_final(monkeypatch):
    control, _stock, _bench = _eval_world(monkeypatch, stock_bars=40, bench_bars=40)
    _evaluate(control, now=_SCALE_NOW)
    final = control.results[(1, 20)]
    assert final.is_final is True
    return final


def test_stock_whose_prices_failed_gets_no_final_and_is_measured_next_run(monkeypatch) -> None:
    expected = _control_final(monkeypatch)
    repo, stock, _bench = _eval_world(monkeypatch, stock_bars=20, bench_bars=40)
    repo.fail("upsert_prices", stock.id)

    first = _evaluate(repo, now=_SCALE_NOW)

    assert ("AHGAZ.IS", "fiyat_kayit") in _stages(first)
    assert (1, 20) not in repo.results

    repo.failures.clear()
    second = _evaluate(repo, now=_SCALE_NOW)

    assert _stages(second) == []
    assert repo.results[(1, 20)] == expected
    assert not any(item.label == "sonuç düzeltildi" for item in second.outgoing)


def test_benchmark_whose_prices_failed_writes_no_final_and_is_measured_next_run(monkeypatch) -> None:
    """Kıyas eski mumlarla son kapanışı yanlış verir (benchmark_return_pct ≤ çıkış günü
    son kapanış); o koşuda kıyası yazılamayan sinyal ölçülmez."""
    expected = _control_final(monkeypatch)
    repo, _stock, bench = _eval_world(monkeypatch, stock_bars=40, bench_bars=20)
    repo.fail("upsert_prices", bench.id)

    first = _evaluate(repo, now=_SCALE_NOW)

    assert ("XU100.IS", "fiyat_kayit") in _stages(first)
    assert (1, 20) not in repo.results

    repo.failures.clear()
    second = _evaluate(repo, now=_SCALE_NOW)

    assert _stages(second) == []
    assert repo.results[(1, 20)] == expected
    assert not any(item.label == "sonuç düzeltildi" for item in second.outgoing)
