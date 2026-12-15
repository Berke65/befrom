"""Haftalık yedek: slot, pg_dump, geri yükleme sayım kontrolü.

Bağlantı adresi ve şifre hiçbir zaman yazdırılmaz. pg_dump'a adres komut
satırından değil, yalnız alt sürecin ortam değişkenlerinden (PG*) verilir.

Kullanım (backup.yml):
  python -m src.jobs.backup claim
  python -m src.jobs.backup dump --pg-dump PATH --out FILE --counts FILE
  python -m src.jobs.backup verify --counts FILE
  python -m src.jobs.backup finish --status done|failed
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import parse_qsl, unquote, urlsplit

from src.jobs.calendar import TIMEZONE, parse_slot
from src.jobs.slots import resolve_invocation

CRITICAL_TABLES: tuple[str, ...] = (
    "signals",
    "price_history",
    "transactions",
    "signal_decisions",
    "paper_positions",
)

_POOLER_SUFFIX = "-pooler"


class BackupError(RuntimeError):
    pass


@dataclass(frozen=True)
class Target:
    host: str
    port: str
    user: str
    password: str
    dbname: str
    params: dict[str, str] = field(default_factory=dict)
    pooler: bool = False


def direct_host(host: str) -> tuple[str, bool]:
    """Neon pooler host'unu doğrudan host'a çevirir: ilk etiketteki '-pooler' atılır."""
    first, dot, rest = host.partition(".")
    if first.endswith(_POOLER_SUFFIX):
        return first[: -len(_POOLER_SUFFIX)] + dot + rest, True
    return host, False


def parse_target(url: str) -> Target:
    """DATABASE_URL'i çözer; pooler adresi doğrudan adrese çevrilir."""
    raw = url.strip()
    if not raw:
        raise BackupError("DATABASE_URL yok")
    parts = urlsplit(raw)
    scheme = parts.scheme.lower().split("+", 1)[0]
    if scheme not in {"postgres", "postgresql"}:
        raise BackupError("DATABASE_URL şeması postgresql değil")
    if not parts.hostname:
        raise BackupError("DATABASE_URL'de host yok")
    host, pooler = direct_host(parts.hostname)
    return Target(
        host=host,
        port=str(parts.port or 5432),
        user=unquote(parts.username or ""),
        password=unquote(parts.password or ""),
        dbname=unquote(parts.path.lstrip("/")),
        params=dict(parse_qsl(parts.query)),
        pooler=pooler,
    )


def libpq_env(target: Target, base: Mapping[str, str] | None = None) -> dict[str, str]:
    """pg_dump alt süreci için ortam. DATABASE_URL alt sürece geçmez."""
    env = {key: value for key, value in (base or {}).items() if key != "DATABASE_URL"}
    env.update(
        {
            "PGHOST": target.host,
            "PGPORT": target.port,
            "PGUSER": target.user,
            "PGPASSWORD": target.password,
            "PGDATABASE": target.dbname,
            "PGSSLMODE": target.params.get("sslmode", "require"),
        }
    )
    if "channel_binding" in target.params:
        env["PGCHANNELBINDING"] = target.params["channel_binding"]
    return env


def connect_kwargs(target: Target) -> dict[str, str]:
    kwargs = {
        "host": target.host,
        "port": target.port,
        "user": target.user,
        "password": target.password,
        "dbname": target.dbname,
        "sslmode": target.params.get("sslmode", "require"),
    }
    if "channel_binding" in target.params:
        kwargs["channel_binding"] = target.params["channel_binding"]
    return kwargs


def mask_lines(target: Target, original_host: str = "") -> list[str]:
    """GitHub Actions maskeleri. Bu satırlar logda görünmez; değerler sonrasında *** olur."""
    values = [target.password, target.host, original_host, target.user]
    seen: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return [f"::add-mask::{value}" for value in seen]


def backup_file_name(slot: str | None, now: datetime) -> str:
    """Tarih slotun TR tarihidir; slot yoksa (elle) bugünün TR tarihi."""
    if slot:
        _, planned = parse_slot(slot)
        day = planned.date()
    else:
        local = now.astimezone(TIMEZONE) if now.tzinfo else now.replace(tzinfo=TIMEZONE)
        day = local.date()
    return f"befrom-{day.isoformat()}.dump.gpg"


def client_major(version_text: str) -> int:
    match = re.search(r"\(PostgreSQL\)\s+(\d+)", version_text)
    if not match:
        raise BackupError(f"pg_dump sürümü okunamadı: {version_text.strip()[:80]}")
    return int(match.group(1))


def compare_counts(live: Mapping[str, int], restored: Mapping[str, int]) -> list[str]:
    """Tutmayan tablolar; boşsa tamam."""
    problems: list[str] = []
    for table in CRITICAL_TABLES:
        if table not in live:
            problems.append(f"{table}: canlı sayım yok")
        elif table not in restored:
            problems.append(f"{table}: geri yüklenende tablo yok")
        elif int(live[table]) != int(restored[table]):
            problems.append(f"{table}: canlı {live[table]} / geri yüklenen {restored[table]}")
    return problems


class _Cursor(Protocol):
    def fetchone(self) -> Any: ...


class Connection(Protocol):
    def execute(self, query: str) -> _Cursor: ...


Runner = Callable[[list[str], dict[str, str]], int]


def _subprocess_runner(command: list[str], env: dict[str, str]) -> int:
    return subprocess.run(command, env=env, check=False).returncode


def count_tables(conn: Connection) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in CRITICAL_TABLES:
        row = conn.execute(f'SELECT count(*) FROM public."{table}"').fetchone()
        counts[table] = int(row[0])
    return counts


def snapshot_dump(
    conn: Connection,
    command: list[str],
    env: dict[str, str],
    run: Runner = _subprocess_runner,
) -> dict[str, int]:
    """Sayımlar ve pg_dump aynı snapshot'tan.

    conn autocommit'tir; işlem burada açıkça açılır. Dışa aktarılan snapshot
    yalnız bu işlem açıkken geçerlidir, bu yüzden işlem pg_dump alt süreci
    bitene kadar açık kalır. pg_dump başarısızsa işlem geri alınır ve hata fırlar.
    """
    conn.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
    try:
        snapshot = str(conn.execute("SELECT pg_export_snapshot()").fetchone()[0])
        counts = count_tables(conn)
        code = run([*command, f"--snapshot={snapshot}"], env)
        if code != 0:
            raise BackupError(f"pg_dump başarısız (çıkış kodu {code})")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
    return counts


def _output(name: str, value: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT", "").strip()
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"{name}={value}\n")


def _resolve_slot(now: datetime) -> tuple[str | None, bool]:
    return resolve_invocation(
        os.getenv("SCAN_EVENT", ""),
        os.getenv("SCAN_SCHEDULE", ""),
        os.getenv("SCAN_SLOT", ""),
        now,
    )


def cmd_claim() -> int:
    from src.db.repository import Repository
    from src.db.session import session_scope

    now = datetime.now(TIMEZONE)
    slot, manual = _resolve_slot(now)
    if slot and not slot.startswith("backup "):
        raise BackupError(f"Yedek slotu değil: {slot}")
    _output("file", backup_file_name(slot, now))
    if manual or not slot:
        print("elle çalıştırma, slot yok", flush=True)
        _output("slot", "")
        _output("run", "true")
        return 0
    with session_scope() as session:
        claimed = Repository(session).claim_slot(slot)
    if not claimed:
        print(f"slot={slot} başka çalışmada ya da bitmiş, yedek atlandı", flush=True)
        _output("slot", "")
        _output("run", "false")
        return 0
    print(f"slot={slot} alındı", flush=True)
    _output("slot", slot)
    _output("run", "true")
    return 0


def cmd_finish(status: str) -> int:
    slot = os.getenv("BACKUP_SLOT", "").strip()
    if not slot:
        print("slot yok, durum yazılmadı", flush=True)
        return 0
    from src.db.repository import Repository
    from src.db.session import session_scope

    with session_scope() as session:
        Repository(session).set_slot_status(slot, status)
    print(f"slot={slot} {status}", flush=True)
    return 0


def cmd_dump(pg_dump: str, out: Path, counts_path: Path) -> int:
    import psycopg

    raw = os.getenv("DATABASE_URL", "")
    original_host = urlsplit(raw.strip()).hostname or ""
    target = parse_target(raw)
    for line in mask_lines(target, original_host):
        print(line, flush=True)
    print(f"pooler={'true' if target.pooler else 'false'} (doğrudan adres kullanılıyor)", flush=True)

    version = subprocess.run([pg_dump, "--version"], capture_output=True, text=True, check=True)
    client = client_major(version.stdout)
    env = libpq_env(target, os.environ)
    command = [pg_dump, "--format=custom", "--no-password", f"--file={out}"]
    with psycopg.connect(**connect_kwargs(target), autocommit=True) as conn:
        server_num = int(conn.execute("SHOW server_version_num").fetchone()[0])
        server = server_num // 10000
        print(f"pg_dump istemci={client} sunucu={server} ({server_num})", flush=True)
        if client != server:
            raise BackupError(f"pg_dump {client} ile sunucu {server} uyumsuz")
        counts = snapshot_dump(conn, command, env)
    counts_path.write_text(json.dumps(counts), encoding="utf-8")
    size_mb = out.stat().st_size / (1024 * 1024)
    print(f"dump boyutu={size_mb:.2f} MB", flush=True)
    for table, value in counts.items():
        print(f"canlı {table}={value}", flush=True)
    return 0


def cmd_verify(counts_path: Path) -> int:
    import psycopg

    url = os.getenv("RESTORE_URL", "").strip()
    if not url:
        raise BackupError("RESTORE_URL yok")
    live = json.loads(counts_path.read_text(encoding="utf-8"))
    with psycopg.connect(url, autocommit=True) as conn:
        restored = count_tables(conn)
    for table in CRITICAL_TABLES:
        print(f"{table}: canlı {live.get(table)} / geri yüklenen {restored.get(table)}", flush=True)
    problems = compare_counts(live, restored)
    if problems:
        for line in problems:
            print(f"TUTMADI {line}", flush=True)
        return 1
    print("geri yükleme tamam: sayımlar tuttu", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Haftalık yedek")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("claim")
    finish = sub.add_parser("finish")
    finish.add_argument("--status", required=True, choices=["done", "failed"])
    dump = sub.add_parser("dump")
    dump.add_argument("--pg-dump", required=True)
    dump.add_argument("--out", required=True, type=Path)
    dump.add_argument("--counts", required=True, type=Path)
    verify = sub.add_parser("verify")
    verify.add_argument("--counts", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.command == "claim":
        return cmd_claim()
    if args.command == "finish":
        return cmd_finish(args.status)
    if args.command == "dump":
        return cmd_dump(args.pg_dump, args.out, args.counts)
    return cmd_verify(args.counts)


if __name__ == "__main__":
    sys.exit(main())
