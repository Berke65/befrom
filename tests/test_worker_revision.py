"""Worker'ın beklediği şema ile alembic head aynı kalır."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def test_worker_revision_matches_alembic_head() -> None:
    head = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
    source = Path("worker/src/revision.ts").read_text(encoding="utf-8")
    assert f'export const EXPECTED_REVISION = "{head}";' in source
