"""Worker takviminin Python kopyası. Üçüncü parti paketi yoktur.

Son deneme saatleri worker/src/schedule.ts ile aynıdır. CI bu ikisini karşılaştırır.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

TIMEZONE = ZoneInfo("Europe/Istanbul")


@dataclass(frozen=True)
class SlotRule:
    job: str
    days: str
    time: str
    last_attempt: str
    cron: str


RULES: tuple[SlotRule, ...] = (
    SlotRule("crypto", "daily", "09:00", "10:00", "0 6 * * *"),
    SlotRule("crypto", "daily", "21:00", "22:00", "0 18 * * *"),
    SlotRule("bist", "weekdays", "18:30", "21:00", "30 15 * * 1-5"),
    SlotRule("evaluate", "daily", "19:00", "20:00", "0 16 * * *"),
    SlotRule("backup", "sunday", "04:00", "07:00", "0 1 * * 0"),
    SlotRule("report", "sunday", "20:00", "21:00", "0 17 * * 0"),
)


def rule_by_cron(expression: str) -> SlotRule:
    key = expression.strip()
    for rule in RULES:
        if rule.cron == key:
            return rule
    raise ValueError(f"Bilinmeyen cron: {expression}")


def _aware(now: datetime) -> datetime:
    if now.tzinfo is None:
        return now.replace(tzinfo=TIMEZONE)
    return now.astimezone(TIMEZONE)


def _clock(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def _matches(moment: datetime, days: str) -> bool:
    if days == "daily":
        return True
    if days == "sunday":
        return moment.weekday() == 6
    return moment.weekday() < 5


def slot_from_schedule(expression: str, now: datetime) -> str:
    rule = rule_by_cron(expression)
    local = _aware(now)
    clock = _clock(rule.time)
    candidate = local.replace(hour=clock.hour, minute=clock.minute, second=0, microsecond=0)
    if candidate > local:
        candidate -= timedelta(days=1)
    while not _matches(candidate, rule.days):
        candidate -= timedelta(days=1)
    return f"{rule.job} {candidate.strftime('%Y-%m-%d %H:%M')}"


def parse_slot(slot: str) -> tuple[str, datetime]:
    job, day, clock = slot.split()
    hour, minute = clock.split(":")
    planned = datetime.fromisoformat(f"{day}T{int(hour):02d}:{int(minute):02d}:00").replace(
        tzinfo=TIMEZONE
    )
    return job, planned


def rule_for_slot(slot: str) -> SlotRule | None:
    job, planned = parse_slot(slot)
    clock = planned.strftime("%H:%M")
    for rule in RULES:
        if rule.job == job and rule.time == clock:
            return rule
    return None


def last_attempt_at(slot: str) -> datetime:
    rule = rule_for_slot(slot)
    if rule is None:
        raise ValueError(f"Takvimde yok: {slot}")
    _, planned = parse_slot(slot)
    clock = _clock(rule.last_attempt)
    return planned.replace(hour=clock.hour, minute=clock.minute, second=0, microsecond=0)


def past_last_attempt(slot: str, now: datetime) -> bool:
    """Son deneme dakikası geçtiyse doğru. Tam o dakikada hâlâ pencerededir."""
    local = _aware(now).replace(second=0, microsecond=0)
    return local > last_attempt_at(slot)


def late_backup_line(event: str, schedule: str, slot_input: str, now: datetime) -> str | None:
    """Yedek cron'un süresi geçtiyse log satırı. Worker slotu ve elle çalışma dokunulmaz."""
    if slot_input.strip() or event != "schedule" or not schedule.strip():
        return None
    slot = slot_from_schedule(schedule, now)
    if not past_last_attempt(slot, now):
        return None
    local = _aware(now)
    deadline = last_attempt_at(slot)
    return (
        f"slot={slot} son deneme={deadline.strftime('%Y-%m-%d %H:%M')} "
        f"şimdi={local.strftime('%Y-%m-%d %H:%M')}"
    )


def write_skip_output(skip: bool) -> None:
    path = os.environ.get("GITHUB_OUTPUT", "").strip()
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"skip={'true' if skip else 'false'}\n")
