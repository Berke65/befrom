"""Tek veritabanı hatası taramayı düşürmesin: gerçek Postgres (yalnız CI, TEST_DATABASE_URL).

Hatalar gerçek Postgres hatasıdır ve transaction'ı gerçekten bozar:
  - kalite kaydı: testte kurulan BEFORE INSERT tetikleyicisi (RAISE EXCEPTION);
  - fiyat okuması: get_prices'tan önce aynı oturumda "SELECT 1/0";
  - bağlantı: pg_terminate_backend ile oturumun kendi bağlantısı kesilir.
Bellek karşılıkları tests/test_scan_isolation.py'de.

İz bırakmaz: alembic upgrade'in fileConfig'i src logger'larını kapatır (sonraki dosyaların
caplog testleri boş log görür); logger durumu upgrade'den önce saklanıp geri yüklenir.
Tetikleyici, oturumlar, havuzdaki (kesilmiş) bağlantılar ve tablolar test düşse de
temizlenir; temizlikten sonra tetikleyici ya da açık transaction kalmadığı doğrulanır.
"""

from __future__ import annotations

import logging
import os
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import PendingRollbackError
from sqlalchemy.orm import Session
from src.db.models import AssetType
from src.db.repository import Repository
from src.jobs.runner import _scan
from tests.test_scan_freeze import BIST_AT, BIST_DAY, WEIGHTS, _feed, _freeze, _series, _settings

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="TEST_DATABASE_URL yok",
)

TABLES = """
    stop_alerts, signal_results, benchmark_rates, settings, paper_snapshots, paper_positions,
    signal_decisions, transactions, chat_state, processed_updates, signal_outcomes, signals,
    price_history, data_quality_issues, rule_weights, run_logs, run_slots, assets
"""
TRIGGER = "test_reject_quality"


def _url() -> str:
    return os.environ["TEST_DATABASE_URL"]


def _logging_state() -> tuple:
    loggers = {
        name: (item.disabled, item.level, list(item.handlers), item.propagate)
        for name, item in logging.Logger.manager.loggerDict.items()
        if isinstance(item, logging.Logger)
    }
    root = logging.getLogger()
    return loggers, root.level, list(root.handlers)


def _restore_logging(state: tuple) -> None:
    loggers, root_level, root_handlers = state
    for name, item in logging.Logger.manager.loggerDict.items():
        if not isinstance(item, logging.Logger):
            continue
        disabled, level, handlers, propagate = loggers.get(name, (False, logging.NOTSET, [], True))
        item.disabled = disabled
        item.setLevel(level)
        item.handlers[:] = handlers
        item.propagate = propagate
    root = logging.getLogger()
    root.setLevel(root_level)
    root.handlers[:] = root_handlers


@pytest.fixture(scope="module")
def engine():
    os.environ["DATABASE_URL"] = _url()
    from alembic import command
    from alembic.config import Config

    target = create_engine(_url())
    state = _logging_state()
    try:
        command.upgrade(Config("alembic.ini"), "head")
    finally:
        _restore_logging(state)
    yield target
    target.dispose()


@pytest.fixture
def db(engine):
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE TABLE {TABLES} RESTART IDENTITY CASCADE"))
    return engine


def _cleanup(engine, sessions: list[Session]) -> None:
    for session in sessions:
        for step in (session.rollback, session.close):
            try:
                step()
            except Exception:  # noqa: BLE001 - kesilmiş bağlantı kapanırken hata verebilir
                pass
    engine.dispose()  # havuzda kesilmiş bağlantı kalmasın
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))  # kilit kalırsa asılmaz, düşer
        conn.execute(text(f"DROP TRIGGER IF EXISTS {TRIGGER} ON data_quality_issues"))
        conn.execute(text(f"DROP FUNCTION IF EXISTS {TRIGGER}()"))
        conn.execute(text(f"TRUNCATE TABLE {TABLES} RESTART IDENTITY CASCADE"))
    with engine.connect() as conn:
        triggers = conn.execute(
            text("SELECT count(*) FROM pg_trigger WHERE tgname = :name"), {"name": TRIGGER}
        ).scalar_one()
        open_transactions = conn.execute(
            text(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                "AND pid <> pg_backend_pid() AND state LIKE 'idle in transaction%'"
            )
        ).scalar_one()
    assert (triggers, open_transactions) == (0, 0), (
        f"test iz bıraktı: tetikleyici {triggers}, açık transaction {open_transactions}"
    )


@pytest.fixture
def world(db, monkeypatch):
    sessions: list[Session] = []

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
        sessions.append(session)
        repo = Repository(session)
        for rule, weight in WEIGHTS.items():
            repo.ensure_rule_weight(rule, AssetType.stock, weight)
        repo.ensure_setting("random_seed", "dondurma-tohumu")
        session.commit()
        _feed(monkeypatch, plan)
        _freeze(monkeypatch, BIST_AT)
        return session, repo, ids

    def reject_quality(asset_id: int) -> None:
        """data_quality_issues'a bu varlık için INSERT gerçek Postgres hatası verir."""
        with db.begin() as conn:
            conn.execute(
                text(
                    f"""
                    CREATE OR REPLACE FUNCTION {TRIGGER}() RETURNS trigger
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
                    f"CREATE TRIGGER {TRIGGER} BEFORE INSERT ON data_quality_issues "
                    f"FOR EACH ROW EXECUTE FUNCTION {TRIGGER}()"
                )
            )

    try:
        yield SimpleNamespace(build=build, reject_quality=reject_quality)
    finally:
        _cleanup(db, sessions)


def _signal() -> list:
    return _series(BIST_DAY, "100", "1.001", spike=True)


def _jump() -> list:
    return _series(BIST_DAY, "100", "1.001", jump="1.12")


def _first_line(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}"


def _scan_isolated(repo: Repository, **kwargs):
    """Yalıtım yoksa tarama tek hatayla düşer; neden test çıktısında açıkça görünsün."""
    try:
        return _scan(repo, _settings(), "BIST", ["stock"], **kwargs)
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"tarama tek veritabanı hatasıyla düştü (yalıtım yok): {_first_line(exc)}")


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


def _stopped_for_the_database(exc: BaseException | None) -> bool:
    """Bağlantı koptu (connection_invalidated) ya da oturum kullanılamaz (PendingRollbackError)."""
    while exc is not None:
        if getattr(exc, "connection_invalidated", False) or isinstance(exc, PendingRollbackError):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def test_migration_leaves_the_src_loggers_enabled(engine) -> None:
    for name in ("src.jobs.runner", "src.analysis.scoring", "src.notify.redact"):
        assert logging.getLogger(name).disabled is False, f"{name} logger'ı kapalı kaldı"


def test_quality_write_error_on_postgres_keeps_the_scan(world) -> None:
    session, repo, ids = world.build({"JJJ.IS": _jump(), "AAA.IS": _signal()})
    world.reject_quality(ids["JJJ.IS"])

    stats = _scan_isolated(repo)
    session.commit()

    assert _stages(stats) == [("JJJ.IS", "kalite_kayit")]
    assert "reddedildi" in stats.errors[0]["message"]
    assert [item["symbol"] for item in stats.warnings] == ["JJJ"]
    assert _signals(session) == ["AAA.IS"]
    assert session.execute(text("SELECT count(*) FROM data_quality_issues")).scalar_one() == 0


def test_scale_check_read_error_on_postgres_keeps_the_scan(world, monkeypatch) -> None:
    session, repo, ids = world.build({"CCC.IS": _signal(), "AAA.IS": _signal()})
    _break_reads(monkeypatch, session, repo, ids["CCC.IS"], nth=1)

    stats = _scan_isolated(repo)
    session.commit()

    assert _stages(stats) == [("CCC.IS", "fiyat_kayit")]
    assert _signals(session) == ["AAA.IS"]
    stored = session.execute(
        text("SELECT count(*) FROM price_history WHERE asset_id = :id"), {"id": ids["CCC.IS"]}
    ).scalar_one()
    assert stored == 0


def test_delay_check_read_error_on_postgres_keeps_the_scan(world, monkeypatch) -> None:
    session, repo, ids = world.build({"CCC.IS": _signal(), "AAA.IS": _signal()})
    _break_reads(monkeypatch, session, repo, ids["CCC.IS"], nth=2)  # 1: ölçek, 2: gecikme

    stats = _scan_isolated(repo, defer_bist=True)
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
    # AAJ.IS sembol sırasında önce gelir: kesintiden sonra BBB.IS'in okunup okunmadığı görülür.
    session, repo, ids = world.build({"AAJ.IS": _jump(), "BBB.IS": _signal()})
    cut = {"done": False}
    after: list[str] = []
    original_quality = repo.add_quality_issue
    original_prices = repo.get_prices
    original_holdings = repo.position_values

    def cut_then_write(**kwargs):
        if kwargs["asset_id"] == ids["AAJ.IS"]:
            pid = session.execute(text("SELECT pg_backend_pid()")).scalar_one()
            with db.connect() as other:
                other.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": pid})
            cut["done"] = True
        return original_quality(**kwargs)

    def prices(asset_id: int):
        if cut["done"]:
            after.append(f"get_prices({asset_id})")
        return original_prices(asset_id)

    def holdings():
        if cut["done"]:
            after.append("position_values()")
        return original_holdings()

    monkeypatch.setattr(repo, "add_quality_issue", cut_then_write)
    monkeypatch.setattr(repo, "get_prices", prices)
    monkeypatch.setattr(repo, "position_values", holdings)

    with caplog.at_level(logging.INFO), pytest.raises(Exception) as caught:
        _scan(repo, _settings(), "BIST", ["stock"])

    assert cut["done"], "kesinti yapılamadı"
    assert _stopped_for_the_database(caught.value), (
        f"bağlantı kopması yerine başka hata: {_first_line(caught.value)}"
    )
    assert after == [], f"kesintiden sonra tarama sürdü: {after}"
    scored = [r.getMessage() for r in caplog.records if "puanlanamadı" in r.getMessage()]
    assert scored == [], f"kesinti varlık hatası diye yutuldu: {scored}"


# --- Bölünme dilimi: kırılma kaydı birikmez (gerçek Postgres) ----------------------------


def test_repeated_scans_keep_one_price_break_row_in_postgres(world, db) -> None:
    """Aynı kırılmayla 3 ardışık tarama (her biri commit): o varlık için tek price_break
    satırı, excluded_until NULL. Tekillik migration 0002'deki uq_quality_asset_date_type
    kısıtından ve on_conflict_do_nothing'den gelir; şema alembic head ile kurulur."""
    from datetime import timedelta

    from tests.test_price_break import CVKMD, _bars

    series = _bars(400, {100: CVKMD}, end=BIST_DAY)
    session, repo, ids = world.build({"CVKMD.IS": series, "AAA.IS": _signal()})
    for _ in range(3):
        stats = _scan_isolated(repo)
        session.commit()
        assert stats.errors == []
    with db.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT asset_id, issue_date, excluded_until, details->>'kalan_mum' "
                "FROM data_quality_issues WHERE issue_type = 'price_break'"
            )
        ).all()
        constraints = conn.execute(
            text(
                "SELECT contype, pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid = 'data_quality_issues'::regclass ORDER BY contype, conname"
            )
        ).all()
    assert [(r[0], r[1], r[2]) for r in rows] == [(ids["CVKMD.IS"], BIST_DAY - timedelta(days=99), None)]
    assert rows[0][3] == "152"
    # Postgres sürümünden bağımsız: yeni sürümler NOT NULL'ı da 'n' olarak listeler, yok sayılır.
    kinds = {kind for kind, _definition in constraints if kind != "n"}
    assert "c" not in kinds  # CHECK yok
    assert {"f", "p", "u"} <= kinds
    assert any(
        kind == "u" and definition == "UNIQUE (asset_id, issue_date, issue_type)"
        for kind, definition in constraints
    )
