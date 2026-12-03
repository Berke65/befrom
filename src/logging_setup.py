"""İstanbul saat diliminde günlük kaydı."""

from __future__ import annotations

import logging
from datetime import datetime

from src.config import TIMEZONE


class _IstanbulFormatter(logging.Formatter):
    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        moment = datetime.fromtimestamp(record.created, tz=TIMEZONE)
        return moment.strftime(datefmt or "%Y-%m-%d %H:%M:%S")


def setup_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(
        _IstanbulFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    logging.getLogger("yfinance").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("ccxt").setLevel(logging.WARNING)
