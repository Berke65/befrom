"""Deploy sonrası gölge pozisyonları saklanan mumlarla bir kez yürütür.

Bağlantı dizesi yazdırılmaz.
"""

from __future__ import annotations

import sys
from datetime import datetime

from src.config import TIMEZONE
from src.db.repository import Repository
from src.db.session import get_session_factory
from src.portfolio.shadow import sync_shadow


def main() -> int:
    session = get_session_factory()()
    try:
        repo = Repository(session)
        rows = sync_shadow(repo, datetime.now(TIMEZONE).date())
        session.commit()
    except Exception as exc:
        session.rollback()
        print(f"gölge yazılamadı: {type(exc).__name__}")
        return 1
    finally:
        session.close()
    for row in rows:
        if row.exit_reason:
            print(
                f"gölge {row.symbol} {row.status} {row.exit_reason} "
                f"{row.exit_date} {row.exit_price}"
            )
        elif row.entry_price is not None:
            print(f"gölge {row.symbol} {row.status} giriş {row.entry_date} {row.entry_price}")
        else:
            print(f"gölge {row.symbol} {row.status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
