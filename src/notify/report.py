"""Haftalık karne (pazar 20:00 TR). Yalnız metin kurar, saat okumaz, hesap yapmaz.

Rakamlar saklı alanlardır: resmi sonuçlar signal_results (is_final) ve
v_signal_tracking'den, rastgele kıyas kapanmış book='random' satırlarından,
gerçek işlemler v_realized_pnl'den gelir. Ortalamalar basit aritmetik
ortalamadır. Kural değişikliği önerisi hiçbir koşulda yazılmaz.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from src.notify.telegram import display_name, fmt_pct
from src.notify.tracking import signed_try

SAMPLE_TARGET = 50
CLOSED_LIST_LIMIT = 5
NO_RESULTS_TEXT = (
    "Resmi sonuç henüz yok; ilk sonuçlar sinyalden 20 işlem günü (kripto 30 gün) "
    "sonra ya da stopta oluşur."
)
COMMISSION_NOTE = (
    "Not: gerçek işlemler komisyonsuz kaydediliyor (Worker fee=0), sistem rakamları "
    "komisyon dahil; karşılaştırma sistem aleyhine eşitsiz."
)
DISCLAIMER = "⚠️ Yatırım tavsiyesi değildir."
_EXIT_SHORT = {"stop": "stop", "gap": "stop (boşluk)", "horizon": "vade"}
_CLASS_ORDER = (("stock", "Hisse"), ("crypto", "Kripto"), ("commodity", "Gümüş"))
_BOUGHT = frozenset({"bought", "bought_different"})


@dataclass(frozen=True)
class FinalRow:
    """Resmi sonuç (signal_results is_final) + v_signal_tracking alanları."""

    signal_id: int
    symbol: str
    asset_type: str
    decision_status: str | None
    signal_date: date
    exit_date: date
    exit_reason: str
    net_return_pct: Decimal
    benchmark_return_pct: Decimal | None
    deposit_return_pct: Decimal | None
    is_success: bool


@dataclass(frozen=True)
class RandomRow:
    """Kapanmış rastgele pozisyon (komisyon dahil net)."""

    asset_type: str
    signal_date: date
    net_return_pct: Decimal | None


@dataclass(frozen=True)
class WeeklyData:
    week_decisions: list[str | None] = field(default_factory=list)
    """Bu hafta yazılan her sinyalin karar durumu (satır yoksa None)."""
    finals: list[FinalRow] = field(default_factory=list)
    open_count: int = 0
    random_closed: list[RandomRow] = field(default_factory=list)
    realized_count: int = 0
    realized_pnl: Decimal | None = None


def week_window(reference: date) -> tuple[date, date]:
    """reference gününün haftası: pazartesi → pazar (dahil)."""
    start = reference - timedelta(days=reference.weekday())
    return start, start + timedelta(days=6)


def decision_group(status: str | None) -> str:
    if status in _BOUGHT:
        return "bought"
    if status == "skipped":
        return "skipped"
    if status == "expired":
        return "expired"
    return "pending"


def _mean(values: list[Decimal]) -> Decimal:
    return sum(values, Decimal("0")) / Decimal(len(values))


def _avg_text(values: list[Decimal]) -> str:
    return f"ort. {fmt_pct(_mean(values))}"


def _covered(values: list[Decimal | None], total: int) -> str:
    present = [value for value in values if value is not None]
    if not present:
        return "veri yok"
    return f"{_avg_text(present)} ({len(present)}/{total} sonuçta)"


def _name(row: FinalRow) -> str:
    return f"#{row.signal_id} {display_name(row.symbol, row.asset_type)}"


def matched_random(finals: list[FinalRow], random_closed: list[RandomRow]) -> list[Decimal]:
    """Resmi sonucu olan sinyallerle aynı (sınıf, gün) çiftinde açılmış kapanan rastgeleler.

    Rastgele satırında sinyal bağlantısı yoktur; eşleşme tarih + sınıf iledir.
    """
    pairs = {(row.asset_type, row.signal_date) for row in finals}
    return [
        Decimal(row.net_return_pct)
        for row in random_closed
        if row.net_return_pct is not None and (row.asset_type, row.signal_date) in pairs
    ]


def _week_lines(data: WeeklyData, week_start: date, week_end: date) -> list[str]:
    groups = [decision_group(status) for status in data.week_decisions]
    lines = [
        "Bu hafta",
        (
            f"Yeni sinyal: {len(groups)} · Aldın {groups.count('bought')} · "
            f"Almadın {groups.count('skipped')} · Süresi doldu {groups.count('expired')} · "
            f"Cevapsız {groups.count('pending')}"
        ),
    ]
    closed = sorted(
        (row for row in data.finals if week_start <= row.exit_date <= week_end),
        key=lambda row: (row.exit_date, row.signal_id),
    )
    if closed:
        shown = [
            f"{_name(row)} {_EXIT_SHORT.get(row.exit_reason, row.exit_reason)} {fmt_pct(row.net_return_pct)}"
            for row in closed[:CLOSED_LIST_LIMIT]
        ]
        more = len(closed) - CLOSED_LIST_LIMIT
        tail = f" · +{more}" if more > 0 else ""
        lines.append(f"Kesinleşen resmi sonuç: {len(closed)} ({' · '.join(shown)}{tail})")
    else:
        lines.append("Kesinleşen resmi sonuç: 0")
    lines.append(f"Açık takip: {data.open_count} sinyal")
    return lines


def _total_lines(data: WeeklyData) -> list[str]:
    finals = data.finals
    total = len(finals)
    wins = sum(1 for row in finals if row.is_success)
    rate = Decimal(wins) * 100 / Decimal(total)
    missing = sum(1 for row in finals if row.benchmark_return_pct is None)
    success = f"Resmi sonuç: {total} · Başarılı {wins} ({fmt_pct(rate)}) [başarı: net > 0 ve net > kıyas]"
    if missing:
        success += f" ({missing} sonuçta kıyas yok, başarısız sayıldı)"
    lines = [
        "Toplam (resmi sonuçlar, öneri lotuyla, komisyon dahil)",
        success,
        f"Ortalama net: {fmt_pct(_mean([row.net_return_pct for row in finals]))}",
        (
            "Kıyas (aynı dönem, komisyonsuz; BIST 100 / BTC / Dolar): "
            + _covered([row.benchmark_return_pct for row in finals], total)
        ),
    ]
    random_values = matched_random(finals, data.random_closed)
    if random_values:
        lines.append(
            f"Rastgele portföy (eşleşen, komisyon dahil): {_avg_text(random_values)} "
            f"({len(random_values)} kapanan)"
        )
    else:
        lines.append("Rastgele portföy (eşleşen): kapanan yok")
    lines.append(
        "Net mevduat (stopaj sonrası, aynı dönem): "
        + _covered([row.deposit_return_pct for row in finals], total)
    )
    best = max(finals, key=lambda row: (row.net_return_pct, -row.signal_id))
    worst = min(finals, key=lambda row: (row.net_return_pct, row.signal_id))
    lines.append(
        f"En iyi: {_name(best)} {fmt_pct(best.net_return_pct)} · "
        f"En kötü: {_name(worst)} {fmt_pct(worst.net_return_pct)}"
    )
    parts = []
    for asset_type, label in _CLASS_ORDER:
        values = [row.net_return_pct for row in finals if row.asset_type == asset_type]
        if values:
            parts.append(f"{label} {len(values)} ({_avg_text(values)})")
    lines.append("Sınıf: " + " · ".join(parts))
    return lines


def _choice_lines(data: WeeklyData) -> list[str]:
    def group(label: str, rows: list[FinalRow]) -> str:
        if not rows:
            return f"{label}: 0"
        return f"{label}: {len(rows)} ({_avg_text([row.net_return_pct for row in rows])})"

    finals = data.finals
    bought = [row for row in finals if decision_group(row.decision_status) == "bought"]
    skipped = [row for row in finals if decision_group(row.decision_status) == "skipped"]
    undecided = [row for row in finals if decision_group(row.decision_status) in {"expired", "pending"}]
    return [
        "Seçimlerin vs sistem",
        " · ".join(
            [
                group("Aldıkların", bought),
                group("Almadıkların", skipped),
                group("Karar yok", undecided),
                group("Tümü", finals),
            ]
        ),
    ]


def _real_line(data: WeeklyData) -> str:
    if data.realized_count == 0 or data.realized_pnl is None:
        return "Gerçek işlemlerin: henüz satış yok"
    return (
        f"Gerçek işlemlerin: gerçekleşen K/Z {signed_try(Decimal(data.realized_pnl))} "
        f"({data.realized_count} satış)"
    )


def sample_line(count: int) -> str | None:
    if count >= SAMPLE_TARGET:
        return None
    return f"⚠️ Örneklem küçük ({count}/{SAMPLE_TARGET} resmi sonuç); sonuçlar kanıt değil."


def build_weekly_report(
    data: WeeklyData,
    week_start: date,
    week_end: date,
    *,
    manual: bool = False,
) -> str:
    header = f"📒 Haftalık Karne | {week_start.strftime('%d.%m')}–{week_end.strftime('%d.%m.%Y')}"
    if manual:
        header += " (elle çalıştırma)"
    blocks = [[header, *_week_lines(data, week_start, week_end)]]
    if data.finals:
        blocks.append(_total_lines(data))
        blocks.append([*_choice_lines(data), _real_line(data), COMMISSION_NOTE])
    else:
        blocks.append(["Toplam", NO_RESULTS_TEXT])
        blocks.append([_real_line(data), COMMISSION_NOTE])
    tail = [line for line in (sample_line(len(data.finals)), DISCLAIMER) if line]
    blocks.append(tail)
    return "\n\n".join("\n".join(block) for block in blocks)
