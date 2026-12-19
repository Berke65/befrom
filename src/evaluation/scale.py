"""Fiyat ölçeği: Yahoo'nun geriye dönük temettü/bedelsiz düzeltmesine karşı.

yf.download(auto_adjust=True) hak düşümünden sonra 2 yıllık geçmişin tamamını
bir oranla ölçekler; upsert_prices eski mumların üzerine yazar. Sinyalin
fiyatı ve stopu ise yazıldığı andaki ölçektedir. Yürüyüş bu iki ölçeği
karıştırırsa sahte stop ve sahte kâr/zarar üretir.

Çözüm: "öneri ölçeği". Sinyal (ya da rastgele pozisyon) ilk senkronda bir
ÇAPA kaydeder: sinyal gününden en az 5 seans (kriptoda 5 takvim günü) önceki,
artık kesinleşmiş 3 günün o anki kapanışı. Ölçek = bugün kayıtlı kapanış /
çapa kapanışı (3 günün medyanı). Mumlar ölçeğe bölünerek öneri ölçeğine
çevrilir; yürüyüş, stop ve lot hiç değiştirilmeden bu mumlarla yapılır.
Böylece saklanan ve gösterilen fiyatlar (giriş, çıkış, stop) kullanıcıya
söylenen ölçekte sabit kalır; % ve TL sonuçları saf ölçeklemede değişmez
(temettü yeniden yatırılmış sayılır: "toplam getiri").

Neden sinyal gününün bugünkü kapanışı değil: signals.price 18:31 anlık
fiyatıdır, Yahoo kesinleşmiş kapanışı ertesi gün yazar. Bu kayma ölçek
değişimi sanılırdı. Kesinleşmiş eski günler bu kaymayı taşımaz.

BİLİNEN SINIR: Hak düşümü çapa günleri ile sinyal günü arasına düşer ve
Yahoo düzeltmeyi sinyal yazıldıktan SONRA uygularsa, çapa ölçeklenir ama
signals.price zaten hak düşümü sonrası fiyattır; sahte ölçek oluşur (mumlar
öneri ölçeğine çevrilirken ölçek kadar şişer). Otomatik çözülmez; bu durumda
scale_factor, price_rescale/price_revision kaydı ve Detay notu görünür kalır.
tests/test_scale.py bu davranışı belgeler.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from src.data.types import Candle
from src.evaluation.outcomes import uses_calendar_days

SETTLED_SESSIONS = 5
ANCHOR_DAYS = 3
SCALE_TOLERANCE = Decimal("0.005")
"""Ölçek 1'e bundan yakınsa 1 sayılır (gürültü stopu oynatmaz)."""
SPREAD_LIMIT = Decimal("0.002")
"""Çapa/karşılaştırma günlerinin oranları arasındaki fark bundan büyükse tekdüze değil."""
BACKFILL_DIVERGENCE = Decimal("0.01")
"""Geriye doldurmada sinyal günü kapanışı kayıtlı fiyattan bundan çok saparsa çapa düzeltilir."""
MIN_COMPARE_DAYS = 5

_ONE = Decimal("1")
_PRICE = Decimal("0.00000001")
_FACTOR = Decimal("0.00000001")


def _q(value: Decimal) -> Decimal:
    return value.quantize(_PRICE, rounding=ROUND_HALF_UP)


def _median(values: list[Decimal]) -> Decimal:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def anchor_from(candles: list[Candle], signal_date: date, asset_type: str) -> list[dict]:
    """Sinyal gününden en az 5 seans (kripto: 5 gün) önceki son 3 günün kapanışı."""
    prior = sorted((c for c in candles if c.date < signal_date), key=lambda c: c.date)
    if uses_calendar_days(asset_type):
        limit = signal_date - timedelta(days=SETTLED_SESSIONS)
        chosen = [c for c in prior if c.date <= limit][-ANCHOR_DAYS:]
    else:
        settled = prior[: len(prior) - (SETTLED_SESSIONS - 1)] if len(prior) >= SETTLED_SESSIONS else []
        chosen = settled[-ANCHOR_DAYS:]
    return [{"date": c.date.isoformat(), "close": format(c.close, "f")} for c in chosen if c.close > 0]


def anchor_for(
    candles: list[Candle],
    signal_date: date,
    asset_type: str,
    reference_price: Decimal | None,
) -> list[dict]:
    """İlk senkronda yazılan çapa. Sinyal günü kapanışı kayıtlı fiyattan %1'den
    fazla saparsa (geçmişte ölçekleme olmuş) çapa o oranla öneri ölçeğine çekilir."""
    anchor = anchor_from(candles, signal_date, asset_type)
    if not anchor or reference_price is None or reference_price <= 0:
        return anchor
    same_day = next((c for c in candles if c.date == signal_date), None)
    if same_day is None or same_day.close <= 0:
        return anchor
    drift = same_day.close / reference_price
    if abs(drift - _ONE) <= BACKFILL_DIVERGENCE:
        return anchor
    return [
        {"date": item["date"], "close": format(_q(Decimal(item["close"]) / drift), "f")}
        for item in anchor
    ]


@dataclass(frozen=True)
class Scale:
    factor: Decimal
    """Uygulanan ölçek (eşik altındaysa 1)."""
    raw: Decimal
    """Eşik uygulanmamış medyan oran."""
    spread: Decimal
    consistent: bool


ONE_SCALE = Scale(factor=_ONE, raw=_ONE, spread=Decimal("0"), consistent=True)


def scale_of(anchor: list[dict] | None, candles: list[Candle]) -> Scale:
    if not anchor:
        return ONE_SCALE
    by_date = {c.date: c.close for c in candles}
    ratios: list[Decimal] = []
    for item in anchor:
        then = Decimal(str(item["close"]))
        now = by_date.get(date.fromisoformat(str(item["date"])))
        if now is None or then <= 0:
            continue
        ratios.append(now / then)
    if not ratios:
        return ONE_SCALE
    raw = _median(ratios).quantize(_FACTOR, rounding=ROUND_HALF_UP)
    spread = max(ratios) - min(ratios)
    factor = _ONE if abs(raw - _ONE) <= SCALE_TOLERANCE else raw
    return Scale(factor=factor, raw=raw, spread=spread, consistent=spread <= SPREAD_LIMIT)


def to_signal_scale(candles: list[Candle], factor: Decimal) -> list[Candle]:
    """Mumları öneri ölçeğine çevirir. Ölçek 1 ise aynen döner."""
    if factor == _ONE:
        return candles
    return [
        replace(
            c,
            open=_q(c.open / factor),
            high=_q(c.high / factor),
            low=_q(c.low / factor),
            close=_q(c.close / factor),
        )
        for c in candles
    ]


@dataclass(frozen=True)
class Change:
    issue_type: str
    """price_rescale (tekdüze) ya da price_revision (tekdüze değil)."""
    factor: Decimal
    days: int
    spread: Decimal


def detect_change(stored: list[Candle], incoming: list[Candle]) -> Change | None:
    """Üzerine yazmadan önce: kesinleşmiş ortak günlerde yeni/eski kapanış oranı.

    Son 5 gelen mum (kesinleşmemiş olabilir) karşılaştırmaya girmez. Yahoo hak
    düşümünde yalnız ÖNCEKİ günleri ölçekler, sonrakiler 1 oranında kalır; bu
    yüzden yalnız %0,5'ten çok sapan günlere bakılır. En az 5 sapan gün gerekir.
    Sapan günler en eski kesintisiz blok ve oranları arası fark %0,2'yi
    geçmiyorsa price_rescale; değilse price_revision.
    """
    if not stored or not incoming:
        return None
    ordered = sorted(incoming, key=lambda c: c.date)
    settled = ordered[: max(0, len(ordered) - SETTLED_SESSIONS)]
    old = {c.date: c.close for c in stored}
    pairs = [
        (c.date, c.close / old[c.date])
        for c in settled
        if c.date in old and old[c.date] > 0 and c.close > 0
    ]
    moved = [(day, ratio) for day, ratio in pairs if abs(ratio - _ONE) > SCALE_TOLERANCE]
    if len(moved) < MIN_COMPARE_DAYS:
        return None
    ratios = [ratio for _day, ratio in moved]
    spread = max(ratios) - min(ratios)
    last_moved = max(day for day, _ratio in moved)
    prefix = all(
        abs(ratio - _ONE) > SCALE_TOLERANCE for day, ratio in pairs if day <= last_moved
    )
    kind = "price_rescale" if spread <= SPREAD_LIMIT and prefix else "price_revision"
    return Change(
        issue_type=kind,
        factor=_median(ratios).quantize(_FACTOR, rounding=ROUND_HALF_UP),
        days=len(moved),
        spread=spread,
    )


def factor_text(factor: Decimal) -> str:
    return "×" + format(factor.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP), "f").replace(".", ",")
