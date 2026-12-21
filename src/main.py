"""Komut satırı girişi: python -m src.main --mode [bist|crypto|evaluate|all|report]"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime

from src.config import TIMEZONE
from src.jobs.calendar import late_backup_line
from src.jobs.runner import run
from src.jobs.slots import resolve_invocation

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Orta vadeli yatırım fırsatı tarayıcısı")
    parser.add_argument(
        "--mode",
        required=True,
        choices=["bist", "crypto", "evaluate", "all", "report"],
        help=(
            "bist: hisse ve gümüş, crypto: kripto, evaluate: sonuç ölçümü, all: üçü, "
            "report: haftalık karne (all'a dahil değil)"
        ),
    )
    args = parser.parse_args(argv)
    late = late_backup_line(
        os.getenv("SCAN_EVENT", ""),
        os.getenv("SCAN_SCHEDULE", ""),
        os.getenv("SCAN_SLOT", ""),
        datetime.now(TIMEZONE),
    )
    if late:
        print(late, flush=True)
        return 0
    slot, manual = resolve_invocation(
        os.getenv("SCAN_EVENT", ""),
        os.getenv("SCAN_SCHEDULE", ""),
        os.getenv("SCAN_SLOT", ""),
        datetime.now(TIMEZONE),
    )
    try:
        status = run(args.mode, slot=slot, manual=manual)
    except Exception:
        logger.exception("Çalışma durdu")
        return 1
    return 0 if status == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
