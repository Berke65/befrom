"""v2 sonuç sızması (docs/BACKTEST_V2.md §14, §15): hesap düşerse sembol, getiri ya da ara
sonuç hiçbir log ya da çıktıya gitmez; yarım çıktı klasörü kalmaz.

v1 sızıntı testinin (tests/test_backtest_leak.py) v2 motoruyla tekrarı. v2 komut satırı D4'te;
burada gerçek Engine.run ve output.write_result yolu safety.guarded içinde, ayrı Python
süreçlerinde koşar (gerçek fd 1/2); çıktının tamamı yakalanır.
"""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

import pytest
from tests.v2_leak_helpers import SECRET_SYMBOL, SECRET_VALUE

SECRET_PARTS = (SECRET_SYMBOL, "ZZSIR", SECRET_VALUE, "ZZB", "ZZC")


def _python(code: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=300,
                          cwd=Path(__file__).resolve().parents[1])


def _clean(result: subprocess.CompletedProcess) -> str:
    text = (result.stdout + result.stderr).decode("utf-8", errors="replace")
    for part in SECRET_PARTS:
        assert part not in text, text
    return text


@pytest.mark.parametrize(("helper", "error"), [
    ("crash_in_measure", "ValueError"),
    ("crash_in_random", "KeyError"),
    ("crash_while_writing", "OSError"),
])
def test_v2_crash_prints_only_type_and_location_and_leaves_no_output(tmp_path: Path, helper: str, error: str):
    out = tmp_path / "out"
    result = _python(
        "from src.backtest import safety\n"
        f"from tests.v2_leak_helpers import {helper}\n"
        f"raise SystemExit(safety.guarded(lambda: {helper}({str(out)!r}) or 0))\n"
    )
    text = _clean(result)
    assert result.returncode == 1, text
    assert f"HATA: {error} · " in text, text
    assert "Traceback" not in text
    assert not out.exists()
    assert list(tmp_path.iterdir()) == []


def test_v2_normal_run_writes_nothing_to_stdout_stderr_or_logs(tmp_path: Path, capfd, caplog):
    from tests.v2_leak_helpers import _run

    with caplog.at_level(logging.DEBUG):
        _run(str(tmp_path / "out"))
    captured = capfd.readouterr()
    assert captured.out == "" and captured.err == ""
    assert caplog.records == []
    assert (tmp_path / "out" / "K1_s" / "signals.csv").exists()


def test_v2_engine_and_output_source_has_no_print_or_logging():
    root = Path(__file__).resolve().parents[1] / "src" / "backtest" / "v2"
    for name in ("engine.py", "measure.py", "output.py"):
        source = (root / name).read_text(encoding="utf-8")
        assert "print(" not in source and "logging.getLogger" not in source and "warnings.warn" not in source, name
