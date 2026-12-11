"""Slot kimliği planlanan andan gelir.

Worker tetiklemesinde kimlik hazır gelir. GitHub yedek cron'unda kimlik,
cron ifadesinin şu andan önceki son tekrarının TR saatidir.
"""

from __future__ import annotations

from datetime import datetime

from src.jobs.calendar import RULES, TIMEZONE, parse_slot, slot_from_schedule

__all__ = ["slot_from_schedule"]


def _bist_last_attempt() -> tuple[int, int]:
    for rule in RULES:
        if rule.job == "bist":
            hour, minute = rule.last_attempt.split(":")
            return int(hour), int(minute)
    raise RuntimeError("bist kuralı yok")


def resolve_invocation(
    event: str,
    schedule: str,
    slot_input: str,
    now: datetime,
) -> tuple[str | None, bool]:
    """Döner: (slot, elle çalıştırma).

    Elle tetiklemede slot input'u yoksa slot sistemi uygulanmaz.
    """
    if event == "workflow_dispatch":
        chosen = slot_input.strip()
        if chosen:
            return chosen, False
        return None, True
    if event == "schedule" and schedule.strip():
        return slot_from_schedule(schedule, now), False
    return None, True


def is_final_attempt(slot: str, now: datetime) -> bool:
    job, planned = parse_slot(slot)
    if job != "bist":
        return True
    hour, minute = _bist_last_attempt()
    deadline = planned.replace(hour=hour, minute=minute, second=0, microsecond=0)
    local = now.astimezone(TIMEZONE) if now.tzinfo else now.replace(tzinfo=TIMEZONE)
    return local >= deadline
