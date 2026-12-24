"""Donmuş veri paketi: biçim, okuma ve doğrulama (F3-e).

Paket klasörü:
  series/<dosya>.csv   date,open,high,low,close,volume,source (ham seri; gram gümüş okurken kurulur)
  deposit.csv          date,rate (EVDS mevduat, haftalık)
  quality.csv          varlık başına kalite özeti (probe.inspect_series; getiri yok)
  data_manifest.json   deterministik: kip, kesim, evren, dosya özetleri (sha256)
  freeze_run.json      deterministik DEĞİL (indirme zamanı, commit); özete girmez

Bayt kuralı: UTF-8, satır sonu LF, ondalık format(x, "f"), tarih ISO. Aynı veri her
platformda aynı baytları verir. Paket özeti = data_manifest.json'un sha256'sı.

Doğrulama (verify_bundle) motoru ÇAĞIRMADAN önce yapılır; uyuşmazlık ya da eksikte
BundleError ile durulur.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from src.config import SILVER_FUTURES_SYMBOL, SILVER_SYMBOL, USDTRY_SYMBOL
from src.data.commodities import silver_gram_candles
from src.data.types import Candle
from src.db.models import Asset, AssetType

# Motor ve ölçüm burada içe aktarılmaz (freeze.py bu modülü kullanır, hesap koduna dokunmaz);
# verify_bundle onları kendi içinde yükler.

SERIES_COLUMNS = ("date", "open", "high", "low", "close", "volume", "source")
DEPOSIT_COLUMNS = ("date", "rate")
DATA_MANIFEST = "data_manifest.json"
RUN_INFO = "freeze_run.json"
UNHASHED = frozenset({DATA_MANIFEST, RUN_INFO})


class BundleError(RuntimeError):
    """Donmuş veri eksik ya da beklenenle uyuşmuyor: hesap başlamadan durulur."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def write_text_lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def json_text(document: object) -> str:
    return json.dumps(document, sort_keys=True, ensure_ascii=False, indent=2) + "\n"


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def csv_text(columns: tuple[str, ...], rows: list[tuple]) -> str:
    handle = io.StringIO(newline="")
    writer = csv.writer(handle, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_cell(value) for value in row])
    return handle.getvalue()


def series_file(symbol: str) -> str:
    """Sembol → dosya adı (Windows'ta da geçerli)."""
    return "series/" + symbol.replace("/", "-").replace("=", "_").replace("^", "_") + ".csv"


def series_text(candles: list[Candle]) -> str:
    ordered = sorted(candles, key=lambda c: c.date)
    return csv_text(
        SERIES_COLUMNS,
        [(c.date, c.open, c.high, c.low, c.close, c.volume, c.source) for c in ordered],
    )


def deposit_text(observations: list[tuple[date, Decimal]]) -> str:
    return csv_text(DEPOSIT_COLUMNS, sorted(observations))


@dataclass(frozen=True)
class UniverseEntry:
    symbol: str
    asset_type: str
    role: str  # "evren" | "girdi"


def raw_symbols(universe: list[UniverseEntry]) -> list[str]:
    """Pakette dosyası olan ham semboller: gram gümüş yerine SI=F ve USDTRY=X."""
    symbols = []
    for item in universe:
        if item.symbol == SILVER_SYMBOL:
            continue
        symbols.append(item.symbol)
    for needed in (SILVER_FUTURES_SYMBOL, USDTRY_SYMBOL):
        if any(item.symbol == SILVER_SYMBOL for item in universe) and needed not in symbols:
            symbols.append(needed)
    return sorted(set(symbols))


def write_bundle(
    out: Path,
    *,
    mode: str,
    cutoff: date,
    universe: list[UniverseEntry],
    series: dict[str, list[Candle]],
    deposit: list[tuple[date, Decimal]],
    quality: str,
    deposit_label: str,
) -> dict:
    """Paketi yazar; data_manifest belgesini döner. Aynı girdi → aynı baytlar."""
    files: dict[str, str] = {}
    for symbol in raw_symbols(universe):
        name = series_file(symbol)
        text = series_text(series[symbol])
        write_text_lf(out / name, text)
        files[name] = sha256_bytes(text.encode("utf-8"))
    for name, text in (("deposit.csv", deposit_text(deposit)), ("quality.csv", quality)):
        write_text_lf(out / name, text)
        files[name] = sha256_bytes(text.encode("utf-8"))
    manifest = {
        "kind": "F3-e donmuş veri",
        "mode": mode,
        "cutoff": cutoff.isoformat(),
        "deposit_series": deposit_label,
        "universe": [[u.symbol, u.asset_type, u.role] for u in universe],
        "files": dict(sorted(files.items())),
    }
    write_text_lf(out / DATA_MANIFEST, json_text(manifest))
    return manifest


def bundle_sha(folder: Path) -> str:
    return sha256_file(folder / DATA_MANIFEST)


def expected_document(folder: Path, extra: dict | None = None) -> dict:
    """frozen.json / prova_frozen.json içeriği: paket özeti ve dosya özetleri."""
    manifest = json.loads((folder / DATA_MANIFEST).read_text(encoding="utf-8"))
    return {
        **(extra or {}),
        "mode": manifest["mode"],
        "cutoff": manifest["cutoff"],
        "bundle_sha256": bundle_sha(folder),
        "files": manifest["files"],
    }


# --- okuma ve doğrulama ------------------------------------------------------------------


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def read_series(path: Path) -> list[Candle]:
    return [
        Candle(
            date=date.fromisoformat(row["date"]), open=Decimal(row["open"]), high=Decimal(row["high"]),
            low=Decimal(row["low"]), close=Decimal(row["close"]), volume=Decimal(row["volume"]),
            source=row["source"],
        )
        for row in _read_csv(path)
    ]


def read_deposit(path: Path) -> list[tuple[date, Decimal]]:
    return [(date.fromisoformat(row["date"]), Decimal(row["rate"])) for row in _read_csv(path)]


@dataclass
class Bundle:
    manifest: dict
    universe: list[UniverseEntry]
    assets: list[Asset]
    data: object  # src.backtest.engine.MarketData
    sha256: str


def _assets(universe: list[UniverseEntry]) -> list[Asset]:
    assets = []
    for index, item in enumerate((u for u in universe if u.role == "evren"), start=1):
        assets.append(Asset(id=index, symbol=item.symbol, name=item.symbol, asset_type=AssetType(item.asset_type)))
    return assets


@dataclass(frozen=True)
class _Dates:
    dates: list[date]


@dataclass(frozen=True)
class DateView:
    """Yalnız tarihler (horizon_check için; fiyat ve getiri yok)."""

    series: dict[str, _Dates]
    rates: list[tuple[date, Decimal]]


@dataclass
class Checked:
    manifest: dict
    universe: list[UniverseEntry]
    raw: dict[str, list[Candle]]
    gram: list[Candle] | None
    rates: list[tuple[date, Decimal]]
    sha256: str


def check_bundle(
    folder: Path,
    expected: dict,
    *,
    universe: list[UniverseEntry] | None = None,
    horizon_check=None,
) -> Checked:
    """Özetler, dosya listesi, evren, kesim ve kapsam. Uyuşmazlıkta BundleError.

    expected: frozen.json (gerçek) ya da prova_frozen.json (prova) belgesi.
    universe: beklenen evren (gerçekte assets.csv'den); verilmezse yalnız paketteki.
    horizon_check(view: DateView, cutoff) -> list[str]: son karar gününün ufku tamam mı.
    Motor ve ölçüm kodu kullanılmaz.
    """
    manifest_path = folder / DATA_MANIFEST
    if not manifest_path.is_file():
        raise BundleError("donmuş veri yok: data_manifest.json bulunamadı")
    actual_sha = sha256_file(manifest_path)
    if actual_sha != expected.get("bundle_sha256"):
        raise BundleError("paket özeti beklenenle uyuşmuyor (data_manifest.json sha256)")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("mode") != expected.get("mode"):
        raise BundleError(f"paket kipi beklenenden farklı: {manifest.get('mode')} / {expected.get('mode')}")
    if manifest.get("cutoff") != expected.get("cutoff"):
        raise BundleError("kesim tarihi beklenenden farklı")
    files = manifest.get("files") or {}
    if files != expected.get("files"):
        raise BundleError("dosya özetleri listesi beklenenden farklı")
    present = {
        path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()
    } - UNHASHED
    if present != set(files):
        missing = sorted(set(files) - present)
        extra = sorted(present - set(files))
        raise BundleError(f"dosya listesi uyuşmuyor (eksik {len(missing)}, fazla {len(extra)}): {missing[:5]} {extra[:5]}")
    for name, digest in sorted(files.items()):
        if sha256_file(folder / name) != digest:
            raise BundleError(f"dosya özeti uyuşmuyor: {name}")
    entries = [UniverseEntry(*row) for row in manifest["universe"]]
    if universe is not None and [(u.symbol, u.asset_type, u.role) for u in universe] != [
        (u.symbol, u.asset_type, u.role) for u in entries
    ]:
        raise BundleError("paketteki evren bugünkü evrenle (data/assets.csv) aynı değil")
    for symbol in raw_symbols(entries):
        if series_file(symbol) not in files:
            raise BundleError(f"seri eksik: {symbol}")
    if "deposit.csv" not in files:
        raise BundleError("mevduat dosyası eksik")
    cutoff = date.fromisoformat(manifest["cutoff"])
    raw: dict[str, list[Candle]] = {}
    for symbol in raw_symbols(entries):
        candles = read_series(folder / series_file(symbol))
        if not candles:
            raise BundleError(f"seri boş: {symbol}")
        dates = [c.date for c in candles]
        if len(set(dates)) != len(dates) or dates != sorted(dates):
            raise BundleError(f"seri bozuk (sıra ya da tekrar): {symbol}")
        if dates[-1] > cutoff:
            raise BundleError(f"seride kesimden sonraki mum var: {symbol}")
        raw[symbol] = candles
    rates = sorted(read_deposit(folder / "deposit.csv"))
    if not rates:
        raise BundleError("mevduat serisi boş")
    if rates[-1][0] > cutoff:
        raise BundleError("mevduatta kesimden sonraki gözlem var")
    gram = None
    if any(u.symbol == SILVER_SYMBOL for u in entries):
        gram = silver_gram_candles(raw[SILVER_FUTURES_SYMBOL], raw[USDTRY_SYMBOL])
        if not gram:
            raise BundleError("gram gümüş kurulamadı (SI=F ve USDTRY=X ortak gün yok)")
    if horizon_check is not None:
        view = {symbol: _Dates([c.date for c in candles]) for symbol, candles in raw.items()}
        if gram is not None:
            view[SILVER_SYMBOL] = _Dates([c.date for c in gram])
        problems = horizon_check(DateView(view, rates), cutoff)
        if problems:
            raise BundleError("ufuk kesim içinde tamamlanmıyor: " + "; ".join(problems))
    return Checked(manifest=manifest, universe=entries, raw=raw, gram=gram, rates=rates, sha256=actual_sha)


def verify_bundle(
    folder: Path,
    expected: dict,
    *,
    universe: list[UniverseEntry] | None = None,
    horizon_check=None,
) -> Bundle:
    """check_bundle + motorun okuyacağı MarketData."""
    from src.backtest.engine import MarketData
    from src.backtest.positions import Series

    checked = check_bundle(folder, expected, universe=universe, horizon_check=horizon_check)
    series = {symbol: Series.of(candles) for symbol, candles in checked.raw.items()}
    if checked.gram is not None:
        series[SILVER_SYMBOL] = Series.of(checked.gram)
    data = MarketData(series=series, rates=checked.rates)
    return Bundle(manifest=checked.manifest, universe=checked.universe, assets=_assets(checked.universe),
                  data=data, sha256=checked.sha256)
