"""Düzeltilmemiş bölünme (kırılma) engeli. ROADMAP "bölünme dilimi" (test/bolunme).

Hissede ardışık kapanış |değişim| > STOCK_BREAK_LIMIT (%20, geçici) olan EN YENİ kırılma,
kırılma mumu dahil son BREAK_EXCLUSION_BARS (252) mumun içindeyse varlık engellidir:
puanlanmaz, rastgele havuza girmez. Sayım mumla yapılır (takvim değil); tahmini bitiş
yalnız mesaj içindir ve hesaplanamazsa tarama düşmez. Kayıt excluded_until=NULL ile
yazılır; engeli her gün inspect_candles üretir. Puan, eşik, stop, bütçe ve ölçüm değişmez.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from src.config import DEFAULT_RULE_WEIGHTS, TIMEZONE, Settings
from src.data.types import Candle
from src.db.models import AssetType
from src.jobs.selection import DayInputs, select_day
from src.portfolio.shadow import PaperState
from src.validation.quality import describe, inspect_candles
from tests.memory_repository import MemoryRepository

END = date(2026, 12, 28)  # pazartesi, seans günü
NOW = datetime.combine(END, time(19, 0), tzinfo=TIMEZONE)
CVKMD = Decimal("38.10") / Decimal("100")  # -%61,9


def _bars(
    total: int,
    steps: dict[int, Decimal] | None = None,
    *,
    end: date = END,
    gap_days: int = 1,
    drift: Decimal = Decimal("1"),
) -> list[Candle]:
    """total mum, son mum `end`. steps: {k: çarpan}; k = kırılma mumu dahil sondan sayı.

    Kırılma mumundan önceki kapanış tam 100 × (önceki çarpanlar) olur; küçük salınım ±%0,4."""
    steps = steps or {}
    candles: list[Candle] = []
    level = Decimal("100")
    for j in range(total):
        k = total - j
        if k in steps:
            level = level * steps[k]
        quiet = k in steps or (k - 1) in steps  # kırılma mumu ve bir öncesi salınımsız
        wiggle = Decimal("1") if quiet else Decimal("1") + Decimal("0.004") * (1 if j % 2 else -1)
        level = level * drift
        close = (level * wiggle).quantize(Decimal("0.0001"))
        candles.append(
            Candle(
                date=end - timedelta(days=(total - 1 - j) * gap_days),
                open=close,
                high=close * Decimal("1.005"),
                low=close * Decimal("0.995"),
                close=close,
                volume=Decimal("1000"),
            )
        )
    return candles


def _breaks(candles: list[Candle], asset_type: str = "stock", now: datetime = NOW) -> list:
    return [i for i in inspect_candles(candles, asset_type=asset_type, now=now) if i.issue_type == "price_break"]


def _types(candles: list[Candle], asset_type: str = "stock") -> list[str]:
    return [i.issue_type for i in inspect_candles(candles, asset_type=asset_type, now=NOW)]


# --- inspect_candles: mumla sayım ------------------------------------------------------


def test_break_blocks_while_inside_the_last_252_bars() -> None:
    for k in (7, 100, 252):
        candles = _bars(400, {k: CVKMD})
        found = _breaks(candles)
        assert len(found) == 1, k
        assert found[0].issue_date == candles[-k].date
        assert found[0].excluded_until is None
    assert _breaks(_bars(400, {253: CVKMD})) == []


def test_bar_count_ignores_the_calendar() -> None:
    """Mumlar iki günde bir (hafta sonu, tatil, eksik gün fark etmez): sayım yine 252 mum."""
    assert len(_breaks(_bars(400, {252: CVKMD}, gap_days=2))) == 1
    assert _breaks(_bars(400, {253: CVKMD}, gap_days=2)) == []


def test_estimated_end_is_written_as_an_estimate() -> None:
    found = _breaks(_bars(400, {100: CVKMD}))[0]
    assert found.details["tahmini_bitis"]
    date.fromisoformat(found.details["tahmini_bitis"])
    text = describe(found)
    assert "kapanış %-61,9 değişti (olası bölünme/bedelsiz ya da veri hatası)" in text
    assert "252 mum boyunca sinyal yok, tahmini bitiş ~" in text


def test_estimate_failure_does_not_break_the_scan(monkeypatch) -> None:
    """Takvim tarihi hesaplayamazsa (ör. tatil listesi biter) kayıt tarihsiz yazılır."""

    def boom(*_args, **_kwargs):
        raise RuntimeError("takvim yok")

    monkeypatch.setattr("src.validation.quality.add_sessions", boom)
    found = _breaks(_bars(400, {100: CVKMD}))
    assert len(found) == 1
    assert found[0].details["tahmini_bitis"] is None
    assert "tahmini bitiş hesaplanamadı" in describe(found[0])


def test_only_the_newest_break_gives_one_record() -> None:
    candles = _bars(500, {400: CVKMD, 200: Decimal("0.5"), 50: Decimal("2")})
    found = _breaks(candles)
    assert [item.issue_date for item in found] == [candles[-50].date]


def test_upward_break_blocks_too() -> None:
    assert len(_breaks(_bars(400, {30: Decimal("2.6")}))) == 1


def test_exactly_twenty_percent_is_not_a_break() -> None:
    assert _breaks(_bars(400, {30: Decimal("0.80")})) == []
    assert len(_breaks(_bars(400, {30: Decimal("0.7999")}))) == 1


def test_inside_the_first_five_bars_only_the_break_is_reported() -> None:
    assert _types(_bars(400, {3: CVKMD})) == ["price_break"]


# --- korunan davranış (bugün de yeşil) ---------------------------------------------------


def test_fifteen_percent_stock_move_keeps_the_five_session_rule() -> None:
    assert _types(_bars(400, {3: Decimal("0.85")})) == ["suspicious_move"]
    assert _types(_bars(400, {30: Decimal("0.85")})) == []


def test_crypto_and_silver_keep_the_old_rule() -> None:
    crypto = _bars(400, {3: Decimal("0.6")})
    now = datetime.combine(END + timedelta(days=1), time(9, 0), tzinfo=TIMEZONE)
    assert [i.issue_type for i in inspect_candles(crypto, asset_type="crypto", now=now)] == ["suspicious_move"]
    assert [i.issue_type for i in inspect_candles(_bars(400, {30: Decimal("0.6")}), asset_type="crypto", now=now)] == []
    assert _types(_bars(400, {3: Decimal("0.7")}), "commodity") == ["suspicious_move"]
    assert _types(_bars(400, {30: Decimal("0.7")}), "commodity") == []


# --- select_day: aday ve rastgele havuz ------------------------------------------------


class _Port:
    def __init__(self, candles: list[Candle]) -> None:
        self._candles = candles
        self.remembered: list = []

    def candles(self, asset, asset_type):
        return list(self._candles)

    def is_blocked(self, asset_id, today):
        return False

    def remember_issues(self, asset, issues, today):
        self.remembered.extend(issues)

    def weights(self, asset_type):
        weights = dict(DEFAULT_RULE_WEIGHTS)
        weights["trend_up"] = Decimal("5")
        return weights

    def has_recent_signal(self, asset_id, since):
        return False

    def holdings(self):
        return []


def _select(candles: list[Candle]):
    repo = MemoryRepository()
    asset = repo.add_asset(symbol="CVKMD.IS", name="CVK Maden", asset_type=AssetType.stock)
    port = _Port(candles)
    out = select_day(
        DayInputs(
            assets=[asset], now=NOW, today=END, budget=Decimal("50000"),
            fetched_issues={}, failed_symbols=set(),
        ),
        port,
    )
    return out, port


def test_break_keeps_the_asset_out_of_candidates_and_the_random_pool() -> None:
    rising = Decimal("1.001")
    control, _ = _select(_bars(400, drift=rising))
    assert [item.symbol for item in control.eligible] == ["CVKMD.IS"]
    assert [item.symbol for item, _p in control.funded] == ["CVKMD.IS"]

    out, port = _select(_bars(400, {30: Decimal("2.6")}, drift=rising))
    assert out.eligible == []
    assert out.funded == []
    assert [issue.issue_type for issue in port.remembered] == ["price_break"]


def test_yahoo_fix_lifts_the_block_by_itself() -> None:
    """Yahoo kırılma öncesini ölçeklerse kırılma seriden kaybolur, engel kendiliğinden kalkar."""
    broken = _bars(400, {30: CVKMD}, drift=Decimal("1.001"))
    assert len(_breaks(broken)) == 1
    cut = len(broken) - 30
    fixed = [
        Candle(date=c.date, open=c.open * CVKMD, high=c.high * CVKMD, low=c.low * CVKMD,
               close=c.close * CVKMD, volume=c.volume) if i < cut else c
        for i, c in enumerate(broken)
    ]
    assert inspect_candles(fixed, asset_type="stock", now=NOW) == []
    out, port = _select(fixed)
    assert [item.symbol for item in out.eligible] == ["CVKMD.IS"]
    assert port.remembered == []


# --- _scan: kayıt, Telegram, koşu durumu -------------------------------------------------


def _settings() -> Settings:
    return Settings(
        database_url="postgresql://yerel/yok", telegram_token="token",
        telegram_chat_id="1", budget_try=Decimal("50000"),
    )


def _freeze_scan(monkeypatch, stamp: str = "2026-12-28T18:40:00+03:00") -> None:
    fixed = datetime.fromisoformat(stamp)

    class _Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)

    monkeypatch.setattr("src.jobs.runner.datetime", _Clock)


def _feed(monkeypatch, series: dict[str, list[Candle]]) -> None:
    def collect(_targets):
        return dict(series), [], {}

    monkeypatch.setattr("src.jobs.runner.collect_prices", collect)


def _two_broken(monkeypatch) -> MemoryRepository:
    _freeze_scan(monkeypatch)
    repo = MemoryRepository()
    cvkmd = repo.add_asset(symbol="CVKMD.IS", name="CVK Maden", asset_type=AssetType.stock)
    fener = repo.add_asset(symbol="FENER.IS", name="Fenerbahçe", asset_type=AssetType.stock)
    _feed(monkeypatch, {
        cvkmd.symbol: _bars(400, {100: CVKMD}),
        fener.symbol: _bars(400, {240: Decimal("0.405")}),
    })
    return repo


def test_repeated_scans_keep_a_single_break_row(monkeypatch) -> None:
    from src.jobs.runner import _scan

    repo = _two_broken(monkeypatch)
    for _ in range(3):
        _scan(repo, _settings(), "BIST", ["stock"])
    rows = [i for i in repo.issues if i["issue_type"] == "price_break"]
    assert sorted((i["asset_id"], i["issue_date"]) for i in rows) == [
        (1, END - timedelta(days=99)),
        (2, END - timedelta(days=239)),
    ]
    assert all(i["excluded_until"] is None for i in rows)


def test_first_scan_full_line_then_one_short_line_and_no_errors(monkeypatch) -> None:
    from src.jobs.runner import _scan

    repo = _two_broken(monkeypatch)
    first = _scan(repo, _settings(), "BIST", ["stock"])
    assert first.errors == []
    assert (
        "CVKMD: kapanış %-61,9 değişti (olası bölünme/bedelsiz ya da veri hatası); "
        "252 mum boyunca sinyal yok, tahmini bitiş ~"
    ) in first.message
    assert "FENER: kapanış %-59,5 değişti" in first.message

    second = _scan(repo, _settings(), "BIST", ["stock"])
    assert second.errors == []
    assert "olası bölünme/bedelsiz ya da veri hatası" not in second.message
    assert "Kırılma engeli (olası bölünme): CVKMD, FENER" in second.message
    assert repo.signals == []


# --- açık pozisyon uyarısı ---------------------------------------------------------------

BREAK_DAY = date(2026, 12, 14)


def _break_repo(*, status: str = "open", signal_date: date = date(2026, 12, 1), book: str = "shadow"):
    repo = MemoryRepository()
    asset = repo.add_asset(symbol="CVKMD.IS", name="CVK Maden", asset_type=AssetType.stock)
    repo.add_quality_issue(
        asset_id=asset.id, issue_date=BREAK_DAY, issue_type="price_break",
        details={"change_pct": "-61.9", "previous_close": "100", "close": "38.1",
                 "kalan_mum": 242, "tahmini_bitis": "2027-12-10"},
        excluded_until=None,
    )
    repo.save_paper(PaperState(
        signal_id=1 if book == "shadow" else None, asset_id=asset.id, asset_type="stock",
        symbol=asset.symbol, quantity=Decimal("10"), stop_price=Decimal("90"),
        signal_date=signal_date, status=status, book=book,
    ))
    return repo


def test_open_shadow_position_is_warned_once() -> None:
    from src.jobs.runner import break_warnings

    repo = _break_repo()
    rows = break_warnings(repo, END, ["stock"])
    assert len(rows) == 1 and rows[0]["symbol"] == "CVKMD"
    assert "açık pozisyonun stopu ve sonucu sahte olabilir" in rows[0]["message"]
    assert "ölçüm değişmedi" in rows[0]["message"]
    assert break_warnings(repo, END, ["stock"]) == []


def test_open_random_position_is_warned_too() -> None:
    from src.jobs.runner import break_warnings

    assert len(break_warnings(_break_repo(book="random"), END, ["stock"])) == 1


def test_closed_position_or_break_before_the_signal_is_not_warned() -> None:
    from src.jobs.runner import break_warnings

    assert break_warnings(_break_repo(status="closed"), END, ["stock"]) == []
    assert break_warnings(_break_repo(signal_date=BREAK_DAY), END, ["stock"]) == []
    assert break_warnings(_break_repo(signal_date=BREAK_DAY + timedelta(days=1)), END, ["stock"]) == []


def test_old_break_found_late_is_still_warned() -> None:
    """Gün sınırı yok: kırılma 14 gün önce, ilk kez görülüyor; tekrarını mark_notice_once önler."""
    from src.jobs.runner import break_warnings

    repo = _break_repo()
    assert len(break_warnings(repo, BREAK_DAY + timedelta(days=14), ["stock"])) == 1
    assert break_warnings(repo, BREAK_DAY + timedelta(days=15), ["stock"]) == []
    assert break_warnings(_break_repo(), END, ["crypto"]) == []


def test_real_position_opened_before_the_break_is_warned() -> None:
    from src.jobs.runner import break_warnings
    from src.notify.stop_alert import StopCandidate

    repo = _break_repo(status="closed")
    repo.stop_positions.append(StopCandidate(
        asset_id=1, symbol="CVKMD.IS", asset_type="stock", quantity=Decimal("5"),
        avg_cost=Decimal("100"), last_close=Decimal("38"), last_close_date=END,
        unrealized_pnl=None, unrealized_pnl_pct=None, episode_tx_id=7,
        episode_start=date(2026, 12, 2), stops=(), candles=(), last_alert=None,
    ))
    rows = break_warnings(repo, END, ["stock"])
    assert len(rows) == 1 and rows[0]["symbol"] == "CVKMD"


def test_scan_shows_the_open_position_warning(monkeypatch) -> None:
    from src.jobs.runner import _scan

    _freeze_scan(monkeypatch)
    repo = MemoryRepository()
    asset = repo.add_asset(symbol="CVKMD.IS", name="CVK Maden", asset_type=AssetType.stock)
    candles = _bars(400, {10: CVKMD})
    repo.save_paper(PaperState(
        signal_id=1, asset_id=asset.id, asset_type="stock", symbol=asset.symbol,
        quantity=Decimal("10"), stop_price=Decimal("90"),
        signal_date=candles[-15].date, status="open",
    ))
    _feed(monkeypatch, {asset.symbol: candles})
    stats = _scan(repo, _settings(), "BIST", ["stock"])
    assert stats.errors == []
    assert "açık pozisyonun stopu ve sonucu sahte olabilir" in stats.message
