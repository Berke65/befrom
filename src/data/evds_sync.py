"""İlk canlı koşuda EVDS erişimini dener. Anahtar ve adres yazdırılmaz. Hata deploy'u düşürmez."""

from __future__ import annotations

import sys
from datetime import datetime

from src.config import TIMEZONE
from src.data.evds import SERIES, refresh_deposit
from src.db.repository import Repository
from src.db.session import get_session_factory
from src.logging_setup import setup_logging


def main() -> int:
    setup_logging()
    session = get_session_factory()()
    try:
        notice = refresh_deposit(Repository(session), datetime.now(TIMEZONE).date())
        session.commit()
    except Exception as exc:
        session.rollback()
        print(f"evds {SERIES} durum=okunamadi {type(exc).__name__}")
        return 0
    finally:
        session.close()
    if notice:
        print(f"evds {SERIES} durum=veri_yok")
    else:
        print(f"evds {SERIES} durum=yazildi")
    return 0


if __name__ == "__main__":
    sys.exit(main())
