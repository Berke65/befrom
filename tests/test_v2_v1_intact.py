"""v1 korunur (docs/BACKTEST_V2.md §14, §15): v1 kodu, kilidi, donmuş kaydı, sonuçları, ön kaydı
ve workflow'ları c16deff değerlerinde kalır; v2 ön kaydı 30dd40d değerinde kalır.

Karşılaştırma commit'teki git blob özetleriyle yapılır (`git ls-tree HEAD`), çalışma kopyasının
baytlarıyla değil: core.autocrlf=true iken Windows kopyası CRLF taşır, blob LF'dir. CI'daki sığ
checkout'ta (fetch-depth 1) da çalışır: yalnız HEAD ağacı okunur, eski commit gerekmez.
Commit edilmemiş değişiklik ayrıca git status ile yakalanır.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

V1_PATHS = (
    "src/backtest", "backtest", "docs/BACKTEST.md",
    ".github/workflows/backtest_freeze.yml", ".github/workflows/backtest_run.yml",
    ".github/workflows/backtest_probe.yml",
)
V2_PREFIXES = ("src/backtest/v2/", "backtest/v2/")
"""v2'nin kendi dosyaları (D5-D6'da backtest/v2/ eklenir); v1 sayılmaz."""

# c16deff'teki blob özetleri (git ls-tree -r c16deff).
V1_BLOBS = {
    ".github/workflows/backtest_freeze.yml": "c81a3343d377f7a239b47aacec88b18b070b422a",
    ".github/workflows/backtest_probe.yml": "8777c457cca9a9c1b4fda194dcb8f4958110de31",
    ".github/workflows/backtest_run.yml": "001d087fe469fd80841047486abe5b351ac5ede5",
    "backtest/LOCK.json": "ab3c21e360bd779f9b396397ae429680f6f726c2",
    "backtest/frozen.json": "575b6e7c04685856276cf438328242c34cccf801",
    "backtest/prova_frozen.json": "57998554bf5e065b82de9b48d35371a11e60a978",
    "backtest/results/.gitattributes": "b746772b6cda0edb9a3995c3f95e0dde764ed2ae",
    "backtest/results/51935948748/attempt.json": "4d2568413122a92ecbcf29feed53ced22d720d62",
    "backtest/results/51935948748/bist_bilgi/manifest.json": "2aee98e282640e83c913a2ee33ab400c021a11ce",
    "backtest/results/51935948748/bist_bilgi/signals.csv": "c5536b7fcc0e45cc24a8550caa818dcb832dde88",
    "backtest/results/51935948748/bist_hukum/manifest.json": "ddf2f62015fe1baf7fdd38722f3bf6cea12e8b40",
    "backtest/results/51935948748/bist_hukum/signals.csv": "c16212224c0151c148f7ef1781776f167525a5bc",
    "backtest/results/51935948748/kripto_hukum/manifest.json": "82391e8b1490881bbf876a7b36b3b340581a56d5",
    "backtest/results/51935948748/kripto_hukum/signals.csv": "81b32123fbe71c2d23312e69fac5c8e718901b80",
    "backtest/results/51935948748/report.md": "32b014c440e4a453ce667b02865100166f32deb7",
    "backtest/results/51935948748/run_manifest.json": "b5ac4efb0cdcf810f5491e82c56d7395f9070844",
    "backtest/results/51935948748/verdict.json": "37103640d4dde7116c5a0fc86f9267b80d1b8370",
    "docs/BACKTEST.md": "666d7f1eed9c17db42d03e51598945df182e87d2",
    "src/backtest/__init__.py": "70d3d7d7a2420d612e7e791edabb9a6bad08dfff",
    "src/backtest/bootstrap.py": "0b45e672fec778c1515aacd200a148e0e5e800ec",
    "src/backtest/bundle.py": "5251d8e434316d3abb05af8cf45ca3fb7d5129e0",
    "src/backtest/engine.py": "166c8ef1015216d1bbaf4b1586c232df92e8944b",
    "src/backtest/freeze.py": "2121a6ca6be3a1b3ce151f50be92ae1a702ca805",
    "src/backtest/github.py": "3005c22d5972e639f56b492b405ac48c713954a3",
    "src/backtest/lock.py": "b1c240bb145aa399a40fdda0ece8d29a98d6bfbb",
    "src/backtest/output.py": "b4aa56924dc18efced3f8b51163d079ada543f75",
    "src/backtest/positions.py": "8f6d2418233f5ec40329e800bcfd804d3784b9aa",
    "src/backtest/probe.py": "46f06edcd1bfbbc577212b0984b32b6c3858a087",
    "src/backtest/randoms.py": "22b02afa2d13fc445c6261c289e02c241006ee8c",
    "src/backtest/report.py": "32ab50b23ab3b3ca77bd5bdce5374aee3ee344c9",
    "src/backtest/run.py": "1c92576e93da2f26b62d809021e5bdf6f2234933",
    "src/backtest/safety.py": "5053b26c49beda262c72e31f56509682ec116a87",
    "src/backtest/synth.py": "54e0681c454e486df00fa3d50b64ebf671cc7a0b",
    "src/backtest/verdict.py": "a029030cf31cf8089cb5209f4573c191f8a084e3",
    "src/backtest/wf.py": "c55045f731b45787c73b610b731e8eea5fccbcee",
}
V2_DOC = ("docs/BACKTEST_V2.md", "df73a89dc4bb7beef9788944b17aff60001386a1")
"""Ön kayıt onaylandığı commit'teki (30dd40d) blob; belge DONMUŞTUR."""


def _git(*args: str, cwd: Path = ROOT) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def tree_blobs(cwd: Path = ROOT, paths: tuple[str, ...] = V1_PATHS) -> dict[str, str]:
    """HEAD ağacındaki (yol → blob) eşlemesi; v2 klasörleri hariç."""
    out = {}
    for line in _git("ls-tree", "-r", "HEAD", "--", *paths, cwd=cwd).splitlines():
        meta, _tab, path = line.partition("\t")
        _mode, kind, blob = meta.split()
        if kind == "blob" and not path.startswith(V2_PREFIXES):
            out[path] = blob
    return out


def test_v1_files_in_the_commit_are_byte_for_byte_c16deff() -> None:
    found = tree_blobs()
    assert set(found) == set(V1_BLOBS), (sorted(set(found) - set(V1_BLOBS)), sorted(set(V1_BLOBS) - set(found)))
    changed = sorted(path for path, blob in V1_BLOBS.items() if found[path] != blob)
    assert changed == []


def test_v2_preregistration_is_unchanged_in_the_commit() -> None:
    path, blob = V2_DOC
    assert tree_blobs(paths=(path,)) == {path: blob}


def test_no_uncommitted_change_to_v1_files_or_the_v2_document() -> None:
    status = _git("status", "--porcelain", "--untracked-files=no", "--", *V1_PATHS, V2_DOC[0])
    lines = [line for line in status.splitlines() if not line[3:].startswith(V2_PREFIXES)]
    assert lines == []


def test_working_copy_hashes_like_the_blob_despite_line_endings() -> None:
    """git hash-object satır sonu dönüşümünü uygular: CRLF kopyada da blob özeti çıkar."""
    path, blob = V2_DOC
    assert _git("hash-object", "--", path).strip() == blob


def test_check_works_in_a_shallow_clone(tmp_path: Path) -> None:
    """CI checkout derinliği (1): eski commit olmadan da aynı sonuç."""
    clone = tmp_path / "sig"
    try:
        _git("clone", "--quiet", "--depth", "1", "--no-checkout", ROOT.as_uri(), str(clone), cwd=tmp_path)
    except subprocess.CalledProcessError as exc:  # pragma: no cover - git yoksa CI zaten düşer
        pytest.fail(f"sığ klon yapılamadı: {exc.stderr}")
    assert _git("rev-parse", "--is-shallow-repository", cwd=clone).strip() == "true"
    assert _git("rev-parse", "HEAD", cwd=clone).strip() == _git("rev-parse", "HEAD").strip()
    assert tree_blobs(cwd=clone) == tree_blobs()
    assert tree_blobs(cwd=clone, paths=(V2_DOC[0],)) == {V2_DOC[0]: V2_DOC[1]}
