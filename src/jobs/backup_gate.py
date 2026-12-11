"""Yedek cron'un son deneme saati geçtiyse, paket kurmadan çıkar.

Tarama, Telegram ve healthchecks bu süreçte başlamaz.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime

from src.jobs.calendar import TIMEZONE, late_backup_line, write_skip_output


def main() -> int:
    line = late_backup_line(
        os.getenv("SCAN_EVENT", ""),
        os.getenv("SCAN_SCHEDULE", ""),
        os.getenv("SCAN_SLOT", ""),
        datetime.now(TIMEZONE),
    )
    write_skip_output(line is not None)
    if line:
        print(line, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
