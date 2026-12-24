"""F3-e koşu komutları (docs/BACKTEST.md; workflow: .github/workflows/backtest_run.yml).

Komutlar (hepsi ağsız; hesap yapanlar safety.guarded içinde, yani çıktı yalnız beyaz liste):
  attempt  --kind --data --expect --out [--no-fingerprint]
           Donmuş veriyi doğrular (motor çağrılmadan), deneme kaydı yazar: commit, veri
           özeti, parametre özeti ve kural parmak izi. Sonuç içermez.
  units    --group hukum|bilgi --kind --data --expect --out
           Birimleri koşar (hukum: BIST hüküm ve kripto hüküm iki süreçte paralel).
  verdict  --units --out          verdict.json ve run_manifest.json
  report   --hukum --out [--bilgi] [--summary]
           Rapor; --summary ile koşu sayfasına da. Önce hüküm CSV'lerden yeniden hesaplanır,
           kayıtlı verdict.json ile bayt bayt aynı değilse durur.
  fingerprint                     Kural parmak izi (sabit sentetik paket, küçük birimler).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import socket
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import asdict, fields
from datetime import date
from decimal import Decimal
from pathlib import Path

from src.backtest import safety
from src.backtest.bundle import BundleError, json_text, sha256_bytes, write_text_lf

FINGERPRINT_DRAWS = 50
GROUPS = {"hukum": ("bist_hukum", "kripto_hukum"), "bilgi": ("bist_bilgi",)}


# --- ağ ----------------------------------------------------------------------------------


def block_network() -> None:
    """Koşu donmuş veriyle yapılır: her bağlantı denemesi hata verir (süreç boyunca)."""

    def refuse(*_args, **_kwargs):
        raise OSError("ağ kapalı (geriye dönük test koşusu donmuş veriyle yapılır)")

    socket.socket.connect = refuse  # type: ignore[method-assign]
    socket.socket.connect_ex = refuse  # type: ignore[method-assign]
    socket.create_connection = refuse  # type: ignore[assignment]
    socket.getaddrinfo = refuse  # type: ignore[assignment]


@contextmanager
def offline():
    """block_network, çıkışta eski hâline döner (aynı süreçte testler ve parmak izi için)."""
    saved = (socket.socket.connect, socket.socket.connect_ex, socket.create_connection, socket.getaddrinfo)
    block_network()
    try:
        yield
    finally:
        socket.socket.connect, socket.socket.connect_ex, socket.create_connection, socket.getaddrinfo = saved


# --- parametreler ------------------------------------------------------------------------


def _plain(value: object) -> object:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = [_plain(v) for v in value]
        return sorted(items, key=str) if isinstance(value, (set, frozenset)) else items
    if isinstance(value, (int, float, str, bool)) or value is None:
        return value
    return repr(value) if not hasattr(value, "isoformat") else value.isoformat()


def parameters() -> dict:
    """Koşuyu belirleyen her değer: config sabitleri, motor, rastgele, bootstrap, hüküm, kesim."""
    from src import config
    from src.backtest import bootstrap, engine, freeze, verdict

    constants = {
        name: _plain(getattr(config, name))
        for name in sorted(dir(config))
        if name.isupper() and not callable(getattr(config, name))
    }
    backtest = engine.BacktestConfig()
    return {
        "config": constants,
        "engine": {
            "units": [_plain(asdict(unit)) for unit in engine.UNITS],
            "backtest_config": {f.name: _plain(getattr(backtest, f.name)) for f in fields(backtest)},
            "bist_scan_at": engine.BIST_SCAN_AT.isoformat(),
            "crypto_scan_at": engine.CRYPTO_SCAN_AT.isoformat(),
            "stock_window_years": engine.STOCK_WINDOW_YEARS,
            "crypto_window_bars": engine.CRYPTO_WINDOW_BARS,
        },
        "bootstrap": {"seed": bootstrap.SEED, "draws": bootstrap.N_BOOT,
                      "percentiles": list(bootstrap.PERCENTILES), "method": bootstrap.METHOD,
                      "digits": bootstrap.DIGITS},
        "verdict": verdict.parameters(),
        "data": {"cutoff": freeze.CUTOFF.isoformat(), "last_decision_day": freeze.LAST_DECISION_DAY.isoformat()},
    }


def parameters_sha() -> str:
    return sha256_bytes(json_text(parameters()).encode("utf-8"))


def commit() -> str:
    sha = os.environ.get("GITHUB_SHA", "").strip()
    if sha:
        return sha
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except Exception:  # noqa: BLE001
        return "bilinmiyor"


# --- veri --------------------------------------------------------------------------------


def expected_universe(kind: str):
    if kind == "prova":
        from src.backtest.synth import prova_universe

        return prova_universe()
    from src.backtest.freeze import real_universe

    return real_universe()


def load(kind: str, data: Path, expect: Path):
    """Doğrulanmış paket (motor çağrılmadan önce). Prova gerçek pakete hiç bakmaz."""
    from src.backtest.bundle import verify_bundle
    from src.backtest.freeze import horizon_problems

    expected = json.loads(expect.read_text(encoding="utf-8"))
    if kind == "prova" and (expected.get("mode") != "prova" or expected.get("artifact") not in (None, "prova-frozen")):
        raise BundleError("prova yalnız sentetik paketle çalışır")
    if kind == "gercek" and expected.get("mode") != "gercek":
        raise BundleError("gerçek koşu için beklenen paket gerçek değil")
    return verify_bundle(data, expected, universe=expected_universe(kind),
                         horizon_check=lambda view, cut: horizon_problems(view, cut))


# --- birimler ----------------------------------------------------------------------------


def run_unit(kind: str, data: str, expect: str, unit, out: str, draws: int | None = None) -> None:
    """Tek birim (alt süreçte de çalışır): doğrula, koş, yaz. Hiçbir şey yazdırmaz."""
    from dataclasses import replace

    from src.backtest.engine import BacktestConfig, Engine
    from src.backtest.output import write_unit

    with offline():
        bundle = load(kind, Path(data), Path(expect))
        config = BacktestConfig() if draws is None else replace(BacktestConfig(), draws=draws)
        result = Engine(unit, bundle.assets, bundle.data, config).run()
        write_unit(Path(out), result)


def units_of(group: str):
    from src.backtest.engine import UNITS

    names = GROUPS[group]
    return [unit for unit in UNITS if unit.name in names]


def run_group(kind: str, data: Path, expect: Path, group: str, out: Path) -> int:
    units = units_of(group)
    safety.say(f"birimler başladı: {', '.join(u.name for u in units)}")
    outcomes = safety.run_parallel(
        [(run_unit, (kind, str(data), str(expect), unit, str(out))) for unit in units]
    )
    failed = [(unit.name, o.error) for unit, o in zip(units, outcomes, strict=True) if not o.ok]
    for name, error in failed:
        safety.say(f"birim {name} düştü: {error}")
    if failed:
        return 1
    safety.say(f"birimler bitti: {', '.join(u.name for u in units)}")
    return 0


# --- parmak izi --------------------------------------------------------------------------


def fingerprint_units():
    from src.backtest.engine import Unit

    return [
        Unit("bist_hukum", "bist", "hukum", date(2024, 3, 1), date(2024, 5, 31)),
        Unit("kripto_hukum", "crypto", "hukum", date(2024, 3, 1), date(2024, 4, 30)),
    ]


def folder_digest(folder: Path) -> str:
    lines = [
        f"{path.relative_to(folder).as_posix()} {hashlib.sha256(path.read_bytes()).hexdigest()}"
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    ]
    return sha256_bytes(("\n".join(lines) + "\n").encode("utf-8"))


def fingerprint() -> str:
    """Sabit sentetik paket + küçük birimler + hüküm: çıktıların özeti. Kural değişirse değişir."""
    from src.backtest.freeze import freeze
    from src.backtest.synth import prova_sources
    from src.backtest.verdict import compute

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        document = freeze(root / "frozen", prova_sources(), mode="prova", check_fresh=False)
        expect = root / "expect.json"
        write_text_lf(expect, json_text(document))
        units = root / "units"
        for unit in fingerprint_units():
            run_unit("prova", str(root / "frozen" / "bundle"), str(expect), unit, str(units), FINGERPRINT_DRAWS)
        _verdicts, text = compute(units)
        write_text_lf(units / "verdict.json", text)
        return folder_digest(units)


# --- deneme kaydı ------------------------------------------------------------------------


def attempt_record(kind: str, data: Path, expect: Path, with_fingerprint: bool) -> dict:
    bundle = load(kind, data, expect)
    expected = json.loads(expect.read_text(encoding="utf-8"))
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    run_attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
    return {
        "kind": kind,
        "run_id": int(run_id) if run_id.isdigit() else None,
        "run_attempt": int(run_attempt) if run_attempt.isdigit() else None,
        "commit": commit(),
        "data_sha256": bundle.sha256,
        "freeze_run_id": expected.get("freeze_run_id"),
        "params_sha256": parameters_sha(),
        "fingerprint": fingerprint() if with_fingerprint else None,
    }


def data_summary(data: Path | None) -> dict | None:
    """BACKTEST.md §9: veri indirme zamanı ve dosya özetleri (donmuş paketten)."""
    if data is None:
        return None
    from src.backtest.bundle import DATA_MANIFEST, RUN_INFO

    manifest = json.loads((data / DATA_MANIFEST).read_text(encoding="utf-8"))
    info_path = data / RUN_INFO
    info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.is_file() else None
    return {
        "bundle_sha256": hashlib.sha256((data / DATA_MANIFEST).read_bytes()).hexdigest(),
        "mode": manifest.get("mode"),
        "cutoff": manifest.get("cutoff"),
        "deposit_series": manifest.get("deposit_series"),
        "files": manifest.get("files"),
        "freeze_run": info,
    }


def run_manifest(units: Path, attempt: dict | None, data: Path | None = None) -> dict:
    from src.backtest import bootstrap
    from src.backtest.engine import BacktestConfig
    from src.config import MEASURE_VERSION

    try:
        freeze_list = subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True,
                                     text=True, check=True).stdout
    except Exception:  # noqa: BLE001
        freeze_list = ""
    return {
        "commit": commit(),
        "measure_version": MEASURE_VERSION,
        "seeds": {"random_prefix": BacktestConfig().random_prefix, "random_draws": BacktestConfig().draws,
                  "bootstrap_seed": bootstrap.SEED, "bootstrap_draws": bootstrap.N_BOOT},
        "parameters_sha256": parameters_sha(),
        "parameters": parameters(),
        "attempt": attempt,
        "data": data_summary(data),
        "units": {path.parent.name: hashlib.sha256(path.read_bytes()).hexdigest()
                  for path in sorted(units.glob("*/signals.csv"))},
        "python": platform.python_version(),
        "pip_freeze_sha256": sha256_bytes(freeze_list.encode("utf-8")),
        "run_id": os.environ.get("GITHUB_RUN_ID", ""),
        "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT", ""),
    }


# --- komut satırı ------------------------------------------------------------------------


def _single(folder: Path, pattern: str) -> Path:
    found = sorted(p for p in folder.glob(pattern) if p.is_dir())
    if len(found) != 1:
        raise BundleError(f"{folder}: tam olarak bir '{pattern}' bekleniyordu, {len(found)} var")
    return found[0]


def resolve_units(folder: Path) -> Path:
    """İndirilen artifact klasörü: units/ doğrudan ya da tek alt klasörde."""
    if (folder / "verdict.json").is_file():
        return folder
    return _single(folder, "*")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="F3-e geriye dönük test koşusu")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("attempt")
    p.add_argument("--kind", choices=("prova", "gercek"), required=True)
    p.add_argument("--data", required=True)
    p.add_argument("--expect", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--no-fingerprint", action="store_true")
    p = sub.add_parser("units")
    p.add_argument("--group", choices=tuple(GROUPS), required=True)
    p.add_argument("--kind", choices=("prova", "gercek"), required=True)
    p.add_argument("--data", required=True)
    p.add_argument("--expect", required=True)
    p.add_argument("--out", required=True)
    p = sub.add_parser("verdict")
    p.add_argument("--units", required=True)
    p.add_argument("--attempt")
    p.add_argument("--data", help="donmuş paket klasörü (manifest'e indirme zamanı ve dosya özetleri)")
    p.add_argument("--out", required=True)
    p = sub.add_parser("report")
    p.add_argument("--hukum", required=True)
    p.add_argument("--bilgi")
    p.add_argument("--out", required=True)
    p.add_argument("--summary", action="store_true")
    sub.add_parser("fingerprint")
    args = parser.parse_args(argv)

    def body() -> int:
        try:
            with offline():
                return _dispatch(args)
        except BundleError as exc:  # veri/dosya sorunu: mesaj sonuç içermez, yazılır
            safety.say(f"DURDU: {exc}")
            return 2

    return safety.guarded(body)


def _dispatch(args) -> int:
    if args.command == "attempt":
        record = attempt_record(args.kind, Path(args.data), Path(args.expect), not args.no_fingerprint)
        write_text_lf(Path(args.out) / "attempt.json", json_text(record))
        safety.say(f"veri doğrulandı: paket {record['data_sha256']}, parametre {record['params_sha256']}")
        if record["fingerprint"]:
            safety.say(f"kural parmak izi {record['fingerprint']}")
        return 0
    if args.command == "units":
        return run_group(args.kind, Path(args.data), Path(args.expect), args.group, Path(args.out))
    if args.command == "verdict":
        from src.backtest.verdict import compute

        units = Path(args.units)
        _verdicts, text = compute(units)
        out = Path(args.out)
        write_text_lf(out / "verdict.json", text)
        attempt = json.loads(Path(args.attempt).read_text(encoding="utf-8")) if args.attempt else None
        data = Path(args.data) if args.data else None
        write_text_lf(out / "run_manifest.json", json_text(run_manifest(units, attempt, data)))
        safety.say("hüküm yazıldı (verdict.json)")
        return 0
    if args.command == "report":
        from src.backtest.report import write_report

        hukum = resolve_units(Path(args.hukum))
        bilgi = None
        if args.bilgi and Path(args.bilgi).is_dir():
            candidates = [p for p in Path(args.bilgi).rglob("bist_bilgi") if p.is_dir()]
            if len(candidates) > 1:
                raise BundleError("birden fazla bilgi birimi bulundu")
            bilgi = candidates[0].parent if candidates else None
        write_report(hukum, bilgi, Path(args.out), summary=args.summary)
        safety.say("rapor yazıldı (report.md)")
        return 0
    if args.command == "fingerprint":
        safety.say(fingerprint())
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
