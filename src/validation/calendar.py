"""BIST seans günü. Hafta sonu ve Türkiye resmi tatilleri kapalıdır."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import cache

import holidays

from src.config import SESSION_CLOSE, TIMEZONE


@cache
def _turkey_holidays() -> holidays.HolidayBase:
    return holidays.country_holidays("TR")


def is_session_day(day: date) -> bool:
    return day.weekday() < 5 and day not in _turkey_holidays()


def _local(now: datetime) -> datetime:
    if now.tzinfo is None:
        return now.replace(tzinfo=TIMEZONE)
    return now.astimezone(TIMEZONE)


def session_date(now: datetime) -> date:
    """Puanlamada beklenen son hisse/gümüş mumu.

    Seans gününde saat 18:10'dan önce bir önceki seans geçerlidir.
    """
    local = _local(now)
    day = local.date()
    if local.timetz().replace(tzinfo=None) < SESSION_CLOSE or not is_session_day(day):
        day -= timedelta(days=1)
    while not is_session_day(day):
        day -= timedelta(days=1)
    return day


def add_sessions(start: date, count: int) -> date:
    """start gününden sonraki count'uncu seans günü."""
    day = start
    left = count
    while left > 0:
        day += timedelta(days=1)
        if is_session_day(day):
            left -= 1
    return day
