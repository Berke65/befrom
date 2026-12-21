"""Worker'daki tatil listesi Python'un seans takvimiyle aynı olmalı.

Portföyüm'deki "son kapanış N işlem günü eski" hesabı worker/src/calendar.ts'te,
tarama tarafı src/validation/calendar.py'de (holidays kütüphanesi). Liste
ayrışırsa bayatlık yanlış sayılır; bu test kopyayı kapsadığı yıllar için
kütüphaneyle karşılaştırır. Gerçek saate bakmaz.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import holidays

CALENDAR_TS = Path(__file__).resolve().parents[1] / "worker" / "src" / "calendar.ts"


def _source() -> str:
    return CALENDAR_TS.read_text(encoding="utf-8")


def _constant(name: str) -> date:
    match = re.search(rf'export const {name} = "(\d{{4}}-\d{{2}}-\d{{2}})"', _source())
    assert match, name
    return date.fromisoformat(match.group(1))


def _worker_holidays() -> set[date]:
    block = re.search(r"TR_HOLIDAYS: readonly string\[\] = \[(.*?)\];", _source(), re.S)
    assert block
    return {date.fromisoformat(day) for day in re.findall(r'"(\d{4}-\d{2}-\d{2})"', block.group(1))}


def test_worker_holidays_match_python_calendar() -> None:
    start = _constant("HOLIDAYS_COVER_FROM")
    end = _constant("HOLIDAYS_COVER_UNTIL")
    years = range(start.year, end.year + 1)
    expected = {day for day in holidays.country_holidays("TR", years=years) if start <= day <= end}
    assert _worker_holidays() == expected


def test_worker_session_close_matches_python() -> None:
    from src.config import SESSION_CLOSE

    match = re.search(r"SESSION_CLOSE_MINUTES = (\d+) \* 60 \+ (\d+);", _source())
    assert match
    assert (int(match.group(1)), int(match.group(2))) == (SESSION_CLOSE.hour, SESSION_CLOSE.minute)
