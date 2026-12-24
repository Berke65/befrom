"""tests/test_backtest_leak.py için: sonuç sızdırmaya çalışan sahte işler (alt süreçte koşar).

SECRET, bir sinyal sembolü ve getiri gibi davranır; hiçbir çıktıda görünmemeli.
"""

from __future__ import annotations

import logging
import os
import sys
import warnings

SECRET = "THYAO 12.34"


def noisy() -> None:
    """Her yoldan yazmayı dener, sonra mesajında sonuç olan bir hatayla düşer."""
    import numpy as np
    import pandas as pd

    print(SECRET)
    print(SECRET, file=sys.stderr)
    os.write(1, f"{SECRET} fd1\n".encode())
    os.write(2, f"{SECRET} fd2\n".encode())
    logging.getLogger("src.backtest.engine").error("sinyal %s", SECRET)
    logging.basicConfig()
    logging.warning(SECRET)
    warnings.warn(SECRET, RuntimeWarning, stacklevel=1)
    np.log(np.array([-1.0]))  # numpy RuntimeWarning
    pd.Series([1, 2]).astype("int64").view("float64") if hasattr(pd.Series, "view") else None
    warnings.warn(f"pandas benzeri {SECRET}", FutureWarning, stacklevel=1)
    try:
        raise KeyError(SECRET)
    except KeyError as inner:
        raise ValueError(f"getiri {SECRET}") from inner


def quiet_ok() -> None:
    print(SECRET)


def patched_unit(*args) -> None:
    """Gerçek run_unit yolu; motor mesajında sonuç olan hatayla düşer."""
    from src.backtest import engine, run

    def boom(self):
        warnings.warn(SECRET, UserWarning, stacklevel=1)
        raise RuntimeError(f"{SECRET} sinyal sayısı 17")

    engine.Engine.run = boom
    run.run_unit(*args)
