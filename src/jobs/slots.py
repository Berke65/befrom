"""Slot kimliği planlanan andan gelir.

Worker tetiklemesinde kimlik hazır gelir. GitHub yedek cron'unda kimlik,
cron ifadesinin şu andan önceki son tekrarının TR saatidir.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

from src.config import TIMEZONE

# GitHub cron'u UTC'dir. Karşılıkları yıl boyu UTC+3.
_CRONS: dict[str, tuple[str, time, str]] = {
    "30 15 * * 1-5": ("bist", time(18, 30), "weekdays"),
    "0 6 * * *": ("crypto", time(9, 0), "daily"),
    "0 18 * * *": ("crypto", time(21, 0), "daily"),
    "0 16 * * *": ("evaluate", time(19, 0), "daily"),
}

BIST_LAST_ATTEMPT = time(21, 0)


def slot_from_schedule(expression: str, now: datetime) -> str:
    try:
        job, clock, days = _CRONS[expression.strip()]
    except KeyError as exc:
        raise ValueError(f"Bilinmeyen cron: {expression}") from exc
    local = now.astimezone(TIMEZONE) if now.tzinfo else now.replace(tzinfo=TIMEZONE)
    candidate = local.replace(hour=clock.hour, minute=clock.minute, second=0, microsecond=0)
    if candidate > local:
        candidate -= timedelta(days=1)
    while not _matches(candidate, days):
        candidate -= timedelta(days=1)
    return f"{job} {candidate.strftime('%Y-%m-%d %H:%M')}"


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
    job, planned = _parse_slot(slot)
    if job != "bist":
        return True
    deadline = planned.replace(
        hour=BIST_LAST_ATTEMPT.hour,
        minute=BIST_LAST_ATTEMPT.minute,
        second=0,
        microsecond=0,
    )
    local = now.astimezone(TIMEZONE) if now.tzinfo else now.replace(tzinfo=TIMEZONE)
    return local >= deadline


def _parse_slot(slot: str) -> tuple[str, datetime]:
    job, day, clock = slot.split()
    hour, minute = clock.split(":")
    planned = datetime.fromisoformat(f"{day}T{int(hour):02d}:{int(minute):02d}:00").replace(
        tzinfo=TIMEZONE
    )
    return job, planned


def _matches(moment: datetime, days: str) -> bool:
    if days == "daily":
        return True
    return moment.weekday() < 5
