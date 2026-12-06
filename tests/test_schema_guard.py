"""Şema uyuşmazsa tarama başlamaz, slot alınmaz."""

from src.db.schema_guard import SCHEMA_SKIP_TEXT, schema_matches
from src.jobs.runner import run


class _Session:
    def close(self) -> None:
        return None

    def commit(self) -> None:
        raise AssertionError("şema uyuşmazken kayıt yazılmamalı")

    def rollback(self) -> None:
        return None


class _Repo:
    def __init__(self, _session: _Session) -> None:
        self.claimed = False

    def alembic_revision(self) -> str:
        return "0005_report"

    def claim_slot(self, _slot: str) -> bool:
        self.claimed = True
        raise AssertionError("slot alınmamalı")


def test_mismatch_is_rejected() -> None:
    assert schema_matches(None, "0006_slots") is False
    assert schema_matches("0005_report", "0006_slots") is False
    assert schema_matches("0006_slots", "0006_slots") is True


def test_stale_schema_skips_the_job_without_taking_the_slot(monkeypatch) -> None:
    sent: list[str] = []
    pings: list[str] = []

    monkeypatch.setattr("src.jobs.runner.get_session_factory", lambda: (lambda: _Session()))
    monkeypatch.setattr("src.jobs.runner.Repository", _Repo)
    monkeypatch.setattr("src.jobs.runner.code_revision", lambda: "0006_slots")
    monkeypatch.setattr("src.jobs.runner.get_settings", lambda: type("S", (), {
        "telegram_token": "token",
        "telegram_chat_id": "1",
    })())
    monkeypatch.setattr(
        "src.jobs.runner.send_messages",
        lambda _token, _chat, texts: sent.extend(texts),
    )
    monkeypatch.setattr(
        "src.jobs.runner.ping_mode",
        lambda mode, event, _urls: pings.append(f"{mode}:{event}"),
    )

    status = run("crypto", slot="crypto 2026-12-05 21:00")

    assert status == "success"
    assert sent == [SCHEMA_SKIP_TEXT]
    assert pings == []
