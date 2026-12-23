"""Ağ çağrıları için artan beklemeli yeniden deneme."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from src.config import RETRY_ATTEMPTS, RETRY_BASE_SECONDS
from src.notify.redact import redact

logger = logging.getLogger(__name__)


def with_retry[T](
    action: Callable[[], T],
    *,
    attempts: int = RETRY_ATTEMPTS,
    base_seconds: float = RETRY_BASE_SECONDS,
) -> T:
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return action()
        except Exception as exc:
            last_error = exc
            if attempt == attempts:
                break
            delay = base_seconds * (2 ** (attempt - 1))
            logger.warning(
                "Ağ çağrısı başarısız (%s/%s): %s. %.0f sn sonra tekrar denenecek.",
                attempt,
                attempts,
                redact(str(exc)),
                delay,
            )
            time.sleep(delay)
    assert last_error is not None
    raise last_error
