"""F3-c donduran testler: canlı taramanın seçim zinciri (filtre → puan → tekrar → sıralama
→ bütçe) bugün ne üretiyorsa onu sabitler. Beklenen değerler taşımadan ÖNCEKİ koddan
alındı; taşıma (F3-c commit 2) bu dosyaya ve beklenen değerlere dokunmaz.

Saat time_machine olmadan sabitlenir: taramanın saati runner.datetime'dan,
closed_candles'ın kendi saati src.data.candles.datetime'dan okunur; ikisi de yamanır.
Yalnız veri kaynağı (runner.collect_prices) ve bellekteki repository taklit edilir.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from decimal import Decimal

from src.config import Settings
from src.data.types import Candle
from src.db.models import AssetType
from src.portfolio.budget import Holding
from src.validation.quality import divergence_issue
from tests.memory_repository import MemoryRepository

WEIGHTS = {
    "trend_up": Decimal("4"),
    "pullback_sma50": Decimal("2"),
    "rsi_oversold": Decimal("2"),
    "rsi_recovery": Decimal("1"),
    "macd_cross_up": Decimal("1"),
    "volume_spike": Decimal("1"),
    "near_52w_low": Decimal("-1"),
}
BIST_AT = "2026-12-22T18:30:00+03:00"  # Salı, seans kapandı
CRYPTO_AT = "2026-12-23T09:00:00+03:00"  # 22.12 kripto mumu kapandı
BIST_DAY = date(2026, 12, 22)


def _freeze(monkeypatch, stamp: str) -> None:
    fixed = datetime.fromisoformat(stamp)

    class _Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)

    monkeypatch.setattr("src.jobs.runner.datetime", _Clock)
    monkeypatch.setattr("src.data.candles.datetime", _Clock)


def _series(
    end: date,
    base: str,
    growth: str,
    *,
    spike: bool = False,
    bars: int = 260,
    jump: str | None = None,
    zero_at: int | None = None,
    source: str = "",
) -> list[Candle]:
    """slow (1.001) → trend + SMA50 geri çekilme; fast (1.003) → yalnız trend;
    fall (0.999) → eşik altı. spike: son gün hacim 5×."""
    price = Decimal(base)
    out: list[Candle] = []
    day = end - timedelta(days=bars - 1)
    index = 0
    while day <= end:
        price = (price * Decimal(growth)).quantize(Decimal("0.0001"))
        close = price
        if jump and day == end:
            close = (price * Decimal(jump)).quantize(Decimal("0.0001"))
        if zero_at is not None and index == zero_at:
            close = Decimal("0")
        volume = Decimal("5000") if spike and day == end else Decimal("1000")
        half = Decimal("0.5") if close > 0 else Decimal("0")
        out.append(
            Candle(date=day, open=close, high=close + half, low=close - half if close > 0 else close,
                   close=close, volume=volume, source=source)
        )
        day += timedelta(days=1)
        index += 1
    return out


class _FreezeRepo(MemoryRepository):
    """Bellek repository'si + engel kaydı, gerçek pozisyon ve okuma hatası."""

    def __init__(self) -> None:
        super().__init__()
        self.holdings: list[Holding] = []
        self.broken: set[int] = set()
        self.reads: dict[int, int] = {}
        self.break_on = 2

    def is_signal_blocked(self, asset_id: int, today: date) -> bool:
        return any(
            issue["asset_id"] == asset_id and issue["excluded_until"] is not None
            and issue["excluded_until"] >= today
            for issue in self.issues
        )

    def exclusion_until(self, asset_id: int, today: date) -> date | None:
        dates = [
            issue["excluded_until"] for issue in self.issues
            if issue["asset_id"] == asset_id and issue["excluded_until"] is not None
            and issue["excluded_until"] >= today
        ]
        return max(dates) if dates else None

    def position_values(self) -> list:
        return list(self.holdings)

    def get_prices(self, asset_id: int) -> list[Candle]:
        # Zincir dışı okumalar önce gelir: _store_prices'ın ölçek kontrolü (1) ve run()'da
        # BIST gecikme kontrolü (2). Hata yalnız zincirin okumasında (break_on) verilir.
        if asset_id in self.broken:
            self.reads[asset_id] = self.reads.get(asset_id, 0) + 1
            if self.reads[asset_id] == self.break_on:
                raise RuntimeError("okuma hatası")
        return super().get_prices(asset_id)


def _settings() -> Settings:
    return Settings(
        database_url="postgresql://yerel/yok",
        telegram_token="token",
        telegram_chat_id="1",
        budget_try=Decimal("50000"),
    )


def _feed(monkeypatch, series: dict, errors: list | None = None, issues: dict | None = None) -> None:
    def collect(_targets):
        return dict(series), list(errors or []), dict(issues or {})

    monkeypatch.setattr("src.jobs.runner.collect_prices", collect)


# --- Senaryolar ------------------------------------------------------------------------


def _bist_world(monkeypatch) -> _FreezeRepo:
    repo = _FreezeRepo()
    repo.weights["stock"] = dict(WEIGHTS)
    repo.weights["commodity"] = dict(WEIGHTS)
    repo.settings["random_seed"] = "dondurma-tohumu"
    end = BIST_DAY
    plan = {
        "AAA.IS": _series(end, "100", "1.001", spike=True),      # 7
        "BBB.IS": _series(end, "50", "1.001"),                   # 6
        "CCC.IS": _series(end, "80", "1.001"),                   # 6, BBB ile eşit
        "DDD.IS": _series(end, "100", "1.003", spike=True),      # 5
        "EEE.IS": _series(end, "30", "1.003", spike=True),       # 5, DDD ile eşit; ilk 5 dışı
        "FFF.IS": _series(end, "20000", "1.001", spike=True),    # 7, pahalı: tam adet çıkmaz
        "GGG.IS": _series(end, "100", "1.003"),                  # 4, eşik altı
        "HHH.IS": _series(end, "100", "0.999"),                  # 1, eşik altı
        "III.IS": _series(end, "100", "1.001", spike=True),      # 7, son 10 günde sinyal var
        "JJJ.IS": _series(end, "100", "1.001", jump="1.12"),     # son gün %12 sıçrama
        "KKK.IS": _series(end, "100", "1.001", spike=True),      # önceki engel sürüyor
        "LLL.IS": _series(end, "100", "1.001", zero_at=100),     # geçersiz fiyat
        "MMM.IS": _series(end, "100", "1.001", bars=200),        # yetersiz geçmiş
        "OOO.IS": _series(end, "100", "1.001", spike=True),      # okuma hatası
        "PPP.IS": _series(end, "100", "1.001", spike=True),      # gerçek pozisyon %25: yoğunlaşma
        "QQQ.IS": _series(date(2026, 12, 18), "100", "1.001"),   # bayat veri
        "XAG_GRAM": _series(end, "30", "1.001", spike=True),     # 7, gümüş hisseyle birlikte sayılır
    }
    assets = {}
    for symbol in [*plan, "NNN.IS"]:
        kind = AssetType.commodity if symbol == "XAG_GRAM" else AssetType.stock
        assets[symbol] = repo.add_asset(symbol=symbol, name=symbol.split(".")[0], asset_type=kind)
    repo.broken.add(assets["OOO.IS"].id)
    repo.create_signal(
        asset_id=assets["III.IS"].id, signal_date=date(2026, 12, 17), price=Decimal("100"),
        total_score=Decimal("7"), triggered_rules=[], indicators_snapshot={},
        suggested_amount_try=Decimal("1000"), suggested_quantity=Decimal("10"),
        suggested_stop_price=Decimal("95"),
    )
    repo.add_quality_issue(
        asset_id=assets["KKK.IS"].id, issue_date=date(2026, 12, 19), issue_type="suspicious_move",
        details={"change_pct": "0.15"}, excluded_until=date(2026, 12, 26),
    )
    repo.holdings = [
        Holding(symbol="PPP.IS", asset_type="stock", market_value=Decimal("6000"), portfolio_pct=Decimal("25")),
    ]
    _feed(
        monkeypatch,
        plan,
        errors=[{"symbol": "NNN.IS", "stage": "fiyat", "message": "Yahoo fiyatı boş döndü"}],
    )
    _freeze(monkeypatch, BIST_AT)
    return repo


def _quiet_world(monkeypatch) -> _FreezeRepo:
    repo = _FreezeRepo()
    repo.weights["stock"] = dict(WEIGHTS)
    repo.settings["random_seed"] = "dondurma-tohumu"
    plan = {
        "GGG.IS": _series(BIST_DAY, "100", "1.003"),
        "HHH.IS": _series(BIST_DAY, "100", "0.999"),
    }
    for symbol in plan:
        repo.add_asset(symbol=symbol, name=symbol.split(".")[0], asset_type=AssetType.stock)
    _feed(monkeypatch, plan)
    _freeze(monkeypatch, BIST_AT)
    return repo


def _crypto_world(monkeypatch) -> _FreezeRepo:
    repo = _FreezeRepo()
    repo.weights["crypto"] = dict(WEIGHTS)
    repo.settings["random_seed"] = "dondurma-tohumu"
    end = BIST_DAY
    plan = {
        "BTC/TRY": _series(end, "3000000", "1.001", spike=True),
        "ETH/TRY": _series(end, "100000", "1.001", spike=True, source="coingecko"),
        "DOT/TRY": _series(end, "200", "1.001", spike=True),
        "ADA/TRY": _series(end, "20", "1.003"),
    }
    assets = {
        symbol: repo.add_asset(symbol=symbol, name=symbol.split("/")[0], asset_type=AssetType.crypto)
        for symbol in plan
    }
    issue = divergence_issue(
        issue_date=end, left_source="binance", right_source="btcturk",
        left_close=Decimal("260"), right_close=Decimal("290"), gap=Decimal("0.103448"),
    )
    _feed(monkeypatch, plan, issues={"DOT/TRY": [issue]})
    _freeze(monkeypatch, CRYPTO_AT)
    del assets
    return repo


# --- Yakalama --------------------------------------------------------------------------


def _norm(text: str) -> str:
    return re.sub(r"\| \d+ sn", "| <süre> sn", text)


def _capture(repo: _FreezeRepo, stats, records) -> dict:
    by_id = {asset.id: asset.symbol for asset in repo.assets}
    return {
        "scanned": stats.scanned,
        "created": stats.created,
        "deferred": stats.deferred,
        "created_signal_ids": list(stats.created_signal_ids),
        "skipped_short": list(stats.skipped_short),
        "warnings": [dict(item) for item in stats.warnings],
        "errors": [dict(item) for item in stats.errors],
        "messages": [(item.label, item.signal_id, _norm(item.text)) for item in stats.outgoing],
        "signals": [
            (
                signal.id, by_id[signal.asset_id], signal.signal_date.isoformat(), str(signal.price),
                str(signal.total_score), [(rule["rule"], rule["weight"]) for rule in signal.triggered_rules],
                str(signal.suggested_amount_try), str(signal.suggested_quantity),
                str(signal.suggested_stop_price),
                signal.indicators_snapshot.get("close"), signal.indicators_snapshot.get("atr"),
            )
            for signal in repo.signals
        ],
        "decisions": [(decision.signal_id, decision.status) for decision in repo.decisions],
        "issues": [
            (
                by_id[issue["asset_id"]], issue["issue_date"].isoformat(), issue["issue_type"],
                {key: str(value) for key, value in issue["details"].items()},
                issue["excluded_until"].isoformat() if issue["excluded_until"] else None,
            )
            for issue in repo.issues
        ],
        "random": [
            (
                row.book, by_id[row.state.asset_id], row.state.asset_type, str(row.state.quantity),
                str(row.state.stop_price), row.state.signal_date.isoformat(), row.state.status,
            )
            for row in repo.paper
        ],
        "logs": [
            (record.name, record.levelname, record.getMessage())
            for record in records
            if record.name.startswith("src.")
        ],
    }


def _run_scan(repo, title: str, types: list[str], caplog) -> dict:
    from src.jobs.runner import _scan

    caplog.clear()
    with caplog.at_level(logging.INFO):
        stats = _scan(repo, _settings(), title, types)
    return _capture(repo, stats, caplog.records)


# --- Beklenen değerler (ESKİ koddan, F3-c commit 1) -------------------------------------

EXPECTED_BIST = {'scanned': 18,
 'created': 4,
 'deferred': False,
 'created_signal_ids': [2, 3, 4, 5],
 'skipped_short': ['MMM.IS'],
 'warnings': [{'symbol': 'JJJ',
               'message': 'kapanış %12,1120 değişti, 29.12.2026 tarihine kadar sinyal yok'},
              {'symbol': 'KKK', 'message': '26.12.2026 tarihine kadar sinyal yok'},
              {'symbol': 'LLL', 'message': 'fiyat sıfır, boş veya negatif'},
              {'symbol': 'QQQ', 'message': 'son veri 2026-12-18, beklenen 2026-12-22, atlandı'}],
 'errors': [{'symbol': 'NNN.IS', 'stage': 'fiyat', 'message': 'Yahoo fiyatı boş döndü'},
            {'symbol': 'OOO.IS', 'stage': 'puan', 'message': 'okuma hatası'}],
 'messages': [('tarama',
               None,
               '📊 Günlük Tarama (BIST) | 22.12.2026 18:30\n'
               'Bütçe: 50.000 TL\n'
               'Sinyal: 4\n'
               'Kısa geçmiş nedeniyle atlanan: 1\n'
               '⚠️ Yatırım tavsiyesi değildir.\n'
               '\n'
               '🔎 Veri uyarıları\n'
               '- JJJ: kapanış %12,1120 değişti, 29.12.2026 tarihine kadar sinyal yok\n'
               '- KKK: 26.12.2026 tarihine kadar sinyal yok\n'
               '- LLL: fiyat sıfır, boş veya negatif\n'
               '- QQQ: son veri 2026-12-18, beklenen 2026-12-22, atlandı\n'
               '\n'
               '⚠️ Hatalar\n'
               '- NNN.IS: Yahoo fiyatı boş döndü\n'
               '- OOO.IS: okuma hatası\n'
               '✅ 18 varlık tarandı | 4 veri uyarısı | 2 hata | <süre> sn\n'
               'Bütçe artık sınıflara bölünüyor: hisse 30.000 / kripto 12.500 / gümüş 7.500 TL'),
              ('sinyal',
               2,
               '#2 Gümüş | Puan 7\n'
               'Fiyat: 38,90 TL | Öneri: 192,7857 gram (7.499,99 TL)\n'
               'Stop: 36,90 TL\n'
               "Sebep: Yükselen trend, SMA50'ye geri çekilme, Hacim artışı"),
              ('sinyal',
               3,
               '#3 AAA | Puan 7\n'
               'Fiyat: 129,68 TL | Öneri: 49 lot (6.354,10 TL)\n'
               'Stop: 127,68 TL\n'
               "Sebep: Yükselen trend, SMA50'ye geri çekilme, Hacim artışı"),
              ('sinyal',
               4,
               '#4 BBB | Puan 6\n'
               'Fiyat: 64,84 TL | Öneri: 85 lot (5.511,27 TL)\n'
               'Stop: 62,84 TL\n'
               "Sebep: Yükselen trend, SMA50'ye geri çekilme"),
              ('sinyal',
               5,
               '#5 CCC | Puan 6\n'
               'Fiyat: 103,74 TL | Öneri: 53 lot (5.498,28 TL)\n'
               'Stop: 101,74 TL\n'
               "Sebep: Yükselen trend, SMA50'ye geri çekilme")],
 'signals': [(1, 'III.IS', '2026-12-17', '100', '7', [], '1000', '10', '95', None, None),
             (2,
              'XAG_GRAM',
              '2026-12-22',
              '38.90330000',
              '7.00',
              [('trend_up', 4.0), ('pullback_sma50', 2.0), ('volume_spike', 1.0)],
              '7499.99',
              '192.78570198',
              '36.90330000',
              38.9033,
              1.0),
             (3,
              'AAA.IS',
              '2026-12-22',
              '129.67560000',
              '7.00',
              [('trend_up', 4.0), ('pullback_sma50', 2.0), ('volume_spike', 1.0)],
              '6354.10',
              '49.00000000',
              '127.67560000',
              129.6756,
              1.0),
             (4,
              'BBB.IS',
              '2026-12-22',
              '64.83850000',
              '6.00',
              [('trend_up', 4.0), ('pullback_sma50', 2.0)],
              '5511.27',
              '85.00000000',
              '62.83850000',
              64.8385,
              1.0),
             (5,
              'CCC.IS',
              '2026-12-22',
              '103.74120000',
              '6.00',
              [('trend_up', 4.0), ('pullback_sma50', 2.0)],
              '5498.28',
              '53.00000000',
              '101.74120000',
              103.7412,
              1.0)],
 'decisions': [(2, 'pending'), (3, 'pending'), (4, 'pending'), (5, 'pending')],
 'issues': [('KKK.IS', '2026-12-19', 'suspicious_move', {'change_pct': '0.15'}, '2026-12-26'),
            ('JJJ.IS',
             '2026-12-22',
             'suspicious_move',
             {'previous_close': '129.5461',
              'close': '145.2367',
              'change_pct': '12.11198175784527670072661390'},
             '2026-12-29'),
            ('LLL.IS', '2026-07-16', 'invalid_price', {'date': '2026-07-16'}, '2026-12-22'),
            ('QQQ.IS',
             '2026-12-18',
             'stale_date',
             {'last': '2026-12-18', 'expected': '2026-12-22'},
             '2026-12-22')],
 'random': [('random',
             'XAG_GRAM',
             'commodity',
             '192.78570198',
             '36.9032999999999996',
             '2026-12-22',
             'waiting_entry'),
            ('random',
             'DDD.IS',
             'stock',
             '36',
             '215.6382855181012744',
             '2026-12-22',
             'waiting_entry'),
            ('random',
             'GGG.IS',
             'stock',
             '36',
             '215.6382855181012744',
             '2026-12-22',
             'waiting_entry'),
            ('random',
             'III.IS',
             'stock',
             '61',
             '127.6755999999999956',
             '2026-12-22',
             'waiting_entry')],
 'logs': [('src.jobs.runner', 'INFO', 'GGG.IS puan 4, eşik altında'),
          ('src.jobs.runner', 'INFO', 'HHH.IS puan 1, eşik altında'),
          ('src.jobs.runner', 'INFO', 'III.IS atlandı: son 10 günde sinyal var'),
          ('src.validation.quality',
           'INFO',
           'Şüpheli sıçrama stock 2026-12-22: 129.5461 -> 145.2367, değişim '
           '12.11198175784527670072661390%, sınır 10.00%'),
          ('src.jobs.runner',
           'INFO',
           'JJJ.IS sinyal dışı: kapanış %12,1120 değişti, 29.12.2026 tarihine kadar sinyal yok'),
          ('src.jobs.runner', 'INFO', 'KKK.IS sinyal dışı: 26.12.2026 tarihine kadar sinyal yok'),
          ('src.jobs.runner', 'INFO', 'LLL.IS sinyal dışı: fiyat sıfır, boş veya negatif'),
          ('src.jobs.runner', 'WARNING', 'MMM.IS atlandı: 200 gün veri var, en az 250 gerekli'),
          ('src.jobs.runner', 'ERROR', 'OOO.IS puanlanamadı'),
          ('src.jobs.runner',
           'INFO',
           'QQQ.IS sinyal dışı: son veri 2026-12-18, beklenen 2026-12-22, atlandı'),
          ('src.jobs.runner', 'INFO', 'FFF.IS için tam adet çıkmadı, sinyal yazılmadı'),
          ('src.jobs.runner',
           'INFO',
           'BIST tarama bitti: incelenen 18, sinyal 4, uyarı 4, hata 2')]}

EXPECTED_QUIET = {'scanned': 2,
 'created': 0,
 'deferred': False,
 'created_signal_ids': [],
 'skipped_short': [],
 'warnings': [],
 'errors': [],
 'messages': [('tarama',
               None,
               '📊 Günlük Tarama (BIST) | 22.12.2026 18:30\n'
               'Bütçe: 50.000 TL\n'
               'Sinyal: 0\n'
               'Bugün kriterlere uyan fırsat yok.\n'
               '⚠️ Yatırım tavsiyesi değildir.\n'
               '✅ 2 varlık tarandı | 0 veri uyarısı | 0 hata | <süre> sn\n'
               'Bütçe artık sınıflara bölünüyor: hisse 30.000 / kripto 12.500 / gümüş 7.500 TL')],
 'signals': [],
 'decisions': [],
 'issues': [],
 'random': [],
 'logs': [('src.jobs.runner', 'INFO', 'GGG.IS puan 4, eşik altında'),
          ('src.jobs.runner', 'INFO', 'HHH.IS puan 1, eşik altında'),
          ('src.jobs.runner', 'INFO', 'BIST tarama bitti: incelenen 2, sinyal 0, uyarı 0, hata 0')]}

EXPECTED_CRYPTO = {'scanned': 4,
 'created': 2,
 'deferred': False,
 'created_signal_ids': [1, 2],
 'skipped_short': [],
 'warnings': [{'symbol': 'DOT', 'message': 'binance ve btcturk kapanışı %10,34 ayrıştı, atlandı'}],
 'errors': [],
 'messages': [('tarama',
               None,
               '📊 Günlük Tarama (Kripto) | 23.12.2026 09:00\n'
               'Bütçe: 50.000 TL\n'
               'Sinyal: 2\n'
               '⚠️ Yatırım tavsiyesi değildir.\n'
               '\n'
               '🔎 Veri uyarıları\n'
               '- DOT: binance ve btcturk kapanışı %10,34 ayrıştı, atlandı\n'
               '✅ 4 varlık tarandı | 1 veri uyarısı | 0 hata | <süre> sn\n'
               'Bütçe artık sınıflara bölünüyor: hisse 30.000 / kripto 12.500 / gümüş 7.500 TL'),
              ('sinyal',
               1,
               '#1 BTC | Puan 7\n'
               'Fiyat: 3.890.284,83 TL | Öneri: 0,00173014 BTC (6.730,73 TL)\n'
               'Stop: 3.882.610,68 TL\n'
               "Sebep: Yükselen trend, SMA50'ye geri çekilme, Hacim artışı"),
              ('sinyal',
               2,
               '#2 ETH | Puan 6\n'
               'Fiyat: 129.676,16 TL | Öneri: 0,04448951 ETH (5.769,22 TL)\n'
               'Stop: 119.302,07 TL\n'
               "Sebep: Yükselen trend, SMA50'ye geri çekilme\n"
               'Düşük güvenli veri')],
 'signals': [(1,
              'BTC/TRY',
              '2026-12-22',
              '3890284.82630000',
              '7.00',
              [('trend_up', 4.0), ('pullback_sma50', 2.0), ('volume_spike', 1.0)],
              '6730.73',
              '0.00173014',
              '3882610.68070944',
              3890284.8263,
              3837.0728),
             (2,
              'ETH/TRY',
              '2026-12-22',
              '129676.16110000',
              '6.00',
              [('trend_up', 4.0), ('pullback_sma50', 2.0)],
              '5769.22',
              '0.04448951',
              '119302.06821200',
              129676.1611,
              128.3858)],
 'decisions': [(1, 'pending'), (2, 'pending')],
 'issues': [('DOT/TRY',
             '2026-12-22',
             'price_divergence',
             {'left_source': 'binance',
              'right_source': 'btcturk',
              'left_close': '260',
              'right_close': '290',
              'gap_pct': '10.344800'},
             None)],
 'random': [('random',
             'ADA/TRY',
             'crypto',
             '143.42099224',
             '41.5780000000000016',
             '2026-12-22',
             'waiting_entry'),
            ('random',
             'BTC/TRY',
             'crypto',
             '0.00160656',
             '3882610.680709442912',
             '2026-12-22',
             'waiting_entry')],
 'logs': [('src.jobs.runner', 'INFO', 'ETH/TRY hacim verisi yok, volume_spike atlandı'),
          ('src.analysis.scoring', 'INFO', 'Hacim verisi yok, volume_spike atlandı'),
          ('src.jobs.runner',
           'INFO',
           'DOT/TRY sinyal dışı: binance ve btcturk kapanışı %10,34 ayrıştı, atlandı'),
          ('src.jobs.runner', 'INFO', 'ADA/TRY puan 4, eşik altında'),
          ('src.jobs.runner',
           'INFO',
           'Kripto tarama bitti: incelenen 4, sinyal 2, uyarı 1, hata 0')]}

EXPECTED_RUN = {'status': 'partial',
 'finished': {'status': 'partial',
              'assets_scanned': 18,
              'signals_created': 4,
              'errors': [{'symbol': 'NNN.IS',
                          'stage': 'fiyat',
                          'message': 'Yahoo fiyatı boş döndü'},
                         {'symbol': 'OOO.IS', 'stage': 'puan', 'message': 'okuma hatası'}],
              'notes': ['stop kontrolü: yamalı', 'USD/TRY kontrol: yamalı']},
 'sent_labels': ['tarama', 'sinyal', 'sinyal', 'sinyal', 'sinyal']}


# --- Testler ----------------------------------------------------------------------------


def test_bist_day_selection_is_frozen(monkeypatch, caplog) -> None:
    repo = _bist_world(monkeypatch)
    assert _run_scan(repo, "BIST", ["stock", "commodity"], caplog) == EXPECTED_BIST


def test_day_without_signals_is_frozen(monkeypatch, caplog) -> None:
    repo = _quiet_world(monkeypatch)
    assert _run_scan(repo, "BIST", ["stock", "commodity"], caplog) == EXPECTED_QUIET


def test_crypto_day_selection_is_frozen(monkeypatch, caplog) -> None:
    repo = _crypto_world(monkeypatch)
    assert _run_scan(repo, "Kripto", ["crypto"], caplog) == EXPECTED_CRYPTO


class _RunRepo(_FreezeRepo):
    def __init__(self) -> None:
        super().__init__()
        self.finished: list[dict] = []

    def alembic_revision(self) -> str | None:
        from src.db.schema_guard import code_revision

        return code_revision()

    def claim_slot(self, slot: str) -> bool:
        return True

    def set_slot_status(self, slot: str, status: str) -> None: ...

    def start_run(self, run_type: str):
        from types import SimpleNamespace

        return SimpleNamespace(id=1, run_type=run_type)

    def finish_run(self, run, **kwargs) -> None:
        self.finished.append(dict(kwargs))


class _FakeSession:
    def get(self, _model, run_id):
        from types import SimpleNamespace

        return SimpleNamespace(id=run_id, run_type="bist")

    def commit(self) -> None: ...
    def rollback(self) -> None: ...
    def close(self) -> None: ...


def test_bist_run_log_record_is_frozen(monkeypatch) -> None:
    """run_logs kaydı: durum, sayaçlar, hatalar. Tarama dışı aşamalar sabit yamalı."""
    import src.jobs.runner as runner

    base = _bist_world(monkeypatch)
    repo = _RunRepo()
    repo.__dict__.update({key: value for key, value in base.__dict__.items() if key != "finished"})
    repo.finished = []
    repo.break_on = 3  # run() slotlu BIST: gecikme kontrolü bir okuma daha yapar
    sent: list = []
    monkeypatch.setattr(runner, "get_session_factory", lambda: _FakeSession)
    monkeypatch.setattr(runner, "Repository", lambda _session: repo)
    monkeypatch.setattr(runner, "get_settings", _settings)
    monkeypatch.setattr(runner, "setup_logging", lambda: None)
    for name in ("seed_assets", "seed_rule_weights", "seed_settings"):
        monkeypatch.setattr(runner, name, lambda _repo: None)
    monkeypatch.setattr(runner, "refresh_deposit", lambda _repo, _today: None)
    monkeypatch.setattr(runner, "sync_shadow", lambda *_a: None)
    monkeypatch.setattr(runner, "sync_random", lambda *_a: None)
    monkeypatch.setattr(runner, "attach_tracking", lambda *_a: None)
    monkeypatch.setattr(runner, "attach_stop_alerts", lambda *_a: ("stop kontrolü: yamalı", None))
    monkeypatch.setattr(runner, "attach_fx_check", lambda *_a: ("USD/TRY kontrol: yamalı", None, None))

    def send(_token, _chat, items, *, sent=None):
        for item in items:
            sent_items.append(item)
            if sent is not None:
                sent.append(item)
        return [], []

    sent_items = sent
    monkeypatch.setattr(runner, "send_outgoing", send)
    monkeypatch.setattr(runner, "ping_mode", lambda *_a: None)

    status = runner.run("bist", slot="bist 2026-12-22 18:30")

    finished = repo.finished[-1]
    record = {
        "status": status,
        "finished": {
            "status": finished["status"],
            "assets_scanned": finished["assets_scanned"],
            "signals_created": finished["signals_created"],
            "errors": [dict(item) for item in finished["errors"]],
            "notes": list(finished["notes"] or []),
        },
        "sent_labels": [item.label for item in sent],
    }
    assert record == EXPECTED_RUN
