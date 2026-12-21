"""Bir iş düşerse kısa uyarı gönderir."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime

from dotenv import load_dotenv

from src.config import TIMEZONE
from src.jobs.slots import resolve_invocation
from src.logging_setup import setup_logging
from src.notify.healthchecks import ping_mode
from src.notify.telegram import send_messages

logger = logging.getLogger(__name__)

# Yedek alarmı sessiz gelir (gece/pazar). Tarama alarmları sesli kalır.
SILENT_MODES = frozenset({"backup"})


def alert_text(*, job: str, mode: str, slot: str, run_url: str) -> str:
    return f"⛔ {job} düştü\nİş: {mode}\nSlot: {slot}\n{run_url}"


def _urls() -> dict[str, str | None]:
    load_dotenv()

    def optional(name: str) -> str | None:
        value = os.getenv(name, "").strip()
        return value or None

    return {
        "bist": optional("HC_PING_BIST"),
        "crypto": optional("HC_PING_CRYPTO"),
        "evaluate": optional("HC_PING_EVALUATE"),
        "backup": optional("HC_PING_BACKUP"),
        "report": optional("HC_PING_REPORT"),
    }


def notify_test_failure(mode: str) -> None:
    setup_logging()
    load_dotenv()
    slot, manual = resolve_invocation(
        os.getenv("SCAN_EVENT", ""),
        os.getenv("SCAN_SCHEDULE", ""),
        os.getenv("SCAN_SLOT", ""),
        datetime.now(TIMEZONE),
    )
    shown = slot or ("(elle çalıştırma)" if manual else "(yok)")
    text = alert_text(
        job=os.getenv("FAILED_JOB", "").strip() or "tarama",
        mode=mode,
        slot=shown,
        run_url=os.getenv("RUN_URL", "").strip(),
    )
    token = os.getenv("TELEGRAM_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if token and chat_id:
        try:
            send_messages(token, chat_id, [text], silent=mode in SILENT_MODES)
        except Exception:
            logger.exception("Test uyarısı Telegram'a gidemedi")
    else:
        logger.warning("Telegram ayarı yok, test uyarısı gönderilmedi")
    ping_mode(mode, "fail", _urls())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Başarısız test uyarısı")
    parser.add_argument("--mode", required=True, choices=["bist", "crypto", "evaluate", "all", "backup", "report"])
    args = parser.parse_args(argv)
    notify_test_failure(args.mode)
    return 0


if __name__ == "__main__":
    sys.exit(main())
