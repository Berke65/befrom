"""v2 kilidinin ek GitHub okuması: bir denemenin kendisi ve iş/adım listesi (D4c).

v1 okuyucusu (src/backtest/github.py) değişmez; onun get ve sayfalı okumasını kullanır (yalnız
GITHUB_TOKEN, actions: read; workflow'un mevcut izni yeter). Okunan her alan eksiksiz ve doğru
türde olmalı; değilse Undetermined (kilit "durum belirlenemedi → RET" sayar).

Uç noktalar:
  GET /repos/{depo}/actions/runs/{koşu}/attempts/{deneme}        deneme (durum, sonuç, commit, workflow)
  GET /repos/{depo}/actions/runs/{koşu}/attempts/{deneme}/jobs   işler ve adımları (sayfalı)
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from src.backtest.lock import Undetermined

_SHA = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class Step:
    name: str
    status: str
    conclusion: str | None


@dataclass(frozen=True)
class JobDetail:
    name: str
    status: str
    conclusion: str | None
    steps: tuple[Step, ...]


@dataclass(frozen=True)
class AttemptDetail:
    run_id: int
    run_attempt: int
    title: str
    head_sha: str
    path: str
    status: str
    conclusion: str | None
    jobs: tuple[JobDetail, ...]


def _text(raw: dict, key: str, where: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value:
        raise Undetermined(f"{where}: '{key}' okunamadı")
    return value


def _optional(raw: dict, key: str, where: str) -> str | None:
    if key not in raw:
        raise Undetermined(f"{where}: '{key}' yok")
    value = raw[key]
    if value is not None and not isinstance(value, str):
        raise Undetermined(f"{where}: '{key}' okunamadı")
    return value


def _int(raw: dict, key: str, where: str) -> int:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise Undetermined(f"{where}: '{key}' okunamadı")
    return value


def parse_attempt(raw: dict, jobs: list[dict], run_id: int, attempt: int) -> AttemptDetail:
    """API cevaplarından deneme. Eksik, yanlış türde ya da başka koşuya ait alan → Undetermined."""
    where = f"koşu {run_id}/{attempt}"
    if not isinstance(raw, dict) or not isinstance(jobs, list):
        raise Undetermined(f"{where}: cevap okunamadı")
    if _int(raw, "id", where) != run_id or _int(raw, "run_attempt", where) != attempt:
        raise Undetermined(f"{where}: cevap başka bir denemeye ait")
    head = _text(raw, "head_sha", where)
    if not _SHA.fullmatch(head):
        raise Undetermined(f"{where}: commit okunamadı")
    parsed = []
    for job in jobs:
        if not isinstance(job, dict):
            raise Undetermined(f"{where}: iş okunamadı")
        if _int(job, "run_id", where) != run_id or _int(job, "run_attempt", where) != attempt:
            raise Undetermined(f"{where}: iş başka bir denemeye ait")
        steps = job.get("steps")
        if not isinstance(steps, list) or not all(isinstance(s, dict) for s in steps):
            raise Undetermined(f"{where}: '{job.get('name')}' işinin adımları okunamadı")
        parsed.append(JobDetail(
            _text(job, "name", where), _text(job, "status", where), _optional(job, "conclusion", where),
            tuple(Step(_text(s, "name", where), _text(s, "status", where), _optional(s, "conclusion", where))
                  for s in steps),
        ))
    return AttemptDetail(
        run_id=run_id, run_attempt=attempt, title=_text(raw, "display_title", where), head_sha=head,
        path=_text(raw, "path", where).split("@", 1)[0], status=_text(raw, "status", where),
        conclusion=_optional(raw, "conclusion", where), jobs=tuple(parsed),
    )


def read_attempt_detail(api, run_id: int, attempt: int) -> AttemptDetail:
    """api: v1 src.backtest.github.Api (get ve sayfalı okuma; eksik sayfa → ApiError)."""
    run_id, attempt = int(run_id), int(attempt)
    raw = api.get(f"actions/runs/{run_id}/attempts/{attempt}")
    jobs = api._pages(f"actions/runs/{run_id}/attempts/{attempt}/jobs", "jobs")  # noqa: SLF001 - v1 değişmez
    return parse_attempt(raw, jobs, run_id, attempt)
