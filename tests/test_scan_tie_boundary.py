"""F3-c ek donduran test: ilk 5 sınırında eşit puan. allocate sınıf içinde kendisi
yeniden sıraladığı için zincirdeki (-puan, sembol) sırası yalnız 5. ve 6. sıra eşit
puanlıyken görünür; test_scan_freeze bu sınırı kapsamıyordu (mutasyonla görüldü).
Beklenen değer taşımadan önceki kodla (fe98431) doğrulandı. Yalnız _scan çağrılır."""

from __future__ import annotations

import logging

from src.db.models import AssetType
from tests.test_scan_freeze import (
    BIST_DAY,
    WEIGHTS,
    _feed,
    _freeze,
    _FreezeRepo,
    _run_scan,
    _series,
)


def test_equal_scores_at_the_top_five_cut_keep_the_alphabetical_first(monkeypatch, caplog) -> None:
    repo = _FreezeRepo()
    repo.weights["stock"] = dict(WEIGHTS)
    repo.settings["random_seed"] = "dondurma-tohumu"
    plan = {
        "AAA.IS": _series(BIST_DAY, "100", "1.001", spike=True),  # 7
        "BBB.IS": _series(BIST_DAY, "100", "1.001", spike=True),  # 7
        "CCC.IS": _series(BIST_DAY, "100", "1.001", spike=True),  # 7
        "DDD.IS": _series(BIST_DAY, "50", "1.001"),               # 6
        "TIA.IS": _series(BIST_DAY, "30", "1.003", spike=True),   # 5, 5. sıra
        "TIB.IS": _series(BIST_DAY, "30", "1.003", spike=True),   # 5, 6. sıra: kesilir
    }
    for symbol in plan:
        repo.add_asset(symbol=symbol, name=symbol.split(".")[0], asset_type=AssetType.stock)
    _feed(monkeypatch, plan)
    _freeze(monkeypatch, "2026-12-22T18:30:00+03:00")

    with caplog.at_level(logging.INFO):
        captured = _run_scan(repo, "BIST", ["stock"], caplog)

    assert [row[1] for row in captured["signals"]] == ["AAA.IS", "BBB.IS", "CCC.IS", "DDD.IS", "TIA.IS"]
