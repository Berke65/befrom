"""v2 koşu komutları (docs/BACKTEST_V2.md §11, §14; workflow .github/workflows/backtest_v2_run.yml).

Kipler: PROVA (varsayılan; yalnız sentetik veri, gerçek pakete ve gerçek kilide hiç dokunmaz)
ve GERÇEK (v1 paketi 51931110484, backtest/v2/frozen.json ile doğrulanır; kilit kontrolleri
src.backtest.v2.lock_v2'de, paket indirilmeden önce). RAPOR: hesap yok, rapor komutu.

Komutlar (hepsi ağsız ve sessiz: v1 safety.guarded, yalnız beyaz liste satırları loga gider):
  prova-data --size tam|kucuk --out D   Sentetik paket D/bundle ve beklenen belge D/expect.json.
  attempt  --kind --data [--expect] [--pre] --out
           Paketi doğrular (motor çağrılmadan; özetler, evren, sonlu fiyat), deneme kaydı attempt.json.
           Sonuç içermez.
  units    --kind --data [--expect] [--size] --out   Motor: bütün birimler → OUT/units/.
  verdict  --units --out [--attempt] [--data]         verdict.json ve run_manifest.json.
  report   --hukum --out [--summary]
           Hüküm CSV'lerden yeniden hesaplanır; kayıtlı verdict.json ile bayt bayt aynı değilse durur.
  fingerprint                                         v2 kural parmak izi (sabit sentetik piyasa).

Her komut başlamadan kurulu paket sürümleri requirements-backtest-v2.txt ile karşılaştırılır
(src.backtest.v2.versions); fark varsa bütün kiplerde hesap başlamadan durur (DURDU, kod 2).

Her satır kipi yazar ("PROVA · ", "GERÇEK · "). Hata yalnız aşama, sınıf ve konumla yazılır:
mesaj, sembol, getiri ve ara sonuç loga gitmez; çıktı klasörü bütün ya da hiç yazılır.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
from dataclasses import asdict
from datetime import date
from pathlib import Path

from src.backtest import safety
from src.backtest.bundle import BundleError, json_text, sha256_bytes, write_text_lf

PROVA, GERCEK = "prova", "gercek"
RAPOR = "rapor"
LABELS = {PROVA: "PROVA", GERCEK: "GERÇEK", RAPOR: "RAPOR", "parmakizi": "PARMAK İZİ"}
KIP = {PROVA: "PROVA", GERCEK: "GERCEK"}
BANNER = "PROVA - sentetik veri, gerçek sonuç değil"
MARKER = "KIP.txt"
FINGERPRINT_STOCKS = 10
FINGERPRINT_DRAWS = 20
FINGERPRINT_BOOT = 500


def say(kind: str, text: str) -> None:
    safety.say(f"{LABELS.get(kind, 'PROVA')} · {text}")


# --- parametreler ------------------------------------------------------------------------


def parameters() -> dict:
    """Koşuyu belirleyen her değer: config sabitleri, kurallar, motor, ölçüm, hüküm, veri."""
    from src import config
    from src.backtest.run import _plain
    from src.backtest.v2 import engine, lock_v2, measure, rules, verdict

    constants = {
        name: _plain(getattr(config, name))
        for name in sorted(dir(config))
        if name.isupper() and not callable(getattr(config, name))
    }
    return {
        "config": constants,
        "rules": {
            "rs_skip_bars": rules.RS_SKIP_BARS, "rs_lookback_bars": rules.RS_LOOKBACK_BARS,
            "min_bars": rules.MIN_BARS, "top_n": rules.TOP_N, "regime_bars": rules.REGIME_BARS,
            "budget": _plain(rules.BUDGET), "horizons": _plain(rules.HORIZONS), "index": rules.INDEX_SYMBOL,
            "hukum": _plain(rules.HUKUM), "k3_last_day": _plain(rules.K3_LAST_DAY), "tekrar": _plain(rules.TEKRAR),
        },
        "engine": {
            "prefix": engine.PREFIX, "draws": engine.DRAWS, "modes": _plain(engine.MODES),
            "units": [_plain(asdict(unit)) for unit in engine.UNITS],
        },
        "measure": {
            "fee": _plain(measure.FEE), "slip_fee": _plain(measure.SLIP_FEE),
            "withholding": _plain(measure.WITHHOLDING), "withholding_d1": _plain(measure.WITHHOLDING_D1),
            "break_limit": _plain(measure.BREAK_LIMIT), "d3_limit": _plain(measure.D3_LIMIT),
            "variants": [_plain(asdict(v)) for v in measure.VARIANTS],
        },
        "verdict": verdict.parameters(),
        "data": {"source_run": lock_v2.SOURCE_RUN_ID, "bundle_sha256": lock_v2.BUNDLE_SHA,
                 "cutoff": lock_v2.CUTOFF, "files": lock_v2.FILE_COUNT},
    }


def parameters_sha() -> str:
    return sha256_bytes(json_text(parameters()).encode("utf-8"))


def commit() -> str:
    from src.backtest.run import commit as v1_commit

    return v1_commit()


# --- veri --------------------------------------------------------------------------------


def size_of(kind: str, name: str | None):
    """Gerçekte boyut her zaman tam (engine.UNITS, 1000 tekrar, 10.000 bootstrap)."""
    from src.backtest.v2.synth_v2 import SIZES

    if kind == GERCEK:
        if name not in (None, "tam"):
            raise BundleError("gerçek koşunun boyutu değiştirilemez")
        return SIZES["tam"]
    return SIZES[name or "tam"]


def expected_for(kind: str, expect: str | None) -> dict:
    """Beklenen belge. Gerçek: yalnız backtest/v2/frozen.json. Prova: yalnız prova belgesi
    (gerçek kayda hiç bakılmaz)."""
    from src.backtest.v2 import lock_v2

    if kind == GERCEK:
        if expect not in (None, lock_v2.FROZEN_FILE):
            raise BundleError("gerçek koşu yalnız backtest/v2/frozen.json ile doğrulanır")
        document, problems = lock_v2.read_json(Path(lock_v2.FROZEN_FILE))
        if problems:
            raise BundleError("; ".join(problems))
        if document.get("mode") != GERCEK or document.get("bundle_sha256") != lock_v2.BUNDLE_SHA:
            raise BundleError("frozen.json gerçek v2 kaydı değil")
        return document
    if expect is None:
        raise BundleError("prova için beklenen belge (--expect) gerekli")
    path = Path(expect)
    if path.resolve() == Path(lock_v2.FROZEN_FILE).resolve():
        raise BundleError("prova gerçek kayda (backtest/v2/frozen.json) bakmaz")
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("mode") != PROVA:
        raise BundleError("prova yalnız sentetik paketle çalışır")
    return document


def load(kind: str, data: Path, expected: dict):
    """Doğrulanmış paket → (evren, varlıklar, seriler, mevduat, özet). Motor çağrılmaz."""
    from src.backtest.bundle import DATA_MANIFEST, check_bundle
    from src.backtest.positions import Series
    from src.config import XU100_SYMBOL
    from src.db.models import Asset, AssetType

    manifest = data / DATA_MANIFEST
    if manifest.is_file():
        mode = json.loads(manifest.read_text(encoding="utf-8")).get("mode")
        if mode != kind:
            raise BundleError(f"paket kipi ({mode}) koşu kipiyle ({kind}) aynı değil")
    if kind == GERCEK:
        from src.backtest.freeze import real_universe

        universe = real_universe()
    else:
        universe = None
    checked = check_bundle(data, expected, universe=universe)
    stocks = [u.symbol for u in checked.universe if u.role == "evren" and u.asset_type == "stock"]
    if kind == GERCEK and len(stocks) != 100:
        raise BundleError(f"gerçek evrende 100 hisse bekleniyordu, {len(stocks)} var (§2.2)")
    if XU100_SYMBOL not in checked.raw:
        raise BundleError("XU100 serisi yok")
    check_finite_prices(checked.raw, [*stocks, XU100_SYMBOL])
    assets = [Asset(id=i, symbol=s, name=s, asset_type=AssetType.stock) for i, s in enumerate(stocks, start=1)]
    series = {s: Series.of(checked.raw[s]) for s in [*stocks, XU100_SYMBOL]}
    return assets, series, checked.rates, checked.sha256


def check_finite_prices(raw: dict, symbols: list[str]) -> None:
    """Motorun okuyacağı serilerde (hisseler ve XU100) açılış, yüksek, düşük ve kapanış sonlu bir
    sayı olmalı; değilse motor çağrılmadan durur (BundleError: attempt aşamasında, deneme sayılmaz).

    Sebep (D4b, kullanıcı kararı 30.12.2026): NaN fiyat canlı koddan çökertir (quality._change ve
    evaluation.measure.walk Decimal NaN karşılaştırması); belge §3.2 pencerede NaN'ı havuz dışı
    sayar, tutma süresinde susar. Gerçek paketi üreten canlı ayrıştırıcı (src/data/stocks.py) NaN
    fiyatlı satırı atar; temiz pakette sonuç, parametre özeti ve parmak izi değişmez. Hacim hiçbir
    kuralda yoktur, denetlenmez."""
    for symbol in symbols:
        for candle in raw[symbol]:
            if not all(value.is_finite() for value in (candle.open, candle.high, candle.low, candle.close)):
                raise BundleError(f"pakette sayı olmayan ya da sonsuz fiyat var: {symbol} {candle.date.isoformat()} "
                                  "(motor çağrılmadı)")


# --- hesap -------------------------------------------------------------------------------


def run_units(kind: str, data: Path, expected: dict, size, out: Path) -> Path:
    from src.backtest.v2 import engine
    from src.backtest.v2.output import write_result

    assets, series, rates, _sha = load(kind, data, expected)
    result = engine.Engine(assets, series, rates, units=size.units, draws=size.draws).run()
    for unit in result.units.values():
        unit.manifest["kip"] = KIP[kind]
        unit.manifest["boyut"] = size.name
    write_result(out / "units", result)
    write_text_lf(out / MARKER, marker_text(kind))
    return out / "units"


def marker_text(kind: str) -> str:
    return BANNER + "\n" if kind == PROVA else "GERCEK - v2 gerçek koşu\n"


def computed_verdict(units: Path, kind: str, size):
    """(verdict.json metni, istatistikler, hükümler, satırlar, günler): CSV'lerden, bir kez."""
    from src.backtest.v2 import verdict
    from src.backtest.v2.report import read_units

    rows, days = read_units(units)
    stats, decisions = verdict.compute(rows, n_boot=size.n_boot)
    document = {"kip": KIP[kind], "boyut": size.name, "random_draws": size.draws, "bootstrap_draws": size.n_boot,
                **verdict.verdict_document(stats, decisions)}
    return verdict.dumps(document), stats, decisions, rows, days


def verdict_text(units: Path, kind: str, size) -> str:
    return computed_verdict(units, kind, size)[0]


def folder_digest(folder: Path) -> str:
    from src.backtest.run import folder_digest as v1_digest

    return v1_digest(folder)


def fingerprint() -> str:
    """Sabit sentetik piyasa + küçük birimler + hüküm: çıktıların özeti. Kural değişirse değişir."""
    from src.backtest.positions import Series
    from src.backtest.v2 import engine, synth_v2, verdict
    from src.backtest.v2.output import write_result
    from src.backtest.v2.report import read_units
    from src.db.models import Asset, AssetType

    universe, raw, rates = synth_v2.market(FINGERPRINT_STOCKS, date(2018, 6, 1), date(2022, 6, 30), tag="parmakizi")
    stocks = [u.symbol for u in universe if u.role == "evren"]
    assets = [Asset(id=i, symbol=s, name=s, asset_type=AssetType.stock) for i, s in enumerate(stocks, start=1)]
    series = {symbol: Series.of(candles) for symbol, candles in raw.items()}
    units = tuple(
        engine.Unit(f"{c}_{p}", c, p, start, end)
        for c in ("K1", "K2", "K3")
        for p, start, end in (("hukum", date(2021, 6, 1), date(2021, 12, 31)),
                              ("tekrar", date(2020, 6, 1), date(2020, 12, 31)))
    )
    from src.backtest.run import offline

    with offline(), tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "units"
        result = engine.Engine(assets, series, rates, units=units, draws=FINGERPRINT_DRAWS).run()
        write_result(root, result)
        rows, _days = read_units(root)
        text = verdict.dumps(verdict.verdict_document(*verdict.compute(rows, n_boot=FINGERPRINT_BOOT)))
        write_text_lf(root / "verdict.json", text)
        return folder_digest(root)


# --- deneme kaydı ve manifest ------------------------------------------------------------


def attempt_record(kind: str, data: Path, expected: dict, pre: dict | None) -> dict:
    _assets, _series, _rates, sha = load(kind, data, expected)
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    run_attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
    record = {
        "kind": kind,
        "run_id": int(run_id) if run_id.isdigit() else None,
        "run_attempt": int(run_attempt) if run_attempt.isdigit() else None,
        "commit": commit(),
        "data_sha256": sha,
        "freeze_run_id": expected.get("freeze_run_id"),
        "params_sha256": parameters_sha(),
        "fingerprint": None,
        "verified": True,
    }
    if pre is not None:
        for key in ("kind", "run_id", "run_attempt", "commit", "data_sha256", "params_sha256"):
            if pre.get(key) != record[key]:
                raise BundleError(f"ön kayıt ile doğrulanan paket uyuşmuyor ({key})")
        record["fingerprint"] = pre.get("fingerprint")
    elif kind == PROVA:
        record["fingerprint"] = fingerprint()
    return record


def run_manifest(units: Path, kind: str, size, attempt: dict | None, data: Path | None) -> dict:
    from src.backtest.run import data_summary
    from src.backtest.v2 import engine, versions
    from src.backtest.v2.bootstrap_v2 import SEED
    from src.config import MEASURE_VERSION

    try:
        freeze_list = subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True,
                                     text=True, check=True).stdout
    except Exception:  # noqa: BLE001
        freeze_list = ""
    return {
        "kip": KIP[kind],
        "boyut": size.name,
        "commit": commit(),
        "measure_version": MEASURE_VERSION,
        "seeds": {"random_prefix": engine.PREFIX, "random_draws": size.draws,
                  "bootstrap_seed": SEED, "bootstrap_draws": size.n_boot},
        "parameters_sha256": parameters_sha(),
        "parameters": parameters(),
        "attempt": attempt,
        "data": data_summary(data),
        "units": {path.parent.name: hashlib.sha256(path.read_bytes()).hexdigest()
                  for path in sorted(units.glob("*/signals.csv"))},
        "python": platform.python_version(),
        "packages": versions.report()["packages"],
        "pip_freeze_sha256": sha256_bytes(freeze_list.encode("utf-8")),
        "run_id": os.environ.get("GITHUB_RUN_ID", ""),
        "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT", ""),
    }


# --- rapor -------------------------------------------------------------------------------


def resolve_hukum(folder: Path) -> Path:
    """İndirilen artifact klasörü: verdict.json doğrudan ya da tek alt klasörde."""
    if (folder / "verdict.json").is_file():
        return folder
    found = sorted(p for p in folder.iterdir() if p.is_dir()) if folder.is_dir() else []
    if len(found) != 1 or not (found[0] / "verdict.json").is_file():
        raise BundleError(f"{folder.as_posix()}: tam bir hüküm klasörü bekleniyordu, {len(found)} var")
    return found[0]


def write_report(hukum: Path, out: Path, *, expected_kind: str, summary: bool) -> str:
    """Hüküm yeniden hesaplanır, kayıtlı verdict.json ile bayt bayt aynı olmalı; report.md yazılır.
    expected_kind: prova, gercek ya da rapor (kaynak gerçek koşu). Dönüş: kip."""
    from src.backtest.v2 import report
    from src.backtest.v2.synth_v2 import SIZES

    stored_bytes = (hukum / "verdict.json").read_bytes()
    stored = json.loads(stored_bytes.decode("utf-8"))
    kind = {v: k for k, v in KIP.items()}.get(stored.get("kip"))
    if kind is None:
        raise BundleError("verdict.json kipi okunamadı")
    if kind != (GERCEK if expected_kind == RAPOR else expected_kind):
        raise BundleError("verdict.json kipi koşu kipiyle aynı değil")
    size = size_of(kind, stored.get("boyut")) if stored.get("boyut") in SIZES else None
    if size is None:
        raise BundleError("verdict.json boyutu okunamadı")
    units = hukum / "units"
    again, stats, decisions, rows, days = computed_verdict(units, kind, size)
    if again.encode("utf-8") != stored_bytes:
        raise BundleError("hüküm CSV'lerden yeniden hesaplanınca kayıtlı verdict.json ile aynı değil")
    text = report.render(stats, decisions, rows, days, banner=BANNER if kind == PROVA else None)
    out.mkdir(parents=True, exist_ok=True)
    write_text_lf(out / "report.md", text)
    write_text_lf(out / MARKER, marker_text(kind))
    if summary and os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write(text)
    return kind


# --- komut satırı ------------------------------------------------------------------------


def _kind_of(args) -> str:
    if args.command == "fingerprint":
        return "parmakizi"
    return getattr(args, "kind", None) or PROVA


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="v2 geriye dönük test koşusu")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prova-data")
    p.add_argument("--size", choices=("tam", "kucuk"), default="tam")
    p.add_argument("--out", required=True)
    p = sub.add_parser("attempt")
    p.add_argument("--kind", choices=(PROVA, GERCEK), default=PROVA)
    p.add_argument("--data", required=True)
    p.add_argument("--expect")
    p.add_argument("--pre")
    p.add_argument("--out", required=True)
    p = sub.add_parser("units")
    p.add_argument("--kind", choices=(PROVA, GERCEK), default=PROVA)
    p.add_argument("--data", required=True)
    p.add_argument("--expect")
    p.add_argument("--size", choices=("tam", "kucuk"))
    p.add_argument("--out", required=True)
    p = sub.add_parser("verdict")
    p.add_argument("--kind", choices=(PROVA, GERCEK), default=PROVA)
    p.add_argument("--size", choices=("tam", "kucuk"))
    p.add_argument("--units", required=True)
    p.add_argument("--attempt")
    p.add_argument("--data")
    p.add_argument("--out", required=True)
    p = sub.add_parser("report")
    p.add_argument("--kind", choices=(PROVA, GERCEK, RAPOR), default=PROVA)
    p.add_argument("--hukum", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--summary", action="store_true")
    sub.add_parser("fingerprint")
    args = parser.parse_args(argv)
    kind = _kind_of(args)

    def body() -> int:
        from src.backtest.run import offline
        from src.backtest.v2 import versions

        say(kind, f"aşama {args.command}: başladı")
        try:
            with offline():
                versions.require()  # hesaptan önce; fark varsa BundleError → DURDU
                code = _dispatch(args, kind)
        except BundleError as exc:  # doğrulama ya da dosya sorunu: mesaj sonuç içermez
            say(kind, f"DURDU (aşama {args.command}): {exc}")
            return 2
        except BaseException as exc:  # noqa: BLE001 - mesaj bilerek yazılmaz
            say(kind, f"DÜŞTÜ (aşama {args.command}): {safety.describe(exc)}")
            return 1
        say(kind, f"aşama {args.command}: bitti")
        return code

    return safety.guarded(body)


def _dispatch(args, kind: str) -> int:
    if args.command == "prova-data":
        from src.backtest.v2.synth_v2 import SIZES, write_prova_bundle

        out = Path(args.out)
        document = write_prova_bundle(out / "bundle", SIZES[args.size])
        write_text_lf(out / "expect.json", json_text(document))
        write_text_lf(out / MARKER, marker_text(PROVA))
        say(PROVA, f"sentetik paket yazıldı ({args.size}), paket özeti {document['bundle_sha256']}")
        return 0
    if args.command == "attempt":
        expected = expected_for(kind, args.expect)
        pre = json.loads(Path(args.pre).read_text(encoding="utf-8")) if args.pre else None
        if kind == GERCEK and pre is None:
            raise BundleError("gerçek deneme kaydı için kilidin ön kaydı (--pre) gerekli")
        record = attempt_record(kind, Path(args.data), expected, pre)
        write_text_lf(Path(args.out) / "attempt.json", json_text(record))
        say(kind, f"paket doğrulandı: paket {record['data_sha256']}, parametre {record['params_sha256']}")
        if record["fingerprint"]:
            say(kind, f"kural parmak izi {record['fingerprint']}")
        return 0
    if args.command == "units":
        size = size_of(kind, args.size)
        run_units(kind, Path(args.data), expected_for(kind, args.expect), size, Path(args.out))
        say(kind, f"birimler yazıldı ({len(size.units)} birim)")
        return 0
    if args.command == "verdict":
        size = size_of(kind, args.size)
        units = Path(args.units)
        out = Path(args.out)
        text = verdict_text(units, kind, size)
        attempt = json.loads(Path(args.attempt).read_text(encoding="utf-8")) if args.attempt else None
        data = Path(args.data) if args.data else None
        manifest = json_text(run_manifest(units, kind, size, attempt, data))
        write_text_lf(out / "verdict.json", text)
        write_text_lf(out / "run_manifest.json", manifest)
        write_text_lf(out / MARKER, marker_text(kind))
        say(kind, "hüküm yazıldı (verdict.json)")
        return 0
    if args.command == "report":
        write_report(resolve_hukum(Path(args.hukum)), Path(args.out), expected_kind=kind, summary=args.summary)
        say(kind, "rapor yazıldı (report.md)")
        return 0
    if args.command == "fingerprint":
        say(kind, f"v2 kural parmak izi {fingerprint()}")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
