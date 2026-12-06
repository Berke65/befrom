"""Slot kimliği planlanan saatten gelir."""

from datetime import datetime

from src.jobs.slots import is_final_attempt, resolve_invocation, slot_from_schedule


def test_late_crypto_run_keeps_the_previous_evening_slot() -> None:
    now = datetime.fromisoformat("2026-12-06T02:44:00+03:00")
    assert slot_from_schedule("0 18 * * *", now) == "crypto 2026-12-05 21:00"


def test_saturday_morning_bist_cron_belongs_to_friday() -> None:
    now = datetime.fromisoformat("2026-12-05T01:42:00+03:00")
    assert slot_from_schedule("30 15 * * 1-5", now) == "bist 2026-12-04 18:30"


def test_manual_dispatch_without_a_slot_bypasses_the_lock() -> None:
    now = datetime.fromisoformat("2026-12-06T12:00:00+03:00")
    assert resolve_invocation("workflow_dispatch", "", "", now) == (None, True)
    assert resolve_invocation("workflow_dispatch", "", "crypto 2026-12-06 09:00", now) == (
        "crypto 2026-12-06 09:00",
        False,
    )


def test_bist_last_attempt_is_21_00_on_the_slot_day() -> None:
    slot = "bist 2026-12-04 18:30"
    before = datetime.fromisoformat("2026-12-04T20:59:00+03:00")
    at_deadline = datetime.fromisoformat("2026-12-04T21:00:00+03:00")
    next_morning = datetime.fromisoformat("2026-12-05T01:42:00+03:00")
    assert is_final_attempt(slot, before) is False
    assert is_final_attempt(slot, at_deadline) is True
    assert is_final_attempt(slot, next_morning) is True
