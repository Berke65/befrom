"""Kodun beklediği alembic revizyonu. Migration yalnızca deploy işinde uygulanır."""

from __future__ import annotations

from alembic.config import Config
from alembic.script import ScriptDirectory

SCHEMA_SKIP_TEXT = "şema güncel değil, iş atlandı"


def code_revision() -> str:
    head = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
    if not head:
        raise RuntimeError("alembic head yok")
    return head


def schema_matches(found: str | None, expected: str) -> bool:
    return found == expected
