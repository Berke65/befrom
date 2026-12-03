"""Testler kırılırsa tarama yerine kısa uyarı gönderir."""

from __future__ import annotations

import argparse
import logging
import os
import sys

from dotenv import load_dotenv

from src.logging_setup import setup_logging
from src.notify.healthchecks import ping_mode
from src.notify.telegram import send_messages

logger = logging.getLogger(__name__)

ALERT = "⛔ Testler başarısız, tarama yapılmadı"


def _urls() -> dict[str, str | None]:
    load_dotenv()

    def optional(name: str) -> str | None:
        value = os.getenv(name, "").strip()
        return value or None

    return {
        "bist": optional("HC_PING_BIST"),
        "crypto": optional("HC_PING_CRYPTO"),
        "evaluate": optional("HC_PING_EVALUATE"),
    }


def notify_test_failure(mode: str) -> None:
    setup_logging()
    load_dotenv()
    token = os.getenv("TELEGRAM_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if token and chat_id:
        try:
            send_messages(token, chat_id, [ALERT])
        except Exception:
            logger.exception("Test uyarısı Telegram'a gidemedi")
    else:
        logger.warning("Telegram ayarı yok, test uyarısı gönderilmedi")
    ping_mode(mode, "fail", _urls())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Başarısız test uyarısı")
    parser.add_argument("--mode", required=True, choices=["bist", "crypto", "evaluate", "all"])
    args = parser.parse_args(argv)
    notify_test_failure(args.mode)
    return 0


if __name__ == "__main__":
    sys.exit(main())
