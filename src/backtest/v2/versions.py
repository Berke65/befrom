"""v2 paket sürümleri (requirements-backtest-v2.txt): kurulu sürümler sabitlenenle aynı mı?

Workflow (.github/workflows/backtest_v2_run.yml) her işte
`pip install -r requirements.txt -c requirements-backtest-v2.txt` ile kurar. Hesap yapan her
komut (src.backtest.v2.run'un bütün komutları; lock_v2 guard, hukum, kayit) başlamadan önce
require() çağırır: sabitlenen bir paket kurulu değilse ya da sürümü farklıysa hesap başlamadan
durur, bütün kiplerde (PROVA, GERÇEK, RAPOR). Atlatan seçenek, bayrak ya da ortam değişkeni yok.

Kurulu sürümler ve Python sürümü run_manifest.json'a yazılır (report()).
"""

from __future__ import annotations

import platform
import re
from collections.abc import Callable, Mapping
from importlib import metadata
from pathlib import Path

from src.backtest.bundle import BundleError

PIN_FILE = Path(__file__).resolve().parents[3] / "requirements-backtest-v2.txt"
_LINE = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)==([A-Za-z0-9.+!_-]+)")


def normalized(name: str) -> str:
    """PEP 503 adı: büyük/küçük harf ve - _ . farkı yok."""
    return re.sub(r"[-_.]+", "-", name).lower()


def pinned(path: Path = PIN_FILE) -> dict[str, str]:
    """Kısıt dosyası → {ad: sürüm}. Yorum ve boş satır dışında her satır tam olarak ad==sürüm."""
    if not path.is_file():
        raise BundleError(f"{path.name} yok: paket sürümleri sabitlenmemiş")
    pins: dict[str, str] = {}
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        found = _LINE.fullmatch(line)
        if found is None:
            raise BundleError(f"{path.name} satır {number}: 'ad==sürüm' biçiminde değil")
        name = normalized(found.group(1))
        if name in pins:
            raise BundleError(f"{path.name} satır {number}: {name} iki kez sabitlenmiş")
        pins[name] = found.group(2)
    if not pins:
        raise BundleError(f"{path.name} boş: paket sürümleri sabitlenmemiş")
    return pins


def metadata_version(name: str) -> str | None:
    """Kurulu dağıtımın sürümü (importlib.metadata); kurulu değilse None."""
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


installed: Callable[[str], str | None] = metadata_version
"""Kurulu sürüm okuyucusu. Testler CI'daki farklı kurulumdan bağımsız olsun diye değiştirir
(tests/conftest.py); üretimde hep metadata_version."""


def mismatches(pins: Mapping[str, str], lookup: Callable[[str], str | None]) -> list[str]:
    """Sabitlenenden farklı ya da kurulu olmayan her paket için bir satır (ada göre sıralı)."""
    problems = []
    for name in sorted(pins):
        found = lookup(name)
        if found is None:
            problems.append(f"{name} kurulu değil (sabit {pins[name]})")
        elif found != pins[name]:
            problems.append(f"{name} {found} kurulu, sabit {pins[name]}")
    return problems


def require() -> dict[str, str]:
    """Fark varsa BundleError (hesap başlamadan durur). Dönüş: sabitlenen sürümler."""
    pins = pinned()
    problems = mismatches(pins, installed)
    if problems:
        raise BundleError("kurulu paket sürümleri requirements-backtest-v2.txt ile aynı değil: "
                          + "; ".join(problems))
    return pins


def report() -> dict:
    """run_manifest.json için: Python sürümü ve sabitlenen her paketin kurulu sürümü."""
    return {
        "python": platform.python_version(),
        "packages": {name: installed(name) for name in sorted(pinned())},
    }
