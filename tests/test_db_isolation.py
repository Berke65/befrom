"""Tek veritabanı hatası taramayı düşürmesin: gerçek Postgres (yalnız CI, TEST_DATABASE_URL).

Hatalar gerçek Postgres hatasıdır ve transaction'ı gerçekten bozar:
  - kalite kaydı: testte kurulan BEFORE INSERT tetikleyicisi (RAISE EXCEPTION);
  - fiyat okuması: get_prices'tan önce aynı oturumda "SELECT 1/0";
  - bağlantı: pg_terminate_backend ile oturumun kendi bağlantısı kesilir.
Bellek karşılıkları tests/test_scan_isolation.py'de.
"""

from __future__ import annotations

import logging
import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from src.db.models import AssetType
from src.db.repository import Repository
from src.jobs.runner import _scan
from tests.test_scan_freeze import BIST_AT, BIST_DAY, WEIGHTS, _feed, _freeze, _series, _settings

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="TEST_DATABASE_URL yok",
)


def _url() -> str:
    return os.environ["TEST_DATABASE_URL"]


@pytest.fixture(scope="module")
def engine():
    os.environ["DATABASE_URL"] = _url()
    from alembic import command
    from alembic.config import Config

    target = create_engine(_url())
    command.upgrade(Config("alembic.ini"), "head")
    return target


@pytest.fixture
def db(engine):
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                TRUNCATE TABLE
                    stop_alerts,
                    signal_results,
                    benchmark_rates,
                    settings,
                    paper_snapshots,
                    paper_positions,
                    signal_decisions,
                    transactions,
                    chat_state,
                    processed_updates,
                    signal_outcomes,
                    signals,
                    price_history,
                    data_quality_issues,
                    rule_weights,
                    run_logs,
                    run_slots,
                    assets
                RESTART IDENTITY CASCADE
                """
            )
        )
    return engine


@pytest.fixture
def world(db, monkeypatch):
    opened: list[Session] = []

    def build(plan: dict) -> tuple[Session, Repository, dict[str, int]]:
        with db.begin() as conn:
            ids = {
                symbol: conn.execute(
                    text(
                        "INSERT INTO assets (symbol, name, asset_type, created_at) "
                        "VALUES (:symbol, :symbol, 'stock', now()) RETURNING id"
                    ),
                    {"symbol": symbol},
                ).scalar_one()
                for symbol in plan
            }
        session = Session(db)
        opened.append(session)
        repo = Repository(session)
        for rule, weight in WEIGHTS.items():
            repo.ensure_rule_weight(rule, AssetType.stock, weight)
        repo.ensure_setting("random_seed", "dondurma-tohumu")
        session.commit()
        _feed(monkeypatch, plan)
        _freeze(monkeypatch, BIST_AT)
        return session, repo, ids

    yield build
    for session in opened:
        try:
            session.close()
        except Exception:  # noqa: BLE001 - kesilmiş bağlantı kapanırken hata verebilir
            pass


@pytest.fixture
def reject_quality(db):
    """data_quality_issues'a verilen varlık için INSERT gerçek Postgres hatası verir."""

    def install(asset_id: int) -> None:
        with db.begin() as conn:
            conn.execute(
                text(
                    f"""
                    CREATE OR REPLACE FUNCTION test_reject_quality() RETURNS trigger
                    LANGUAGE plpgsql AS $$
                    BEGIN
                        IF NEW.asset_id = {int(asset_id)} THEN
                            RAISE EXCEPTION 'test: kalite kaydı reddedildi';
                        END IF;
                        RETURN NEW;
                    END $$
                    """
                )
            )
            conn.execute(
                text(
                    "CREATE TRIGGER test_reject_quality BEFORE INSERT ON data_quality_issues "
                    "FOR EACH ROW EXECUTE FUNCTION test_reject_quality()"
                )
            )

    yield install
    with db.begin() as conn:
        conn.execute(text("DROP TRIGGER IF EXISTS test_reject_quality ON data_quality_issues"))
        conn.execute(text("DROP FUNCTION IF EXISTS test_reject_quality()"))


def _signal() -> list:
    return _series(BIST_DAY, "100", "1.001", spike=True)


def _jump() -> list:
    return _series(BIST_DAY, "100", "1.001", jump="1.12")


def _signals(session: Session) -> list[str]:
    return session.execute(
        text("SELECT a.symbol FROM signals s JOIN assets a ON a.id = s.asset_id ORDER BY s.id")
    ).scalars().all()


def _stages(stats) -> list[tuple[str, str]]:
    return [(item["symbol"], item["stage"]) for item in stats.errors]


def _break_reads(monkeypatch, session: Session, repo: Repository, asset_id: int, nth: int) -> None:
    original = repo.get_prices
    calls = {"count": 0}

    def broken(target: int):
        if target == asset_id:
            calls["count"] += 1
            if calls["count"] == nth:
                session.execute(text("SELECT 1/0"))
        return original(target)

    monkeypatch.setattr(repo, "get_prices", broken)


def _lost_in_chain(exc: BaseException | None) -> bool:
    while exc is not None:
        if getattr(exc, "connection_invalidated", False):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def test_quality_write_error_on_postgres_keeps_the_scan(world, reject_quality) -> None:
    session, repo, ids = world({"JJJ.IS": _jump(), "AAA.IS": _signal()})
    reject_quality(ids["JJJ.IS"])

    stats = _scan(repo, _settings(), "BIST", ["stock"])
    session.commit()

    assert _stages(stats) == [("JJJ.IS", "kalite_kayit")]
    assert "reddedildi" in stats.errors[0]["message"]
    assert [item["symbol"] for item in stats.warnings] == ["JJJ"]
    assert _signals(session) == ["AAA.IS"]
    assert session.execute(text("SELECT count(*) FROM data_quality_issues")).scalar_one() == 0


def test_scale_check_read_error_on_postgres_keeps_the_scan(world, monkeypatch) -> None:
    session, repo, ids = world({"CCC.IS": _signal(), "AAA.IS": _signal()})
    _break_reads(monkeypatch, session, repo, ids["CCC.IS"], nth=1)

    stats = _scan(repo, _settings(), "BIST", ["stock"])
    session.commit()

    assert _stages(stats) == [("CCC.IS", "fiyat_kayit")]
    assert _signals(session) == ["AAA.IS"]
    stored = session.execute(
        text("SELECT count(*) FROM price_history WHERE asset_id = :id"), {"id": ids["CCC.IS"]}
    ).scalar_one()
    assert stored == 0


def test_delay_check_read_error_on_postgres_keeps_the_scan(world, monkeypatch) -> None:
    session, repo, ids = world({"CCC.IS": _signal(), "AAA.IS": _signal()})
    _break_reads(monkeypatch, session, repo, ids["CCC.IS"], nth=2)  # 1: ölçek, 2: gecikme

    stats = _scan(repo, _settings(), "BIST", ["stock"], defer_bist=True)
    session.commit()

    assert stats.deferred is False
    assert _stages(stats) == [("CCC.IS", "gecikme")]
    assert _signals(session) == ["AAA.IS"]
    random_rows = session.execute(
        text("SELECT count(*) FROM paper_positions WHERE book = 'random' AND asset_id = :id"),
        {"id": ids["CCC.IS"]},
    ).scalar_one()
    assert random_rows == 0


def test_lost_connection_on_postgres_stops_the_scan_at_once(world, db, monkeypatch, caplog) -> None:
    session, repo, ids = world({"JJJ.IS": _jump(), "AAA.IS": _signal()})
    original = repo.add_quality_issue

    def cut(**kwargs):
        if kwargs["asset_id"] == ids["JJJ.IS"]:
            pid = session.execute(text("SELECT pg_backend_pid()")).scalar_one()
            with db.connect() as other:
                other.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": pid})
        return original(**kwargs)

    monkeypatch.setattr(repo, "add_quality_issue", cut)

    with caplog.at_level(logging.INFO), pytest.raises(Exception) as caught:
        _scan(repo, _settings(), "BIST", ["stock"])

    assert _lost_in_chain(caught.value)
    assert [r.getMessage() for r in caplog.records if "puanlanamadı" in r.getMessage()] == []
