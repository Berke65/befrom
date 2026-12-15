"""Yedek cron, son deneme saati geçtiyse taramadan çıkar."""

import re
from datetime import datetime
from pathlib import Path

from src.config import TIMEZONE
from src.jobs.calendar import RULES, late_backup_line
from src.main import main


def test_python_calendar_matches_the_worker_schedule() -> None:
    text = Path("worker/src/schedule.ts").read_text(encoding="utf-8")
    found = re.findall(
        r'\{\s*job:\s*"(\w+)",\s*days:\s*"(\w+)",\s*time:\s*"([0-9]{2}:[0-9]{2})",\s*'
        r'lastAttempt:\s*"([0-9]{2}:[0-9]{2})"\s*\}',
        text,
    )
    expected = [(rule.job, rule.days, rule.time, rule.last_attempt) for rule in RULES]
    assert found == expected


def test_a_slot_still_inside_its_window_is_not_skipped() -> None:
    now = datetime(2026, 12, 7, 9, 30, tzinfo=TIMEZONE)
    assert late_backup_line("schedule", "0 6 * * *", "", now) is None


def test_a_slot_past_its_last_attempt_is_skipped() -> None:
    now = datetime(2026, 12, 7, 10, 1, tzinfo=TIMEZONE)
    line = late_backup_line("schedule", "0 6 * * *", "", now)
    assert line is not None
    assert "slot=crypto 2026-12-07 09:00" in line
    assert "son deneme=2026-12-07 10:00" in line
    assert "şimdi=2026-12-07 10:01" in line


def test_december_7_morning_cron_arriving_at_2156_is_skipped() -> None:
    now = datetime(2026, 12, 7, 21, 56, tzinfo=TIMEZONE)
    line = late_backup_line("schedule", "0 6 * * *", "", now)
    assert line is not None
    assert "slot=crypto 2026-12-07 09:00" in line
    assert "son deneme=2026-12-07 10:00" in line


def test_december_11_morning_bist_backup_is_skipped() -> None:
    now = datetime(2026, 12, 11, 10, 44, tzinfo=TIMEZONE)
    line = late_backup_line("schedule", "30 15 * * 1-5", "", now)
    assert line is not None
    assert "slot=bist 2026-12-10 18:30" in line
    assert "son deneme=2026-12-10 21:00" in line


class _Clock(datetime):
    fixed = datetime(2026, 12, 7, 21, 56, tzinfo=TIMEZONE)

    @classmethod
    def now(cls, tz=None):
        if tz is None:
            return cls.fixed.replace(tzinfo=None)
        return cls.fixed.astimezone(tz)


def test_a_worker_dispatch_with_a_slot_is_not_skipped(monkeypatch) -> None:
    now = datetime(2026, 12, 7, 21, 56, tzinfo=TIMEZONE)
    assert late_backup_line("workflow_dispatch", "", "crypto 2026-12-07 21:00", now) is None
    monkeypatch.setenv("SCAN_EVENT", "workflow_dispatch")
    monkeypatch.setenv("SCAN_SCHEDULE", "")
    monkeypatch.setenv("SCAN_SLOT", "crypto 2026-12-07 21:00")
    started: list[str] = []
    monkeypatch.setattr("src.main.run", lambda *_args, **_kwargs: started.append("run") or "success")
    monkeypatch.setattr("src.main.datetime", _Clock)
    assert main(["--mode", "crypto"]) == 0
    assert started == ["run"]


def test_a_late_backup_returns_before_the_scan(monkeypatch, capsys) -> None:
    monkeypatch.setenv("SCAN_EVENT", "schedule")
    monkeypatch.setenv("SCAN_SCHEDULE", "0 6 * * *")
    monkeypatch.setenv("SCAN_SLOT", "")
    monkeypatch.setattr(
        "src.main.run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("tarama başlamamalı")),
    )
    monkeypatch.setattr("src.main.datetime", _Clock)
    assert main(["--mode", "crypto"]) == 0
    assert "slot=crypto 2026-12-07 09:00" in capsys.readouterr().out


def test_backup_slot_window_closes_at_07_00_on_sunday() -> None:
    inside = datetime(2026, 12, 20, 6, 59, tzinfo=TIMEZONE)
    assert late_backup_line("schedule", "0 1 * * 0", "", inside) is None
    late = datetime(2026, 12, 20, 7, 1, tzinfo=TIMEZONE)
    line = late_backup_line("schedule", "0 1 * * 0", "", late)
    assert line is not None
    assert "slot=backup 2026-12-20 04:00" in line
    assert "son deneme=2026-12-20 07:00" in line
