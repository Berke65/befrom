"""F3-e sonuç sızması (B, e): hesap düşerse sinyal, getiri ya da ara sonuç hiçbir çıktıya gitmez.

Ayrı Python süreçlerinde koşar (gerçek fd 1/2, gerçek alt süreçler); çıktının tamamı yakalanır.
Kapsam: print, doğrudan fd yazısı, loglar, warnings (numpy, pandas türü), hata mesajı ve
zinciri, paralel (spawn) alt süreçler ve gerçek run_unit yolu.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from tests.leak_helpers import SECRET

SECRET_PARTS = ("THYAO", "12.34", "sinyal sayısı")


def _python(code: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=180,
                          cwd=Path(__file__).resolve().parents[1])


def _clean(result: subprocess.CompletedProcess) -> str:
    text = (result.stdout + result.stderr).decode("utf-8", errors="replace")
    for part in SECRET_PARTS:
        assert part not in text, text
    return text


def test_guarded_crash_prints_only_type_and_location() -> None:
    result = _python(
        "from src.backtest import safety\n"
        "from tests.leak_helpers import noisy\n"
        "raise SystemExit(safety.guarded(lambda: noisy() or 0))\n"
    )
    text = _clean(result)
    assert result.returncode == 1
    assert "HATA: ValueError · tests/leak_helpers.py:" in text and "(noisy)" in text
    assert "UYARI: RuntimeWarning" in text and "UYARI: FutureWarning" in text
    assert "Traceback" not in text and "KeyError" not in text


def test_parallel_children_are_silenced_and_report_only_the_sanitized_line() -> None:
    result = _python(
        "from src.backtest import safety\n"
        "from tests.leak_helpers import noisy, quiet_ok\n"
        "def main():\n"
        "    outcomes = safety.run_parallel([(noisy, ()), (quiet_ok, ())])\n"
        "    for o in outcomes: safety.say('durum ' + str(o.ok) + ' ' + o.error)\n"
        "    return 0\n"
        "if __name__ == '__main__':\n"
        "    raise SystemExit(safety.guarded(main))\n"
    )
    text = _clean(result)
    assert result.returncode == 0, text
    assert "durum False HATA: ValueError · tests/leak_helpers.py:" in text
    assert "durum True" in text


def test_real_unit_path_crash_leaks_nothing_and_writes_no_output(tmp_path: Path) -> None:
    """run_group (paralel) → run_unit → doğrulanmış prova paketi → motor düşer."""
    from src.backtest.freeze import freeze
    from src.backtest.synth import prova_sources

    document = freeze(tmp_path / "frozen", prova_sources(), mode="prova", check_fresh=False)
    expect = tmp_path / "expect.json"
    expect.write_text(json.dumps(document), encoding="utf-8")
    out = tmp_path / "out"
    code = (
        "import sys\n"
        "from src.backtest import run, safety\n"
        "from src.backtest.engine import UNITS\n"
        "from tests.leak_helpers import patched_unit\n"
        "def main():\n"
        f"    args = ('prova', {str(tmp_path / 'frozen' / 'bundle')!r}, {str(expect)!r}, UNITS[2], {str(out)!r})\n"
        "    outcomes = safety.run_parallel([(patched_unit, args)])\n"
        "    for o in outcomes: safety.say('birim ' + o.error)\n"
        "    return 0 if all(o.ok for o in outcomes) else 1\n"
        "if __name__ == '__main__':\n"
        "    raise SystemExit(safety.guarded(main))\n"
    )
    result = _python(code)
    text = _clean(result)
    assert result.returncode == 1
    assert "birim HATA: RuntimeError · tests/leak_helpers.py:" in text
    assert not out.exists()


def test_units_command_with_missing_data_stops_with_a_plain_reason(tmp_path: Path) -> None:
    expect = tmp_path / "expect.json"
    expect.write_text(json.dumps({"mode": "prova", "artifact": "prova-frozen"}), encoding="utf-8")
    result = _python(
        "from src.backtest import run\n"
        f"raise SystemExit(run.main(['units', '--group', 'bilgi', '--kind', 'prova', '--data', "
        f"{str(tmp_path / 'yok')!r}, '--expect', {str(expect)!r}, '--out', {str(tmp_path / 'o')!r}]))\n"
    )
    text = _clean(result)
    assert result.returncode == 1
    assert "birim bist_bilgi düştü: HATA: BundleError" in text


def test_logging_is_disabled_inside_silent() -> None:
    import logging

    from src.backtest import safety

    with safety.silent():
        assert logging.root.manager.disable >= logging.CRITICAL
    assert SECRET  # yardımcı modül içe aktarıldı


@pytest.mark.parametrize("command", ["units", "verdict", "report", "attempt"])
def test_calculation_commands_run_guarded(command: str) -> None:
    """run.main her komutu safety.guarded içinde koşar (kaynak metni denetimi)."""
    source = (Path(__file__).resolve().parents[1] / "src" / "backtest" / "run.py").read_text(encoding="utf-8")
    assert "return safety.guarded(body)" in source
    assert f'args.command == "{command}"' in source
