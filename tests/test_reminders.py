"""Hatırlatma bir kez gider. Süre dolunca eski mesaj düzeltilir, hatırlatma gitmez."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from src.config import TIMEZONE
from src.data.types import Candle
from src.db.models import AssetType
from src.evaluation.reminders import EXPIRED_TEXT, decision_action, follow_pending_decisions
from src.jobs.runner import _evaluate
from src.notify.telegram import Outgoing, send_outgoing
from src.validation.calendar import add_sessions, is_session_day
from tests.memory_repository import MemoryRepository


def test_republic_day_is_not_counted_as_a_session() -> None:
    holiday = date(2026, 10, 29)
    assert not is_session_day(holiday)
    assert add_sessions(date(2026, 10, 28), 1) == date(2026, 10, 30)
    assert decision_action(date(2026, 10, 28), "stock", holiday) is None
    assert decision_action(date(2026, 10, 28), "commodity", date(2026, 10, 30)) == "remind"


def test_crypto_uses_calendar_days_including_the_weekend() -> None:
    friday = date(2026, 12, 4)
    assert decision_action(friday, "crypto", friday + timedelta(days=1)) == "remind"
    assert decision_action(friday, "stock", friday + timedelta(days=1)) is None
    assert decision_action(friday, "crypto", friday + timedelta(days=3)) == "expire"


def test_three_sessions_expire_instead_of_reminding() -> None:
    start = date(2026, 12, 3)
    assert decision_action(start, "stock", add_sessions(start, 1)) == "remind"
    assert decision_action(start, "stock", add_sessions(start, 2)) == "remind"
    assert decision_action(start, "stock", add_sessions(start, 3)) == "expire"


def _pending(signal_date: date, *, asset_type: AssetType = AssetType.stock, message_id: int | None = 15):
    repo = MemoryRepository()
    symbol = "BTC/TRY" if asset_type == AssetType.crypto else "AHGAZ.IS"
    asset = repo.add_asset(symbol=symbol, name=symbol, asset_type=asset_type)
    signal_id = repo.create_signal(
        asset_id=asset.id,
        signal_date=signal_date,
        price=Decimal("100"),
        total_score=Decimal("6"),
        triggered_rules=[],
        indicators_snapshot={"close": 100},
        suggested_amount_try=Decimal("1000"),
        suggested_quantity=Decimal("10"),
        suggested_stop_price=Decimal("90"),
    )
    assert signal_id is not None
    repo.open_pending_decision(signal_id)
    if message_id is not None:
        repo.set_decision_message(signal_id, message_id)
    return repo, signal_id


def test_reminder_is_sent_once_with_the_same_three_buttons() -> None:
    start = date(2026, 12, 3)
    repo, signal_id = _pending(start)
    today = add_sessions(start, 1)
    notes = follow_pending_decisions(repo, today)
    assert notes[0].text == f"#{signal_id} AHGAZ için kararını vermedin"
    assert [item["callback_data"] for item in notes[0].markup["inline_keyboard"][0]] == [
        f"d:{signal_id}:b",
        f"d:{signal_id}:f",
        f"d:{signal_id}:s",
    ]
    assert repo.decisions[0].status == "pending"
    assert repo.decisions[0].reminder_sent_at is not None
    assert follow_pending_decisions(repo, today) == []


def test_expiry_keeps_a_late_decision_button_for_seven_days() -> None:
    start = date(2026, 12, 3)
    repo, signal_id = _pending(start, message_id=77)
    notes = follow_pending_decisions(repo, add_sessions(start, 3))
    assert repo.decisions[0].status == "expired"
    assert repo.decisions[0].reminder_sent_at is None
    assert repo.decisions[0].decided_at is not None
    assert notes[0].text == EXPIRED_TEXT
    assert notes[0].edit_message_id == 77
    assert notes[0].markup["inline_keyboard"][0][0]["callback_data"] == f"d:{signal_id}:l"
    repo.decisions[0].decided_at = datetime.now(UTC) - timedelta(days=6)
    assert follow_pending_decisions(repo, date(2026, 12, 20)) == []


def test_late_button_is_removed_after_seven_days() -> None:
    start = date(2026, 12, 3)
    repo, signal_id = _pending(start, message_id=77)
    follow_pending_decisions(repo, add_sessions(start, 3))
    repo.decisions[0].decided_at = datetime.now(UTC) - timedelta(days=8)
    notes = follow_pending_decisions(repo, date(2026, 12, 20))
    assert notes == [
        Outgoing(text=EXPIRED_TEXT, edit_message_id=77, clear_message_for=signal_id)
    ]


def test_expiry_without_a_message_id_only_closes_the_decision() -> None:
    start = date(2026, 12, 1)
    repo, _signal_id = _pending(start, asset_type=AssetType.crypto, message_id=None)
    assert follow_pending_decisions(repo, date(2026, 12, 4)) == []
    assert repo.decisions[0].status == "expired"


def test_evaluate_includes_a_due_reminder(monkeypatch) -> None:
    start = date(2026, 12, 3)
    moment = datetime(2026, 12, 4, 19, 0, tzinfo=TIMEZONE)
    repo, signal_id = _pending(start)
    repo.add_asset(
        symbol="XU100.IS",
        name="BIST 100",
        asset_type=AssetType.stock,
        is_active=False,
        is_benchmark=True,
    )
    price = Decimal("100")
    bar = Candle(
        date=date(2026, 12, 4),
        open=price,
        high=price,
        low=price,
        close=price,
        volume=Decimal("1"),
    )

    def collect(_targets: object) -> tuple[dict, list, dict]:
        return {"AHGAZ.IS": [bar], "XU100.IS": [bar]}, [], {}

    monkeypatch.setattr("src.jobs.runner.collect_prices", collect)
    stats = _evaluate(repo, now=moment)
    assert stats.created == 0
    assert stats.outgoing[0].text == f"#{signal_id} AHGAZ için kararını vermedin"


def test_expired_message_drops_the_buttons(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []

    class _Response:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"ok": True, "result": {"message_id": 1}}

    def fake_post(url, json, timeout):
        calls.append((url, json))
        return _Response()

    monkeypatch.setattr("src.notify.telegram.requests.post", fake_post)
    send_outgoing("token", "1", [Outgoing(text=EXPIRED_TEXT, edit_message_id=77)])
    url, payload = calls[0]
    assert url.endswith("/editMessageText")
    assert payload["message_id"] == 77
    assert payload["text"] == EXPIRED_TEXT
    assert payload["reply_markup"] == {"inline_keyboard": []}
