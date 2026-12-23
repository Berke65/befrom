"""Takip bloğu ve "takip bitti" mesajı. Yalnız metin kurar, saat okumaz.

İki kaynak bilerek ayrı tutulur:
  - Gölge rakamları (TrackingRow, ClosedRow) v_signal_tracking ve
    signal_results'tan gelir; ÖNERİ ÖLÇEĞİNDE ve komisyon dahildir.
  - "Senin" satırı (RealPosition) v_positions'tan gelir; GERÇEK ölçekte ve
    komisyonsuzdur (Worker gerçek alışta fee=0 yazıyor).
Gölge satırı v_positions'a, "Senin" satırı mark_price'a hiç bakmaz.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from src.evaluation.outcomes import uses_calendar_days
from src.evaluation.scale import factor_text
from src.notify.telegram import display_name, fmt_pct, fmt_price, fmt_quantity, fmt_try
from src.validation.calendar import is_session_day

TRACKING_LIMIT = 10
TRACKING_HEADER = "🔎 Takip (gölge, öneri ölçeğinde, komisyon dahil)"
CLOSED_HEADER = "🏁 Takip bitti (resmi sonuç, komisyon dahil)"
REAL_LABEL = "Senin (gerçek fiyat, komisyonsuz, tüm alımların)"
BOUGHT = frozenset({"bought", "bought_different"})
_EXIT_TEXT = {"stop": "stop", "gap": "stop (boşlukla açılış)", "horizon": "vade doldu"}


@dataclass(frozen=True)
class TrackingRow:
    """v_signal_tracking satırı (öneri ölçeği)."""

    signal_id: int
    asset_id: int
    symbol: str
    asset_type: str
    signal_date: date
    signal_price: Decimal
    suggested_quantity: Decimal
    stop_price: Decimal
    decision_status: str | None
    shadow_status: str | None
    entry_date: date | None = None
    entry_price: Decimal | None = None
    mark_date: date | None = None
    mark_price: Decimal | None = None
    net_return_pct: Decimal | None = None
    net_pnl_try: Decimal | None = None
    stop_distance_pct: Decimal | None = None
    scale_factor: Decimal | None = None
    last_raw_close: Decimal | None = None
    last_raw_close_date: date | None = None


@dataclass(frozen=True)
class RealPosition:
    """v_positions satırı (gerçek ölçek, gerçek işlemler)."""

    asset_id: int
    quantity: Decimal
    avg_cost: Decimal
    last_close: Decimal | None
    last_close_date: date | None
    unrealized_pnl: Decimal | None
    unrealized_pnl_pct: Decimal | None


@dataclass(frozen=True)
class ClosedRow:
    """İddia edilen (closed_notified_at yazılan) resmi sonuç."""

    position_id: int
    signal_id: int
    symbol: str
    asset_type: str
    decision_status: str | None
    entry_date: date
    exit_date: date
    exit_reason: str
    net_return_pct: Decimal
    net_pnl_try: Decimal
    asset_id: int = 0
    held: int | None = None
    """Hisse/gümüşte giriş-çıkış arası saklı mum sayısı (ölçüm mumlarla yürür);
    yoksa seans takvimiyle sayılır."""


def decision_label(status: str | None) -> str:
    if status in BOUGHT:
        return "aldın"
    if status == "skipped":
        return "almadın"
    if status == "expired":
        return "süresi doldu"
    # Bekleyen (pending) ya da karar satırı olmayan: gerçekten cevapsız.
    return "karar yok"


def pnl_word(status: str | None) -> str:
    """Aldıysa "alsaydın" çelişkili okunur; öneri lotuyla sonuç "öneriyle" der."""
    return "öneriyle" if status in BOUGHT else "alsaydın"


def signed_try(amount: Decimal) -> str:
    text = fmt_try(amount)
    return text if text.startswith("-") or amount == 0 else f"+{text}"


def _day(value: date) -> str:
    return value.strftime("%d.%m")


def scale_note(row: TrackingRow) -> str | None:
    """Worker'daki Detay notuyla (menu.ts scaleNote) aynı metin."""
    if row.scale_factor is None or Decimal(row.scale_factor) == 1:
        return None
    base = (
        f"Not: fiyat geçmişi {factor_text(Decimal(row.scale_factor))} düzeltildi "
        "(temettü/bölünme); rakamlar öneri ölçeğinde"
    )
    if row.last_raw_close is not None and row.last_raw_close_date is not None:
        return f"{base}, son gerçek kapanış {fmt_try(row.last_raw_close)} ({_day(row.last_raw_close_date)})."
    return f"{base}."


def real_line(row: TrackingRow, position: RealPosition | None) -> str:
    if position is None or position.quantity <= 0:
        return "Senin: pozisyon yok (satılmış)"
    head = (
        f"{REAL_LABEL}: {fmt_quantity(position.quantity, row.asset_type, row.symbol)}, "
        f"maliyet {fmt_price(position.avg_cost, row.asset_type)}"
    )
    if position.last_close is None or position.last_close_date is None or position.unrealized_pnl is None:
        return f"{head}, son fiyat yok"
    pct = "" if position.unrealized_pnl_pct is None else f" ({fmt_pct(position.unrealized_pnl_pct)})"
    return (
        f"{head} → {fmt_price(position.last_close, row.asset_type)} "
        f"({_day(position.last_close_date)}): {signed_try(position.unrealized_pnl)}{pct}"
    )


def tracking_lines(row: TrackingRow, position: RealPosition | None) -> list[str]:
    head = f"#{row.signal_id} {display_name(row.symbol, row.asset_type)} · {_day(row.signal_date)} · {decision_label(row.decision_status)}"
    bought = row.decision_status in BOUGHT
    if row.entry_price is None or row.entry_date is None:
        lines = [f"{head} → giriş bekleniyor (sinyalden sonraki mumun açılışı)"]
        if bought:
            lines.append(real_line(row, position))
        return lines
    lines = [
        head,
        (
            f"Öneri {fmt_price(row.signal_price, row.asset_type)} · "
            f"Giriş {fmt_price(row.entry_price, row.asset_type)} ({_day(row.entry_date)} açılışı) · "
            f"Stop {fmt_price(row.stop_price, row.asset_type)}"
        ),
    ]
    if row.mark_price is None or row.mark_date is None or row.net_pnl_try is None or row.net_return_pct is None:
        lines.append("Son fiyat yok")
    else:
        quantity = fmt_quantity(row.suggested_quantity, row.asset_type, row.symbol)
        distance = "" if row.stop_distance_pct is None else f" · stopa {fmt_pct(row.stop_distance_pct)}"
        lines.append(
            f"Son {fmt_price(row.mark_price, row.asset_type)} ({_day(row.mark_date)} kapanışı): "
            f"{fmt_pct(row.net_return_pct)} · {pnl_word(row.decision_status)} "
            f"{signed_try(row.net_pnl_try)} ({quantity}){distance}"
        )
    if bought:
        lines.append(real_line(row, position))
    note = scale_note(row)
    if note:
        lines.append(note)
    return lines


def build_tracking_block(
    rows: list[TrackingRow],
    positions: dict[int, RealPosition],
    limit: int = TRACKING_LIMIT,
) -> str:
    """rows en yeni önce sıralı gelir. Satır yoksa boş metin."""
    if not rows:
        return ""
    blocks = [TRACKING_HEADER]
    for row in rows[:limit]:
        blocks.append("\n".join(tracking_lines(row, positions.get(row.asset_id))))
    if len(rows) > limit:
        blocks.append(f"ve {len(rows) - limit} sinyal daha")
    return "\n\n".join(blocks)


def held_days(asset_type: str, entry: date, exit_day: date) -> int:
    """Giriş ve çıkış dahil: kriptoda takvim günü; hisse/gümüşte mum sayısı
    bilinmiyorsa seans takvimi (gümüşte TR tatilinde mum olabilir)."""
    if uses_calendar_days(asset_type):
        return (exit_day - entry).days + 1
    count = 0
    day = entry
    while day <= exit_day:
        if is_session_day(day):
            count += 1
        day += timedelta(days=1)
    return count


def closed_line(row: ClosedRow) -> str:
    name = display_name(row.symbol, row.asset_type)
    days = row.held
    if days is None or uses_calendar_days(row.asset_type):
        days = held_days(row.asset_type, row.entry_date, row.exit_date)
    unit = "günde" if uses_calendar_days(row.asset_type) else "işlem gününde"
    reason = _EXIT_TEXT.get(row.exit_reason, row.exit_reason)
    return (
        f"#{row.signal_id} {name}: {reason} ({_day(row.exit_date)}), {days} {unit} "
        f"{fmt_pct(row.net_return_pct)}, {pnl_word(row.decision_status)} {signed_try(row.net_pnl_try)}"
        f" · {decision_label(row.decision_status)}"
    )


def build_closed_message(rows: list[ClosedRow]) -> str:
    if not rows:
        return ""
    ordered = sorted(rows, key=lambda row: row.signal_id)
    return "\n".join([CLOSED_HEADER, *(closed_line(row) for row in ordered)])
