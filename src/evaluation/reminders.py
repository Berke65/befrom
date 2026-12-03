"""Cevaplanmayan karar: bir gün sonra tek hatırlatma, üç gün sonra süre aşımı.

Hisse ve gümüşte gün, seans günüdür. Kriptoda takvim günüdür.
İkisi birden tutuyorsa süre aşımı kazanır.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from src.db.repository import asset_type_value, utcnow
from src.notify.telegram import (
    EXPIRED_TEXT,
    Outgoing,
    decision_keyboard,
    display_name,
    late_keyboard,
)
from src.validation.calendar import add_sessions

LATE_DECISION_DAYS = 7


def decision_action(signal_date: date, asset_type: str, today: date) -> str | None:
    if asset_type == "crypto":
        if today >= signal_date + timedelta(days=3):
            return "expire"
        if today >= signal_date + timedelta(days=1):
            return "remind"
        return None
    if today >= add_sessions(signal_date, 3):
        return "expire"
    if today >= add_sessions(signal_date, 1):
        return "remind"
    return None


def follow_pending_decisions(repo: object, today: date) -> list[Outgoing]:
    messages: list[Outgoing] = []
    for decision, signal in repo.list_pending_decisions():
        asset_type = asset_type_value(signal.asset.asset_type)
        action = decision_action(signal.signal_date, asset_type, today)
        if action == "expire":
            repo.expire_decision(signal.id)
            if decision.telegram_message_id is not None:
                messages.append(
                    Outgoing(
                        text=EXPIRED_TEXT,
                        edit_message_id=decision.telegram_message_id,
                        markup=late_keyboard(signal.id),
                    )
                )
            continue
        if action == "remind" and decision.reminder_sent_at is None:
            repo.mark_reminder_sent(signal.id, utcnow())
            name = display_name(signal.asset.symbol, asset_type)
            messages.append(
                Outgoing(
                    text=f"#{signal.id} {name} için kararını vermedin",
                    markup=decision_keyboard(signal.id),
                )
            )
    messages.extend(close_late_buttons(repo, utcnow()))
    return messages


def close_late_buttons(repo: object, now: datetime) -> list[Outgoing]:
    """Geç karar butonu, süre aşımından 7 gün sonra kalkar."""
    messages: list[Outgoing] = []
    horizon = timedelta(days=LATE_DECISION_DAYS)
    for decision, signal in repo.list_expired_decisions():
        if decision.telegram_message_id is None or decision.decided_at is None:
            continue
        if now < decision.decided_at + horizon:
            continue
        messages.append(
            Outgoing(
                text=EXPIRED_TEXT,
                edit_message_id=decision.telegram_message_id,
                clear_message_for=signal.id,
            )
        )
    return messages
