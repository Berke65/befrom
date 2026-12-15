"""Haftalık yedek: adres çevirme, sayım karşılaştırma, snapshot ömrü, sessiz alarm.

Adresler parçalardan kurulur; host .invalid (RFC 2606) olduğu için gerçek değildir.
"""

from __future__ import annotations

from datetime import datetime

import pytest
from src.config import TIMEZONE
from src.jobs.backup import (
    CRITICAL_TABLES,
    BackupError,
    backup_file_name,
    client_major,
    compare_counts,
    libpq_env,
    mask_lines,
    parse_target,
    snapshot_dump,
)
from src.notify import ci_alert
from src.notify.telegram import Outgoing, send_outgoing

FAKE_PASSWORD = "-".join(["fake", "pw", "0042"])
POOLER_HOST = ".".join(["ep-quiet-name-123456-pooler", "eu-central-1", "db", "invalid"])
DIRECT_HOST = ".".join(["ep-quiet-name-123456", "eu-central-1", "db", "invalid"])


def fake_url(scheme: str, host: str, query: str = "") -> str:
    tail = f"?{query}" if query else ""
    return "".join([scheme, "://", "owner", ":", FAKE_PASSWORD, "@", host, "/neondb", tail])


def test_pooler_host_becomes_the_direct_host() -> None:
    target = parse_target(fake_url("postgresql+psycopg", POOLER_HOST, "sslmode=require&channel_binding=require"))
    assert target.host == DIRECT_HOST
    assert target.pooler is True
    assert target.user == "owner"
    assert target.password == FAKE_PASSWORD
    assert target.dbname == "neondb"
    assert target.port == "5432"
    assert target.params == {"sslmode": "require", "channel_binding": "require"}


def test_direct_host_is_left_alone() -> None:
    target = parse_target(fake_url("postgresql", DIRECT_HOST))
    assert target.host == DIRECT_HOST
    assert target.pooler is False


def test_pooler_word_outside_the_first_label_is_not_touched() -> None:
    host = ".".join(["ep-x", "pooler-zone", "db", "invalid"])
    assert parse_target(fake_url("postgres", host)).host == host


def test_bad_urls_fail_without_echoing_the_address() -> None:
    with pytest.raises(BackupError) as empty:
        parse_target("  ")
    assert "DATABASE_URL yok" in str(empty.value)
    with pytest.raises(BackupError) as wrong:
        parse_target(fake_url("mysql", DIRECT_HOST))
    assert FAKE_PASSWORD not in str(wrong.value)
    assert DIRECT_HOST not in str(wrong.value)


def test_libpq_env_carries_the_parts_and_drops_database_url() -> None:
    target = parse_target(fake_url("postgresql", POOLER_HOST, "channel_binding=require"))
    env = libpq_env(target, {"PATH": "/bin", "DATABASE_URL": "x"})
    assert env["PGHOST"] == DIRECT_HOST
    assert env["PGPASSWORD"] == FAKE_PASSWORD
    assert env["PGDATABASE"] == "neondb"
    assert env["PGSSLMODE"] == "require"
    assert env["PGCHANNELBINDING"] == "require"
    assert env["PATH"] == "/bin"
    assert "DATABASE_URL" not in env


def test_masks_cover_password_and_both_hosts() -> None:
    target = parse_target(fake_url("postgresql", POOLER_HOST))
    lines = mask_lines(target, POOLER_HOST)
    assert f"::add-mask::{FAKE_PASSWORD}" in lines
    assert f"::add-mask::{DIRECT_HOST}" in lines
    assert f"::add-mask::{POOLER_HOST}" in lines
    assert all(line.startswith("::add-mask::") for line in lines)


def test_file_name_uses_the_slot_day_in_turkey() -> None:
    late = datetime(2026, 12, 21, 1, 0, tzinfo=TIMEZONE)
    assert backup_file_name("backup 2026-12-20 04:00", late) == "befrom-2026-12-20.dump.gpg"
    utc_evening = datetime.fromisoformat("2026-12-19T22:30:00+00:00")
    assert backup_file_name(None, utc_evening) == "befrom-2026-12-20.dump.gpg"


def test_client_major_reads_pg_dump_version() -> None:
    assert client_major("pg_dump (PostgreSQL) 18.1 (Ubuntu 18.1-1.pgdg24.04+2)") == 18
    with pytest.raises(BackupError):
        client_major("bilinmiyor")


def test_compare_counts_reports_every_mismatch() -> None:
    live = {table: 10 for table in CRITICAL_TABLES}
    assert compare_counts(live, dict(live)) == []
    restored = dict(live, price_history=9)
    restored.pop("paper_positions")
    problems = compare_counts(live, restored)
    assert problems == [
        "price_history: canlı 10 / geri yüklenen 9",
        "paper_positions: geri yüklenende tablo yok",
    ]


class _Row:
    def __init__(self, value: object) -> None:
        self.value = value

    def fetchone(self) -> tuple[object]:
        return (self.value,)


class FakeConnection:
    """Açık işlemi izler: BEGIN ile açılır, COMMIT/ROLLBACK ile kapanır."""

    def __init__(self) -> None:
        self.log: list[str] = []
        self.open = False

    def execute(self, query: str) -> _Row:
        self.log.append(query)
        if query.startswith("BEGIN"):
            self.open = True
        elif query in {"COMMIT", "ROLLBACK"}:
            self.open = False
        elif "pg_export_snapshot" in query:
            assert self.open
            return _Row("00000003-0000001B-1")
        elif "count(*)" in query:
            assert self.open
            return _Row(7)
        return _Row(None)


def test_snapshot_stays_open_until_pg_dump_finishes() -> None:
    conn = FakeConnection()
    seen: list[tuple[list[str], bool]] = []

    def runner(command: list[str], env: dict[str, str]) -> int:
        seen.append((command, conn.open))
        assert env["PGHOST"] == "h"
        return 0

    counts = snapshot_dump(conn, ["pg_dump", "--format=custom"], {"PGHOST": "h"}, runner)
    assert seen == [(["pg_dump", "--format=custom", "--snapshot=00000003-0000001B-1"], True)]
    assert counts == {table: 7 for table in CRITICAL_TABLES}
    assert conn.log[0] == "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY"
    assert conn.log[-1] == "COMMIT"
    assert conn.open is False


def test_failed_pg_dump_rolls_back_and_raises() -> None:
    conn = FakeConnection()
    states: list[bool] = []

    def runner(_command: list[str], _env: dict[str, str]) -> int:
        states.append(conn.open)
        return 1

    with pytest.raises(BackupError, match="çıkış kodu 1"):
        snapshot_dump(conn, ["pg_dump"], {}, runner)
    assert states == [True]
    assert conn.log[-1] == "ROLLBACK"
    assert "COMMIT" not in conn.log
    assert conn.open is False


def test_crashing_runner_also_rolls_back() -> None:
    conn = FakeConnection()

    def runner(_command: list[str], _env: dict[str, str]) -> int:
        raise OSError("pg_dump bulunamadı")

    with pytest.raises(OSError):
        snapshot_dump(conn, ["pg_dump"], {}, runner)
    assert conn.log[-1] == "ROLLBACK"
    assert conn.open is False


@pytest.mark.parametrize(
    ("mode", "silent"),
    [("backup", True), ("bist", False), ("crypto", False), ("evaluate", False), ("all", False)],
)
def test_only_the_backup_alert_is_silent(monkeypatch, mode: str, silent: bool) -> None:
    sent: list[tuple[list[str], bool]] = []
    pinged: list[str] = []
    monkeypatch.setenv("TELEGRAM_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    monkeypatch.setenv("SCAN_EVENT", "workflow_dispatch")
    monkeypatch.setenv("SCAN_SCHEDULE", "")
    monkeypatch.setenv("SCAN_SLOT", "")
    monkeypatch.setattr(
        ci_alert,
        "send_messages",
        lambda _token, _chat, texts, *, silent=False: sent.append((texts, silent)),
    )
    monkeypatch.setattr(ci_alert, "ping_mode", lambda m, event, _urls: pinged.append(f"{m} {event}"))
    assert ci_alert.main(["--mode", mode]) == 0
    assert len(sent) == 1
    assert sent[0][1] is silent
    assert f"İş: {mode}" in sent[0][0][0]
    assert pinged == [f"{mode} fail"]


def test_silent_message_sets_disable_notification(monkeypatch) -> None:
    payloads: list[dict] = []

    class Response:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"ok": True, "result": {"message_id": 5}}

    def fake_post(_url, json, timeout):
        payloads.append(json)
        return Response()

    monkeypatch.setattr("src.notify.telegram.requests.post", fake_post)
    send_outgoing("123:abc", "1", [Outgoing(text="sessiz", silent=True), Outgoing(text="sesli")])
    assert payloads[0]["disable_notification"] is True
    assert "disable_notification" not in payloads[1]
