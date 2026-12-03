"""Komut satırı girişi: python -m src.main --mode [bist|crypto|evaluate|all]"""

from __future__ import annotations

import argparse
import logging
import sys

from src.jobs.runner import run

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Orta vadeli yatırım fırsatı tarayıcısı")
    parser.add_argument(
        "--mode",
        required=True,
        choices=["bist", "crypto", "evaluate", "all"],
        help="bist: hisse ve gümüş, crypto: kripto, evaluate: sonuç ölçümü, all: üçü",
    )
    args = parser.parse_args(argv)
    try:
        status = run(args.mode)
    except Exception:
        logger.exception("Çalışma durdu")
        return 1
    return 0 if status == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
