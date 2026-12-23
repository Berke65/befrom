"""Telegram Bot API. Uzun metin 4096 karakterde bölünür."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

import requests

from src.config import (
    RULE_LABELS_TR,
    RULE_NAMES,
    SILVER_SYMBOL,
    TELEGRAM_ERROR_LINE_LIMIT,
    TELEGRAM_MAX_CHARS,
)
from src.data.retry import with_retry
from src.notify.redact import redact

_POSITIVE_RULES = tuple(name for name in RULE_NAMES if name != "near_52w_low")


logger = logging.getLogger(__name__)


class TelegramError(RuntimeError):
    """Telegram çağrısı başarısız. Metinde adres (dolayısıyla token) bulunmaz."""

    def __init__(self, method: str, detail: str) -> None:
        super().__init__(f"Telegram {method}: {redact(detail)}")


@dataclass(frozen=True)
class SignalLine:
    symbol: str
    asset_type: str
    score: Decimal
    price: Decimal
    quantity: Decimal
    spent_try: Decimal
    stop_price: Decimal
    rules: list[str]
    signal_id: int = 0
    low_confidence: bool = False


@dataclass(frozen=True)
class Outgoing:
    text: str
    signal_id: int | None = None
    markup: dict | None = None
    edit_message_id: int | None = None
    clear_message_for: int | None = None
    silent: bool = False
    # "Takip bitti": bu mesajla iddia edilen gölge satırları (closed_notified_at
    # = closed_stamp). Gönderilemezse runner iddiayı geri alır.
    closed_position_ids: tuple[int, ...] = ()
    closed_stamp: datetime | None = None
    # Stop uyarısı: bu mesajla iddia edilen stop_alerts satırları. Gönderilemezse silinir.
    stop_alert_ids: tuple[int, ...] = ()
    # Gönderim logundaki etiket (karne, tarama, sinyal, stop, takip bitti, ...).
    label: str = "mesaj"


@dataclass(frozen=True)
class OutcomeLine:
    symbol: str
    asset_type: str
    horizon_days: int
    return_pct: Decimal
    benchmark_return_pct: Decimal | None
    max_gain_pct: Decimal
    max_drawdown_pct: Decimal
    is_success: bool
    is_final: bool = False
    exit_reason: str = "horizon"
    exit_date: date | None = None
    net_pnl_try: Decimal | None = None
    deposit_return_pct: Decimal | None = None
    signal_id: int = 0


@dataclass(frozen=True)
class RestatedLine:
    """Eski tanımla (kapanıştan giriş, komisyonsuz) ölçülmüş satırın yeni değeri."""

    symbol: str
    asset_type: str
    horizon_days: int
    old_return_pct: Decimal
    new_return_pct: Decimal
    is_final: bool = False


MEASURE_NOTE = "Komisyon dahil; giriş sinyalden sonraki mumun açılışı."
_EXIT_LABELS = {"stop": "stop", "gap": "stop (boşlukla açılış)", "horizon": "vade"}


def fmt_number(amount: Decimal, decimals: int, *, trim: bool = False) -> str:
    quant = Decimal("1").scaleb(-decimals)
    quantized = Decimal(amount).quantize(quant, rounding=ROUND_HALF_UP)
    sign = "-" if quantized < 0 else ""
    text = f"{abs(quantized):.{decimals}f}"
    whole, frac = text.split(".")
    groups: list[str] = []
    while whole:
        groups.append(whole[-3:])
        whole = whole[:-3]
    body = ".".join(reversed(groups)) if groups else "0"
    if trim:
        frac = frac.rstrip("0")
    if not frac:
        return f"{sign}{body}"
    return f"{sign}{body},{frac}"


def fmt_try(amount: Decimal) -> str:
    text = fmt_number(amount, 2)
    if text.endswith(",00"):
        return text[:-3] + " TL"
    return text + " TL"


def fmt_pct(amount: Decimal) -> str:
    text = fmt_number(amount, 2)
    if text.startswith("-"):
        return "-%" + text[1:]
    return "%" + text


def fmt_score(score: Decimal) -> str:
    integral = score.to_integral_value()
    if score == integral:
        return str(int(integral))
    return fmt_number(score, 1)


def display_name(symbol: str, asset_type: str) -> str:
    if symbol == SILVER_SYMBOL or asset_type == "commodity":
        return "Gümüş"
    if asset_type == "crypto":
        return symbol.split("/")[0]
    return symbol.removesuffix(".IS")


def fmt_price(price: Decimal, asset_type: str) -> str:
    if asset_type == "crypto":
        if price >= 100:
            decimals = 2
        elif price >= 1:
            decimals = 4
        else:
            decimals = 8
        return fmt_number(price, decimals, trim=True) + " TL"
    return fmt_number(price, 2) + " TL"


def fmt_quantity(quantity: Decimal, asset_type: str, symbol: str) -> str:
    if asset_type == "stock":
        return f"{int(quantity)} lot"
    if asset_type == "commodity":
        return fmt_number(quantity, 4, trim=True) + " gram"
    coin = symbol.split("/")[0]
    return fmt_number(quantity, 8, trim=True) + f" {coin}"


def reason_text(rules: list[str]) -> str:
    labels = [RULE_LABELS_TR[name] for name in _POSITIVE_RULES if name in rules]
    if "near_52w_low" in rules:
        labels.append(RULE_LABELS_TR["near_52w_low"])
    return ", ".join(labels)


def split_message(text: str, limit: int = TELEGRAM_MAX_CHARS) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    current = ""
    for line in text.split("\n"):
        pieces = [line[index : index + limit] for index in range(0, len(line), limit)] or [""]
        for piece in pieces:
            candidate = piece if not current else current + "\n" + piece
            if len(candidate) <= limit:
                current = candidate
                continue
            if current:
                parts.append(current)
            current = piece
    if current:
        parts.append(current)
    return parts


def _warning_noun(title: str) -> str:
    if title == "BIST":
        return "hissede"
    if title == "Kripto":
        return "kriptoda"
    return "varlıkta"


def _warning_rows(warnings: list[dict], *, scanned: int, title: str) -> list[str]:
    grouped: dict[str, list[str]] = {}
    for item in warnings:
        grouped.setdefault(str(item.get("message", "")), []).append(str(item.get("symbol", "?")))
    total = scanned if scanned > 0 else len(warnings)
    shared: set[str] = set()
    rows: list[str] = []
    if total > 0:
        for message, symbols in grouped.items():
            if len(symbols) * 2 > total:
                shared.add(message)
                rows.append(f"- {len(symbols)}/{total} {_warning_noun(title)} {message}")
    for item in warnings:
        message = str(item.get("message", ""))
        if message in shared:
            continue
        rows.append(f"- {item.get('symbol', '?')}: {message}")
    return rows


def _warning_block(warnings: list[dict], *, scanned: int = 0, title: str = "") -> str:
    if not warnings:
        return ""
    rows = _warning_rows(warnings, scanned=scanned, title=title)
    shown = rows[:TELEGRAM_ERROR_LINE_LIMIT]
    hidden = len(rows) - len(shown)
    if hidden > 0:
        shown.append(f"- ve {hidden} uyarı daha")
    return "\n\n🔎 Veri uyarıları\n" + "\n".join(shown)


def health_line(*, scanned: int, warnings: int, errors: int, elapsed_seconds: int) -> str:
    return (
        f"✅ {scanned} varlık tarandı | {warnings} veri uyarısı | "
        f"{errors} hata | {elapsed_seconds} sn"
    )


def _error_block(errors: list[dict]) -> str:
    if not errors:
        return ""
    shown = errors[:TELEGRAM_ERROR_LINE_LIMIT]
    rows = [f"- {item.get('symbol', '?')}: {item.get('message', '')}" for item in shown]
    hidden = len(errors) - len(shown)
    if hidden > 0:
        rows.append(f"- ve {hidden} hata daha")
    return "\n\n⚠️ Hatalar\n" + "\n".join(rows)


def _unsaved_line(symbols: list[str]) -> str:
    if not symbols:
        return ""
    return f"⚠️ {len(symbols)} sinyal bulundu ama kaydedilemedi: {', '.join(symbols)}"


EXPIRED_TEXT = "⏳ Cevap verilmedi, almadın sayıldı, takipte"


def portfolio_inconsistency_line(names: list[str]) -> str:
    if not names:
        return ""
    return "⚠️ Portföy tutarsızlığı: " + ", ".join(names)


def decision_keyboard(signal_id: int) -> dict:
    def button(label: str, code: str) -> dict:
        data = f"d:{signal_id}:{code}"
        return {"text": label, "callback_data": data}

    return {
        "inline_keyboard": [[
            button("✅ Aldım", "b"),
            button("✏️ Farklı aldım", "f"),
            button("❌ Almadım", "s"),
        ]]
    }


def late_keyboard(signal_id: int) -> dict:
    return {
        "inline_keyboard": [[
            {"text": "✏️ Aslında karar verdim", "callback_data": f"d:{signal_id}:l"},
        ]]
    }


def undo_keyboard(signal_id: int) -> dict:
    return {
        "inline_keyboard": [[
            {"text": "↩️ Kararı değiştir", "callback_data": f"d:{signal_id}:u"},
        ]]
    }


def build_signal_message(line: SignalLine) -> str:
    name = display_name(line.symbol, line.asset_type)
    rows = [
        f"#{line.signal_id} {name} | Puan {fmt_score(line.score)}",
        (
            "Fiyat: "
            f"{fmt_price(line.price, line.asset_type)} | "
            f"Öneri: {fmt_quantity(line.quantity, line.asset_type, line.symbol)} "
            f"({fmt_try(line.spent_try)})"
        ),
        f"Stop: {fmt_price(line.stop_price, line.asset_type)}",
        f"Sebep: {reason_text(line.rules)}",
    ]
    if line.low_confidence:
        rows.append("Düşük güvenli veri")
    return "\n".join(rows)


def build_scan_summary(
    *,
    title: str,
    when: datetime,
    budget: Decimal,
    signal_count: int,
    skipped_short: int,
    errors: list[dict],
    warnings: list[dict] | None = None,
    health: str | None = None,
    unsaved: list[str] | None = None,
    inconsistencies: list[str] | None = None,
    scanned: int = 0,
    manual: bool = False,
) -> str:
    stamp = when.strftime("%d.%m.%Y %H:%M")
    header = _manual_header(f"📊 Günlük Tarama ({title}) | {stamp}", manual)
    notes = _warning_block(warnings or [], scanned=scanned, title=title) + _error_block(errors)
    if health:
        notes += "\n" + health
    failed = _unsaved_line(unsaved or [])
    clash = portfolio_inconsistency_line(inconsistencies or [])
    rows = [header, f"Bütçe: {fmt_try(budget)}", f"Sinyal: {signal_count}"]
    if clash:
        rows.append(clash)
    if signal_count == 0:
        rows.append(failed or "Bugün kriterlere uyan fırsat yok.")
    elif failed:
        rows.append(failed)
    if skipped_short:
        rows.append(f"Kısa geçmiş nedeniyle atlanan: {skipped_short}")
    rows.append("⚠️ Yatırım tavsiyesi değildir.")
    return "\n".join(rows) + notes


def build_scan_message(
    *,
    title: str,
    when: datetime,
    budget: Decimal,
    lines: list[SignalLine],
    skipped_short: int,
    errors: list[dict],
    warnings: list[dict] | None = None,
    health: str | None = None,
    unsaved: list[str] | None = None,
) -> str:
    summary = build_scan_summary(
        title=title,
        when=when,
        budget=budget,
        signal_count=len(lines),
        skipped_short=skipped_short,
        errors=errors,
        warnings=warnings,
        health=health,
        unsaved=unsaved,
    )
    if not lines:
        return summary
    details = [build_signal_message(line) for line in lines]
    return summary + "\n\n" + "\n\n".join(details)


def _horizon_label(asset_type: str, days: int) -> str:
    if asset_type == "crypto":
        return f"{days} gün"
    return f"{days} işlem günü"


def _manual_header(header: str, manual: bool) -> str:
    if not manual:
        return header
    return f"{header} (elle çalıştırma)"


def _shown_outcomes(lines: list[OutcomeLine]) -> list[OutcomeLine]:
    """Stop/gap ile kapanan sinyalin ara satırları, resmi satır da bu mesajdaysa gizlenir."""
    finals = {
        (line.signal_id, line.symbol)
        for line in lines
        if line.is_final and line.exit_reason in {"stop", "gap"}
    }
    return [
        line
        for line in lines
        if line.is_final or (line.signal_id, line.symbol) not in finals
    ]


def build_outcome_message(
    *,
    when: datetime,
    lines: list[OutcomeLine],
    errors: list[dict],
    manual: bool = False,
) -> str:
    stamp = when.strftime("%d.%m.%Y %H:%M")
    header = _manual_header(f"📈 Sonuç Özeti | {stamp}", manual)
    if not lines:
        return f"{header}\nBugün tamamlanan ölçüm yok." + _error_block(errors)
    blocks = [header, MEASURE_NOTE, ""]
    for line in _shown_outcomes(lines):
        name = display_name(line.symbol, line.asset_type)
        bench = "yok" if line.benchmark_return_pct is None else fmt_pct(line.benchmark_return_pct)
        label = _horizon_label(line.asset_type, line.horizon_days)
        if line.is_final:
            label = f"Resmi sonuç ({label})"
        else:
            label = f"{label} · ara ölçüm, resmi sonuç değil"
        blocks.append(f"{name} | {label}")
        if line.exit_reason != "horizon" or line.is_final:
            when_text = "" if line.exit_date is None else f", {line.exit_date.strftime('%d.%m.%Y')}"
            blocks.append(f"Çıkış: {_EXIT_LABELS.get(line.exit_reason, line.exit_reason)}{when_text}")
        blocks.append(f"Getiri: {fmt_pct(line.return_pct)} | Kıyas: {bench}")
        blocks.append(
            f"En yüksek: {fmt_pct(line.max_gain_pct)} | En düşük: {fmt_pct(line.max_drawdown_pct)}"
        )
        if line.is_final:
            extra = []
            if line.net_pnl_try is not None:
                extra.append(f"Alsaydın: {_signed_try(line.net_pnl_try)}")
            if line.deposit_return_pct is not None:
                extra.append(f"Mevduat: {fmt_pct(line.deposit_return_pct)}")
            if extra:
                blocks.append(" | ".join(extra))
        blocks.append(_verdict_line(line))
        blocks.append("")
    return "\n".join(blocks).rstrip() + _error_block(errors)


def _verdict_line(line: OutcomeLine) -> str:
    """Resmi sonuçta bugünkü hüküm; ara ölçümde yalnız şu anki durum (hesap değişmez)."""
    if line.is_final:
        return f"Sonuç: {'Başarılı' if line.is_success else 'Başarısız'}"
    if line.benchmark_return_pct is None:
        text = "Şu an kıyas yok"
    elif line.return_pct > line.benchmark_return_pct:
        text = "Şu an kıyasın üstünde"
    else:
        text = "Şu an kıyasın altında"
    if line.return_pct < 0:
        text += "; net getiri sıfırın altında"
    return text


def _signed_try(amount: Decimal) -> str:
    text = fmt_try(amount)
    return text if text.startswith("-") or amount == 0 else f"+{text}"


def build_restatement_message(lines: list[RestatedLine]) -> str:
    """Tek ölçüm tanımına geçişte eski rakamların yeni karşılığı. Bir kez gider."""
    blocks = [
        "📐 Ölçüm tanımı güncellendi",
        "Giriş artık sinyalden sonraki mumun açılışı; stop kuralı ve komisyon dahil.",
        "Eski rakamlar sinyal günü kapanışından ve komisyonsuzdu.",
        "",
    ]
    for line in lines:
        name = display_name(line.symbol, line.asset_type)
        label = _horizon_label(line.asset_type, line.horizon_days)
        blocks.append(
            f"{name} | {label}: eski {fmt_pct(line.old_return_pct)} → yeni {fmt_pct(line.new_return_pct)}"
        )
    return "\n".join(blocks)


def build_correction_message(lines: list[RestatedLine]) -> str:
    """Yahoo veri düzeltmesi resmi sonucu değiştirdiğinde; satır başına bir kez gider."""
    blocks = ["🔁 Sonuç düzeltildi (veri düzeltmesi)"]
    for line in lines:
        name = display_name(line.symbol, line.asset_type)
        blocks.append(
            f"{name} resmi sonuç: {fmt_pct(line.old_return_pct)} → {fmt_pct(line.new_return_pct)}"
        )
    blocks.append(MEASURE_NOTE)
    return "\n".join(blocks)


def send_messages(token: str, chat_id: str, texts: list[str], *, silent: bool = False) -> None:
    """silent: Telegram bildirimi sesiz gelir (disable_notification)."""
    send_outgoing(token, chat_id, [Outgoing(text=text, silent=silent) for text in texts])


def send_outgoing(
    token: str,
    chat_id: str,
    items: list[Outgoing],
    *,
    sent: list[Outgoing] | None = None,
) -> tuple[list[tuple[int, int]], list[int]]:
    """Butonlu sinyalin message_id değeri ve butonu kalkan kararlar.

    sent verilirse tamamı gönderilen her öğe sırayla eklenir; hata çıkarsa
    çağıran hangi öğelerin gitmediğini buradan bilir.
    """
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    edit_url = f"https://api.telegram.org/bot{token}/editMessageText"
    linked: list[tuple[int, int]] = []
    cleared: list[int] = []
    for item in items:
        if not item.text.strip():
            logger.info("Telegram: boş mesaj atlandı: %s", item.label)
            continue
        if item.edit_message_id is not None:
            _edit(edit_url, chat_id, item.edit_message_id, item.text, item.markup)
            logger.info("Telegram düzenlendi: %s, message_id=%s", item.label, item.edit_message_id)
            if item.clear_message_for is not None:
                cleared.append(item.clear_message_for)
            if sent is not None:
                sent.append(item)
            continue
        chunks = split_message(item.text)
        ids: list[int] = []
        for index, chunk in enumerate(chunks):
            markup = item.markup if index == len(chunks) - 1 else None
            message_id = _post(url, chat_id, chunk, markup, silent=item.silent)
            ids.append(message_id)
            if item.signal_id is not None and index == len(chunks) - 1:
                linked.append((item.signal_id, message_id))
        # Token ve chat id asla loglanmaz; yalnız etiket, parça sayısı, message_id.
        logger.info("Telegram gönderildi: %s, %s parça, message_id=%s", item.label, len(chunks), ids)
        if sent is not None:
            sent.append(item)
    return linked, cleared


def _call(method: str, url: str, payload: dict) -> dict:
    """Tek Telegram isteği. Her requests hatası (HTTP, zaman aşımı, bağlantı, JSON)
    adres içermeyen TelegramError'a çevrilir; zincir kesilir (from None) ki
    traceback eski, adresli hatayı basmasın. Yeniden deneme çağırandadır."""
    try:
        response = requests.post(url, json=payload, timeout=30)
    except requests.RequestException as exc:
        raise TelegramError(method, type(exc).__name__) from None
    try:
        response.raise_for_status()
    except requests.RequestException:
        status = getattr(response, "status_code", "?")
        raise TelegramError(method, f"HTTP {status}: {_description(response)}") from None
    try:
        body = response.json()
    except ValueError:
        raise TelegramError(method, "yanıt JSON değil") from None
    if not body.get("ok"):
        raise TelegramError(method, str(body.get("description", "Telegram hatası")))
    return body


def _description(response) -> str:
    try:
        return str(response.json().get("description", "Telegram hatası"))
    except Exception:
        return "Telegram hatası"


def _post(
    url: str,
    chat_id: str,
    text: str,
    reply_markup: dict | None = None,
    *,
    silent: bool = False,
) -> int:
    def call() -> int:
        payload: dict = {"chat_id": chat_id, "text": text}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        if silent:
            payload["disable_notification"] = True
        body = _call("sendMessage", url, payload)
        return int(body["result"]["message_id"])

    return with_retry(call)


def _edit(
    url: str,
    chat_id: str,
    message_id: int,
    text: str,
    reply_markup: dict | None = None,
) -> None:
    def call() -> None:
        _call(
            "editMessageText",
            url,
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "reply_markup": reply_markup or {"inline_keyboard": []},
            },
        )

    with_retry(call)
