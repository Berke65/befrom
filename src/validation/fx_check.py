"""Yahoo USDTRY=X ile TCMB gösterge kuru (döviz alış) çapraz kontrolü. Yalnız uyarı.

Fiyatın tek kaynağı Yahoo kalır: TCMB değeri price_history'ye yazılmaz, gümüş
mumu ve dolar kıyası değişmez, sinyal engellenmez (excluded_until boş).

İleriye bakma kuralı: TCMB D günü kurunu ~15:30 TR'de ilan eder. D tarihli gözlem
yalnız koşu anı (TR) D 15:30 ya da sonrasıysa bilinir sayılır; Yahoo mumundan sonraki
tarihli gözlem hiç kullanılmaz. EVDS'deki tarihin ilan günü mü geçerlilik günü mü
olduğu canlıda doğrulanmadı (ROADMAP: doğrulanacak).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal

from src.config import TIMEZONE
from src.data.types import Candle

TCMB_FX_PUBLISH_TIME = time(15, 30)
FX_MAX_GAP_DAYS = 3
FX_MAX_DIFF = Decimal("0.02")
FX_ISSUE_TYPE = "fx_divergence"
SOURCE_TEXT = "fiyat kaynağı Yahoo"

_ASCII = str.maketrans({"ı": "i", "ş": "s", "ğ": "g", "ü": "u", "ö": "o", "ç": "c", "â": "a", "î": "i", "û": "u"})


def tr_fold(text: str) -> str:
    """Türkçe büyük/küçük harfe dayanıklı karşılaştırma biçimi: İ→i, I→ı, sonra ASCII."""
    lowered = text.replace("İ", "i").replace("I", "ı").lower()
    return " ".join(lowered.translate(_ASCII).split())


def fx_series_accepted(name: str, frequency: str) -> bool:
    """ABD doları döviz alış (efektif değil), iş günü ya da günlük frekans."""
    folded = tr_fold(name)
    freq = tr_fold(frequency)
    usd = "abd" in folded and "dolar" in folded
    buying = "alis" in folded and "efektif" not in folded
    daily = any(word in freq for word in ("gunluk", "is gunu", "daily", "business"))
    return usd and buying and daily


def known_rate(
    observations: list[tuple[date, Decimal]], candle_date: date, now: datetime
) -> tuple[date, Decimal] | None:
    """Mum gününe kadar olan ve koşu anında ilan edilmiş en yeni TCMB gözlemi."""
    local = now.astimezone(TIMEZONE)
    for day, rate in sorted(observations, key=lambda item: item[0], reverse=True):
        if day > candle_date or day > local.date():
            continue
        if day == local.date() and local.time() < TCMB_FX_PUBLISH_TIME:
            continue
        if rate <= 0:
            continue
        return day, rate
    return None


@dataclass(frozen=True)
class FxResult:
    status: str  # "tamam" | "ayrıştı" | "atlandı"
    reason: str = ""
    yahoo_date: date | None = None
    yahoo_close: Decimal | None = None
    tcmb_date: date | None = None
    tcmb_rate: Decimal | None = None
    gap: Decimal | None = None

    @classmethod
    def skipped(cls, reason: str) -> FxResult:
        return cls(status="atlandı", reason=reason)

    def details(self) -> dict:
        return {
            "left_source": "Yahoo USDTRY=X",
            "right_source": "TCMB döviz alış",
            "left_date": self.yahoo_date.isoformat() if self.yahoo_date else None,
            "right_date": self.tcmb_date.isoformat() if self.tcmb_date else None,
            "left_close": format(self.yahoo_close, "f") if self.yahoo_close is not None else None,
            "right_close": format(self.tcmb_rate, "f") if self.tcmb_rate is not None else None,
            "gap_pct": format(self.gap * 100, "f") if self.gap is not None else None,
        }


def compare(candles: list[Candle], observations: list[tuple[date, Decimal]], now: datetime) -> FxResult:
    """candles: Yahoo'nun kapanmış USDTRY mumları (eskiden yeniye)."""
    usable = [candle for candle in candles if candle.close > 0]
    if not usable:
        return FxResult.skipped("Yahoo USDTRY mumu yok")
    last = usable[-1]
    picked = known_rate(observations, last.date, now)
    if picked is None:
        return FxResult.skipped(f"{_day(last.date)} için bilinen TCMB kuru yok")
    tcmb_date, rate = picked
    age = (last.date - tcmb_date).days
    if age > FX_MAX_GAP_DAYS:
        return FxResult.skipped(
            f"TCMB {age} gün eski: {_day(tcmb_date)} / Yahoo {_day(last.date)}"
        )
    gap = abs(last.close / rate - 1)
    return FxResult(
        status="ayrıştı" if gap > FX_MAX_DIFF else "tamam",
        yahoo_date=last.date,
        yahoo_close=last.close,
        tcmb_date=tcmb_date,
        tcmb_rate=rate,
        gap=gap,
    )


def _day(value: date) -> str:
    return value.strftime("%d.%m")


def _num(value: Decimal, places: str = "0.0001") -> str:
    return format(value.quantize(Decimal(places)), "f").replace(".", ",")


def _pct(value: Decimal) -> str:
    return _num(value * 100, "0.01")


def note_text(result: FxResult) -> str:
    if result.status == "atlandı":
        return f"USD/TRY kontrol: atlandı ({result.reason}) · {SOURCE_TEXT}"
    assert result.yahoo_date and result.tcmb_date and result.gap is not None
    head = "AYRIŞTI" if result.status == "ayrıştı" else "tamam"
    return (
        f"USD/TRY kontrol: {head} · Yahoo {_day(result.yahoo_date)} {_num(result.yahoo_close)}"
        f" · TCMB alış {_day(result.tcmb_date)} {_num(result.tcmb_rate)}"
        f" · fark %{_pct(result.gap)} (eşik %{_pct(FX_MAX_DIFF)}) · {SOURCE_TEXT}"
    )


def warning_text(result: FxResult) -> str:
    return (
        f"⚠️ Dolar/TL: Yahoo {_num(result.yahoo_close, '0.01')} ({_day(result.yahoo_date)}) ile "
        f"TCMB alış {_num(result.tcmb_rate, '0.01')} ({_day(result.tcmb_date)}) "
        f"%{_pct(result.gap)} ayrıştı (eşik %{_pct(FX_MAX_DIFF)}). Saatler farklı: TCMB ~15:30 "
        "ilanı, Yahoo gün sonu kapanışı. Gram gümüş ve dolar kıyası Yahoo kuruyla hesaplanıyor; "
        "sinyal engellenmedi."
    )
