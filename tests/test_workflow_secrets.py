"""Kodun ortamdan okuduğu secret'lar, onu çalıştıran workflow adımında secrets'tan eşlenmiş olmalı.

19.12.2026: EVDS_API_KEY secret'ı tanımlıydı ama scan.yml'de eşlenmediği için Python'a
ulaşmıyordu. Testler secret değerine bakmaz, yalnız ${{ secrets.X }} metnine bakar.
"""

from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(".github/workflows")

# Komut parçası -> o komutun ihtiyaç duyduğu secret kaynaklı değişkenler.
REQUIRED = {
    "python -m src.main": (
        "EVDS_API_KEY",
        "DATABASE_URL",
        "TELEGRAM_TOKEN",
        "TELEGRAM_CHAT_ID",
        "BUDGET_TRY",
        "HC_PING_BIST",
        "HC_PING_CRYPTO",
        "HC_PING_EVALUATE",
        "HC_PING_REPORT",
    ),
    "python -m src.notify.ci_alert": ("TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID"),
    "python -m src.data.evds_sync": ("DATABASE_URL", "EVDS_API_KEY"),
    "python -m src.backtest.probe": ("EVDS_API_KEY",),
}

# Kodun bu adları gerçekten okuduğunu kaynak metninden doğrular.
READ_BY = {
    "EVDS_API_KEY": "src/data/evds.py",
    "DATABASE_URL": "src/config.py",
    "TELEGRAM_TOKEN": "src/config.py",
    "TELEGRAM_CHAT_ID": "src/config.py",
    "BUDGET_TRY": "src/config.py",
    "HC_PING_REPORT": "src/config.py",
}

# Aynı adı okuyan ikinci yer (alert işi Settings kullanmaz).
ALSO_READ_BY = {"HC_PING_REPORT": "src/notify/ci_alert.py"}


def _steps(command: str) -> list[tuple[str, dict[str, str]]]:
    """Komutu çalıştıran her adım için (ad, etkin env) döndürür: workflow + iş + adım."""
    found = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        top_env = data.get("env") or {}
        for job_name, job in (data.get("jobs") or {}).items():
            job_env = job.get("env") or {}
            for index, step in enumerate(job.get("steps") or []):
                if command not in str(step.get("run") or ""):
                    continue
                env = {**top_env, **job_env, **(step.get("env") or {})}
                label = f"{path.name}:{job_name}:{step.get('name') or index}"
                found.append((label, {key: str(value) for key, value in env.items()}))
    return found


@pytest.mark.parametrize("command", sorted(REQUIRED))
def test_secret_variables_are_mapped_where_the_code_runs(command: str) -> None:
    steps = _steps(command)
    assert steps, f"'{command}' çalıştıran adım bulunamadı"
    for label, env in steps:
        for name in REQUIRED[command]:
            expected = f"${{{{ secrets.{name} }}}}"
            assert env.get(name, "").strip() == expected, f"{label}: {name} -> {expected} değil"


@pytest.mark.parametrize("name", sorted(READ_BY))
def test_the_code_reads_the_same_names(name: str) -> None:
    text = Path(READ_BY[name]).read_text(encoding="utf-8")
    assert f'"{name}"' in text, f"{READ_BY[name]} {name} okumuyor"


@pytest.mark.parametrize("name", sorted(ALSO_READ_BY))
def test_the_alert_reads_the_same_names(name: str) -> None:
    text = Path(ALSO_READ_BY[name]).read_text(encoding="utf-8")
    assert f'"{name}"' in text, f"{ALSO_READ_BY[name]} {name} okumuyor"


SCAN_PINGS = ("HC_PING_BIST", "HC_PING_CRYPTO", "HC_PING_EVALUATE", "HC_PING_REPORT")


def test_scan_alert_maps_every_scan_ping_including_report() -> None:
    """scan.yml'in alert adımı tarama ve karne modlarına fail pingi atar (yedeğinki backup.yml'de)."""
    steps = [item for item in _steps("python -m src.notify.ci_alert") if item[0].startswith("scan.yml")]
    assert steps
    for label, env in steps:
        for name in SCAN_PINGS:
            assert env.get(name, "").strip() == f"${{{{ secrets.{name} }}}}", f"{label}: {name}"


def test_backtest_probe_never_gets_the_database_and_has_a_30_minute_cap() -> None:
    """F3-a: canlı veritabanına bağlanamaz; repo private, Actions dakikası sınırlı."""
    path = WORKFLOWS / "backtest_probe.yml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert "DATABASE_URL" not in path.read_text(encoding="utf-8")
    assert set(data[True]) == {"workflow_dispatch"}  # yalnız elle (yaml 'on' → True)
    for job in data["jobs"].values():
        assert job["timeout-minutes"] <= 30
