"""Telegram Bot API. Mesajlar düz metindir ve 4096 karakterde bölünür."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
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

_POSITIVE_RULES = tuple(name for name in RULE_NAMES if name != "near_52w_low")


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


def _warning_block(warnings: list[dict]) -> str:
    if not warnings:
        return ""
    shown = warnings[:TELEGRAM_ERROR_LINE_LIMIT]
    rows = [f"- {item.get('symbol', '?')}: {item.get('message', '')}" for item in shown]
    hidden = len(warnings) - len(shown)
    if hidden > 0:
        rows.append(f"- ve {hidden} uyarı daha")
    return "\n\n🔎 Veri uyarıları\n" + "\n".join(rows)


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
    stamp = when.strftime("%d.%m.%Y %H:%M")
    header = f"📊 Günlük Tarama ({title}) | {stamp}"
    notes = _warning_block(warnings or []) + _error_block(errors)
    if health:
        notes += "\n" + health
    failed = _unsaved_line(unsaved or [])
    if not lines:
        if failed:
            body = f"{header}\n{failed}\n⚠️ Yatırım tavsiyesi değildir."
        else:
            body = f"{header}\nBugün kriterlere uyan fırsat yok.\n⚠️ Yatırım tavsiyesi değildir."
        if skipped_short:
            body += f"\nKısa geçmiş nedeniyle atlanan: {skipped_short}"
        return body + notes

    blocks = [header, f"Bütçe: {fmt_try(budget)}", ""]
    for index, line in enumerate(lines, start=1):
        blocks.append(
            f"{index}) {display_name(line.symbol, line.asset_type)} | Puan {fmt_score(line.score)}"
        )
        blocks.append(
            "Fiyat: "
            f"{fmt_price(line.price, line.asset_type)} | "
            f"Öneri: {fmt_quantity(line.quantity, line.asset_type, line.symbol)} "
            f"({fmt_try(line.spent_try)})"
        )
        blocks.append(f"Stop: {fmt_price(line.stop_price, line.asset_type)}")
        blocks.append(f"Sebep: {reason_text(line.rules)}")
        blocks.append("")
    spent = sum((line.spent_try for line in lines), Decimal("0"))
    leftover = budget - spent
    blocks.append(f"Toplam: {fmt_try(spent)} | Kalan: {fmt_try(leftover)}")
    if skipped_short:
        blocks.append(f"Kısa geçmiş nedeniyle atlanan: {skipped_short}")
    if failed:
        blocks.append(failed)
    blocks.append("⚠️ Yatırım tavsiyesi değildir.")
    return "\n".join(blocks) + notes


def _horizon_label(asset_type: str, days: int) -> str:
    if asset_type == "crypto":
        return f"{days} gün"
    return f"{days} işlem günü"


def build_outcome_message(*, when: datetime, lines: list[OutcomeLine], errors: list[dict]) -> str:
    stamp = when.strftime("%d.%m.%Y %H:%M")
    if not lines:
        return f"📈 Sonuç Özeti | {stamp}\nBugün tamamlanan ölçüm yok." + _error_block(errors)
    blocks = [f"📈 Sonuç Özeti | {stamp}", ""]
    for line in lines:
        name = display_name(line.symbol, line.asset_type)
        bench = "yok" if line.benchmark_return_pct is None else fmt_pct(line.benchmark_return_pct)
        verdict = "Başarılı" if line.is_success else "Başarısız"
        blocks.append(f"{name} | {_horizon_label(line.asset_type, line.horizon_days)}")
        blocks.append(f"Getiri: {fmt_pct(line.return_pct)} | Kıyas: {bench}")
        blocks.append(
            f"En yüksek: {fmt_pct(line.max_gain_pct)} | En düşük: {fmt_pct(line.max_drawdown_pct)}"
        )
        blocks.append(f"Sonuç: {verdict}")
        blocks.append("")
    return "\n".join(blocks).rstrip() + _error_block(errors)


def send_messages(token: str, chat_id: str, texts: list[str]) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for text in texts:
        if not text.strip():
            continue
        for chunk in split_message(text):
            _post(url, chat_id, chunk)


def _post(url: str, chat_id: str, text: str) -> None:
    def call() -> None:
        response = requests.post(url, json={"chat_id": chat_id, "text": text}, timeout=30)
        response.raise_for_status()
        body = response.json()
        if not body.get("ok"):
            raise RuntimeError(str(body.get("description", "Telegram hatası")))

    with_retry(call)
