"""PYTEST_CLOCK_SHIFT_DAYS ayarlıysa tüm testi o kadar gün ileri kaydırır."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest

_traveler = None


def pytest_configure(config: pytest.Config) -> None:
    raw = os.environ.get("PYTEST_CLOCK_SHIFT_DAYS", "").strip()
    if not raw:
        return
    days = int(raw)
    if days == 0:
        return
    import time_machine

    destination = datetime.now(UTC) + timedelta(days=days)
    global _traveler
    _traveler = time_machine.travel(destination, tick=True)
    _traveler.start()


def pytest_unconfigure(config: pytest.Config) -> None:
    if _traveler is not None:
        _traveler.stop()
