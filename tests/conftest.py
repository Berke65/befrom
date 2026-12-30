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


@pytest.fixture(autouse=True, scope="session")
def _v2_installed_versions_are_the_pinned_ones():
    """v2 komutları hesaptan önce kurulu paket sürümlerini requirements-backtest-v2.txt ile
    karşılaştırır (src/backtest/v2/versions.py). CI'daki Test işi bu kısıtla kurmaz (ci.yml
    değişmez), sürümler farklı olabilir: testlerde kurulu sürüm okuyucusu sabitlenen sürümleri
    döndürür. Yalnız testte; üretimde atlatma yolu yok. Kontrolün kendisi
    tests/test_v2_versions.py'de, okuyucu açıkça değiştirilerek sınanır. Oturum kapsamı: modül
    kapsamlı fikstürler (ör. test_v2_run.two_runs) da bundan sonra kurulur."""
    from src.backtest.v2 import versions

    pins = versions.pinned()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(versions, "installed", lambda name: pins.get(versions.normalized(name)))
        yield
