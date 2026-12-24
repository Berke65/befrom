"""Workflow yardımcısı: koşu türüne göre hangi donmuş verinin indirileceği.

TUR=gercek: backtest/frozen.json'daki dondurma koşusu, artifact 'backtest-frozen'.
TUR=prova (ya da boş/bilinmeyen): PROVA_VERI koşusu, artifact 'prova-frozen', beklenen
özet backtest/prova_frozen.json. Prova gerçek donmuş veriye hiç erişmez.
Çıktı GITHUB_OUTPUT'a: run_id, name, expect, kind, prefix.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

FROZEN = Path("backtest/frozen.json")
PROVA_EXPECT = Path("backtest/prova_frozen.json")


def source(tur: str, prova_run: str) -> dict[str, str]:
    if tur == "gercek":
        if not FROZEN.is_file():
            raise SystemExit("backtest/frozen.json yok: gerçek koşu için önce veri dondurulup commit edilmeli")
        frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
        run_id = str(frozen.get("freeze_run_id") or "")
        if not run_id.isdigit() or frozen.get("artifact") != "backtest-frozen" or frozen.get("mode") != "gercek":
            raise SystemExit("backtest/frozen.json bozuk ya da gerçek dondurmaya ait değil")
        return {"run_id": run_id, "name": "backtest-frozen", "expect": FROZEN.as_posix(), "kind": "gercek",
                "prefix": "backtest"}
    if not prova_run.strip().isdigit():
        raise SystemExit("prova için 'prova_veri_kosusu' (veri dondur PROVA koşusunun numarası) gerekli")
    return {"run_id": prova_run.strip(), "name": "prova-frozen", "expect": PROVA_EXPECT.as_posix(),
            "kind": "prova", "prefix": "prova"}


def main() -> int:
    tur = os.environ.get("TUR", "")
    if tur == "rapor":
        values = {"run_id": "", "name": "", "expect": "", "kind": "rapor", "prefix": "backtest"}
    else:
        values = source(tur, os.environ.get("PROVA_VERI", ""))
    output = os.environ.get("GITHUB_OUTPUT")
    lines = "".join(f"{key}={value}\n" for key, value in values.items())
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(lines)
    print(f"veri kaynağı: tür {values['kind']}, artifact {values['name'] or '-'}, koşu {values['run_id'] or '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
