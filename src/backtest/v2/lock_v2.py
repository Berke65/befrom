"""v2 dondurma kaydı ve tek koşu kilidi (docs/BACKTEST_V2.md §2.1, §14). v1 kilidinden ayrı.

Belge bağlayıcıdır; burada yalnız uygulanır. Durum belirlenemezse (API hatası, eksik sayfa,
okunamayan deneme kaydı, git cevabı) RET.

- Kayıt (backtest/v2/frozen.json, D5'te yazılır): v1 dondurma koşusu 51931110484, artifact
  backtest-frozen, paket özeti ve 115 dosya özeti (v1 backtest/frozen.json ile aynı), belge
  özeti (docs/BACKTEST_V2.md git blob'u), parametre özeti ve kural parmak izi.
- Koşu türü koşu adından (v1 lock.run_kind): "PROVA - " prova, "RAPOR - " yalnız rapor; diğer
  HER ad gerçek. Prova kilide girmez.
- Hüküm üretilmiş sayılır: prova olmayan bir v2 koşusunun herhangi bir denemesinde "hukum"
  işi başarılı YA DA adı "backtest-v2-hukum-" ile başlayan bir artifact var (süresi dolmuş,
  iş sonradan düşmüş olsa da) YA DA backtest/v2/LOCK.json var. Sonra hesap yapan gerçek
  koşu reddedilir.
- Her gerçek denemede paket özeti, parametre özeti ve kural parmak izi ilk doğrulanmış
  denemeyle (ve kayıtla) aynı olmalı.
- Kod dondurma: dondurma commit'i frozen.json'ın eklendiği commit (tek ebeveynli, yalnız bu
  dosyayı değiştirir); ondan sonra yalnız bu dosya değişebilir. Kod hatası istisnası: src/backtest/v2/**, tests/** ve
  backtest/v2/fixes.json, düşen deneme fixes.json'da kayıtlıysa. Düşen deneme doğrulanmış bir deneme
  kaydına aittir YA DA (D4c) kayıttan önce düşmüştür ve check_unrecorded_fix'in a-f şartlarının hepsini
  sağlar. Yeni dondurma yolu yoktur (frozen.json ikinci kez eklenemez).
- Paket sürümleri (requirements-backtest-v2.txt): guard, hukum ve kayit hesaptan önce denetler.
- Son tarih: gerçek koşu (hesap yapan her deneme) en geç 28.02.2027 (Türkiye günü). v1 paket
  artifact'ı yoksa ya da süresi dolmuşsa DUR, karar kullanıcıda.

Bütün kontroller paket indirilmeden ve açılmadan önce yapılır (guard ve hukum işlerinin
"Kilit" adımı). Paketin kendisi sonra src.backtest.v2.run attempt ile doğrulanır; doğrulamada
duran deneme kayıt yüklemediği için deneme sayılmaz (§2.1).
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from src.backtest.lock import Artifact, AttemptRecord, Run, Undetermined, run_kind
from src.backtest.v2.github_v2 import AttemptDetail, read_attempt_detail

SOURCE_RUN_ID = 51931110484
SOURCE_ARTIFACT = "backtest-frozen"
SOURCE_WORKFLOW = ".github/workflows/backtest_freeze.yml"
BUNDLE_SHA = "6afd7489927b0ff9bb9e66fecb09a8f09b13c6326a24bee1a3704ac196445a67"
FILE_COUNT = 115
CUTOFF = "2026-12-22"
CONFIRMATION = f"GERCEK V2 KOSU {SOURCE_RUN_ID}"
DEADLINE = date(2027, 2, 28)
TZ = ZoneInfo("Europe/Istanbul")

RUN_WORKFLOW = ".github/workflows/backtest_v2_run.yml"
DOC_FILE = "docs/BACKTEST_V2.md"
FROZEN_FILE = "backtest/v2/frozen.json"
LOCK_FILE = "backtest/v2/LOCK.json"
FIXES_FILE = "backtest/v2/fixes.json"
V1_FROZEN_FILE = "backtest/frozen.json"
V1_LOCK_FILE = "backtest/LOCK.json"
RECORD_KIND = "v2 donmuş veri kaydı"

ARTIFACT_PREFIX = "backtest-v2"
PROVA_ARTIFACT_PREFIX = "prova-v2"
HUKUM_ARTIFACT = f"{ARTIFACT_PREFIX}-hukum-"
ATTEMPT_ARTIFACT = f"{ARTIFACT_PREFIX}-attempt-a"
HUKUM_JOB = "hukum"
GUARD_JOB = "guard"
ATTEMPT_UPLOAD_STEP = "Deneme kaydı"
"""Workflow'da guard işinin deneme kaydını yükleyen adımının adı (kayıttan önce düşme, D4c)."""

FREEZE_ALLOWED = (FROZEN_FILE,)
FIX_ALLOWED = ("src/backtest/v2/*", "tests/*", FIXES_FILE)
COMPUTING_JOBS = ("guard", "hukum", "kayit")
"""Parametre özeti ya da kural parmak izi hesaplayan işler: önce paket sürümleri denetlenir."""
REPORT_ALLOWED = ("src/backtest/v2/report.py", "tests/*", "docs/*", "ROADMAP.md", "README.md", LOCK_FILE)

_HEX64 = re.compile(r"[0-9a-f]{64}")


@dataclass
class Decision:
    reasons: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def allowed(self) -> bool:
        return not self.reasons


@dataclass(frozen=True)
class Current:
    run_id: int
    run_attempt: int
    head_sha: str


# --- sabit kontroller (ağsız) -----------------------------------------------------------


def check_confirmation(text: str | None) -> list[str]:
    """Harfi harfine aynı olmalı: boşluk kırpılmaz, büyük/küçük harf ayrılır."""
    if text != CONFIRMATION:
        return [f"onay metni tam olarak '{CONFIRMATION}' değil"]
    return []


def today_tr(now: datetime | None = None) -> date:
    moment = datetime.now(TZ) if now is None else now
    if moment.tzinfo is None:
        raise Undetermined("saat dilimsiz zaman")
    return moment.astimezone(TZ).date()


def check_deadline(today: date) -> list[str]:
    if today > DEADLINE:
        return [f"son tarih {DEADLINE.strftime('%d.%m.%Y')} geçti: DUR, karar kullanıcıda (yeni tarih ancak "
                "belgeye değişiklik kaydıyla)"]
    return []


def check_no_lock(lock_exists: bool) -> list[str]:
    return [f"{LOCK_FILE} var: hüküm zaten üretildi"] if lock_exists else []


def read_json(path: Path) -> tuple[dict | None, list[str]]:
    """(belge, sebepler). Yoksa ya da bozuksa belge None ve sebep."""
    if not path.is_file():
        return None, [f"{path.as_posix()} yok"]
    try:
        document = json.loads(path.read_bytes().decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, [f"{path.as_posix()} bozuk (JSON okunamadı)"]
    if not isinstance(document, dict):
        return None, [f"{path.as_posix()} bozuk (nesne değil)"]
    return document, []


def check_v1_source(v1_frozen: dict) -> list[str]:
    """v1 backtest/frozen.json belgedeki pakete mi ait (§2.1)?"""
    reasons = []
    if v1_frozen.get("freeze_run_id") != SOURCE_RUN_ID or v1_frozen.get("artifact") != SOURCE_ARTIFACT:
        reasons.append("v1 frozen.json koşu 51931110484 / backtest-frozen paketine ait değil")
    if v1_frozen.get("mode") != "gercek" or v1_frozen.get("cutoff") != CUTOFF:
        reasons.append("v1 frozen.json kipi ya da kesimi beklenenden farklı")
    if v1_frozen.get("bundle_sha256") != BUNDLE_SHA:
        reasons.append("v1 frozen.json paket özeti belgedekinden farklı")
    files = v1_frozen.get("files")
    if not isinstance(files, dict) or len(files) != FILE_COUNT:
        reasons.append(f"v1 frozen.json'da {FILE_COUNT} dosya özeti yok")
    return reasons


def build_record(v1_frozen: dict, *, doc_blob: str, params_sha256: str, fingerprint: str) -> dict:
    """backtest/v2/frozen.json içeriği (D5). v1 kaydı belgeyle uyuşmazsa Undetermined."""
    problems = check_v1_source(v1_frozen)
    if problems:
        raise Undetermined("; ".join(problems))
    return {
        "kind": RECORD_KIND,
        "mode": "gercek",
        "freeze_run_id": SOURCE_RUN_ID,
        "artifact": SOURCE_ARTIFACT,
        "cutoff": CUTOFF,
        "bundle_sha256": BUNDLE_SHA,
        "files": dict(sorted(v1_frozen["files"].items())),
        "confirmation": CONFIRMATION,
        "doc_blob": doc_blob,
        "params_sha256": params_sha256,
        "rules_fingerprint": fingerprint,
    }


def check_record(record: dict, v1_frozen: dict, *, doc_blob: str, params_sha256: str,
                 fingerprint: str | None) -> list[str]:
    """Kayıt bugünkü belge, parametre, kural ve paketle aynı mı? fingerprint None: bakılmaz."""
    reasons = []
    expected = {
        "kind": RECORD_KIND, "mode": "gercek", "freeze_run_id": SOURCE_RUN_ID, "artifact": SOURCE_ARTIFACT,
        "cutoff": CUTOFF, "bundle_sha256": BUNDLE_SHA, "confirmation": CONFIRMATION,
    }
    for key, value in expected.items():
        if record.get(key) != value:
            reasons.append(f"frozen.json '{key}' beklenenden farklı")
    files = record.get("files")
    if not isinstance(files, dict) or len(files) != FILE_COUNT or not all(
        isinstance(v, str) and _HEX64.fullmatch(v) for v in files.values()
    ):
        reasons.append(f"frozen.json'da {FILE_COUNT} geçerli dosya özeti yok")
    elif files != v1_frozen.get("files"):
        reasons.append("frozen.json dosya özetleri v1 backtest/frozen.json ile aynı değil")
    reasons += [f"v1 kaydı: {r}" for r in check_v1_source(v1_frozen)]
    if record.get("doc_blob") != doc_blob:
        reasons.append(f"belge ({DOC_FILE}) dondurulandan farklı")
    if record.get("params_sha256") != params_sha256:
        reasons.append("parametre özeti dondurulandan farklı")
    if fingerprint is not None and record.get("rules_fingerprint") != fingerprint:
        reasons.append("kural parmak izi dondurulandan farklı")
    return reasons


# --- GitHub koşu kayıtları -----------------------------------------------------------------


def _need(run: Run) -> tuple[dict, list[Artifact]]:
    if run.attempts is None or run.artifacts is None:
        raise Undetermined(f"koşu {run.id}: denemeler ya da artifact'lar okunamadı")
    missing = [n for n in range(1, run.run_attempt + 1) if n not in run.attempts]
    if missing:
        raise Undetermined(f"koşu {run.id}: {missing} numaralı denemelerin işleri okunamadı")
    return run.attempts, run.artifacts


def hukum_artifacts(run: Run) -> list[Artifact]:
    _attempts, artifacts = _need(run)
    return [a for a in artifacts if a.name.startswith(HUKUM_ARTIFACT)]


def verdict_produced(run: Run) -> bool:
    attempts, _artifacts = _need(run)
    if hukum_artifacts(run):
        return True
    return any(job.name == HUKUM_JOB and job.conclusion == "success" for jobs in attempts.values() for job in jobs)


def counted(runs: list[Run]) -> list[Run]:
    """Kilide giren koşular: prova olmayanlar (gerçek, rapor ve türü belirlenemeyen)."""
    return [run for run in runs if run.kind != "prova"]


def attempt_records(runs: list[Run], read: Callable[[Artifact], dict]) -> list[AttemptRecord]:
    """Prova olmayan v2 koşularının doğrulanmış deneme kayıtları. Okunamayan kayıt → Undetermined."""
    records = []
    for run in counted(runs):
        _attempts, artifacts = _need(run)
        for artifact in artifacts:
            if not artifact.name.startswith(ATTEMPT_ARTIFACT):
                continue
            if artifact.expired:
                raise Undetermined(f"koşu {run.id}: deneme kaydı '{artifact.name}' süresi dolmuş, okunamıyor")
            record = AttemptRecord.of(read(artifact))
            if record.run_id != run.id:
                raise Undetermined(f"koşu {run.id}: deneme kaydı başka koşuya ait")
            records.append(record)
    return sorted(records, key=lambda r: (r.run_id, r.run_attempt))


def _outside(paths: set[str], patterns: tuple[str, ...]) -> list[str]:
    return sorted(p for p in paths if not any(fnmatch.fnmatchcase(p, pattern) for pattern in patterns))


@dataclass(frozen=True)
class Pinned:
    """Kayıttan önce düşen deneme için karşılaştırma (D4c şart f): dondurma commit'indeki
    frozen.json, bugünkü belge blob'u ve bu denemenin parametre özeti ve parmak izi."""
    frozen_at_freeze: dict | None
    frozen_now: dict
    doc_blob: str
    params_sha256: str
    fingerprint: str | None


def check_unrecorded_fix(entry: dict, runs: list[Run], read_detail: Callable[[int, int], AttemptDetail],
                         pinned: Pinned) -> list[str]:
    """§14 kod hatası istisnası, deneme kaydından ÖNCE düşen deneme için (D4c, kullanıcı kararı
    30.12.2026). Şartların HEPSİ (a-f burada, g check_code_freeze'de):
      a) koşu ve deneme GitHub'da var, bu workflow'un, gerçek (prova değil), bitmiş, sonucu failure;
      b) denemenin commit'i kayıttaki failed_commit;
      c) guard'da deneme kaydı yükleme adımı başarıyla bitmemiş, guard'dan sonraki hiçbir iş başlamamış;
      d) o koşuda hiç deneme kaydı artifact'ı yok (süresi dolmuş ya da geçersiz olan da RET);
      e) hiçbir koşuda hüküm yok;
      f) parametre özeti, belge blob'u ve parmak izi dondurma commit'indeki ve bugünkü frozen.json ile aynı.
    Bilgi alınamaz ya da belirsizse RET. Boş liste: kabul."""
    rid, attempt = entry.get("run_id"), entry.get("run_attempt")
    if isinstance(rid, bool) or not isinstance(rid, int) or isinstance(attempt, bool) or not isinstance(attempt, int):
        return ["koşu ya da deneme numarası okunamadı"]
    try:
        run = next((r for r in runs if r.id == rid), None)
        if run is None:
            return ["koşu GitHub'da bu workflow'un koşuları arasında yok"]
        reasons = []
        # a) koşu ve deneme
        if run.path != RUN_WORKFLOW or run.kind != "gercek":
            reasons.append("koşu bu workflow'un gerçek koşusu değil")
        if not 1 <= attempt <= run.run_attempt:
            return reasons + ["deneme numarası koşuda yok"]
        detail = read_detail(rid, attempt)
        if detail.run_id != rid or detail.run_attempt != attempt:
            raise Undetermined("deneme cevabı başka denemeye ait")
        if detail.path != RUN_WORKFLOW or run_kind(detail.title) != "gercek":
            reasons.append("deneme bu workflow'un gerçek denemesi değil")
        if detail.status != "completed" or detail.conclusion != "failure":
            reasons.append(f"deneme bitmiş ve sonucu failure değil ({detail.status}/{detail.conclusion})")
        # b) commit
        if not entry.get("failed_commit") or detail.head_sha != entry.get("failed_commit") \
                or run.head_sha != detail.head_sha:
            reasons.append("denemenin commit'i kayıttaki failed_commit değil")
        # c) iş ve adım listesi
        reasons += _unrecorded_jobs(detail)
        # d) deneme kaydı artifact'ı
        _attempts, artifacts = _need(run)
        for artifact in artifacts:
            if artifact.name.startswith(ATTEMPT_ARTIFACT):
                state = "süresi dolmuş" if artifact.expired else "var"
                reasons.append(f"koşuda deneme kaydı artifact'ı {state} ({artifact.name})")
        # e) hüküm
        produced = [r.id for r in counted(runs) if verdict_produced(r)]
        if produced:
            reasons.append(f"hüküm üretilmiş (koşu {produced})")
        # f) dondurulan değerler
        for label, frozen in (("dondurma commit'indeki", pinned.frozen_at_freeze), ("bugünkü", pinned.frozen_now)):
            if not isinstance(frozen, dict):
                raise Undetermined(f"{label} frozen.json okunamadı")
            if pinned.params_sha256 != frozen.get("params_sha256"):
                reasons.append(f"parametre özeti {label} frozen.json'dan farklı")
            if pinned.doc_blob != frozen.get("doc_blob"):
                reasons.append(f"belge blob'u {label} frozen.json'dan farklı")
            if pinned.fingerprint is None or pinned.fingerprint != frozen.get("rules_fingerprint"):
                reasons.append(f"kural parmak izi {label} frozen.json'dan farklı")
    except (Undetermined, *_api_errors()) as exc:
        return [f"durum belirlenemedi ({exc})"]
    return reasons


def _unrecorded_jobs(detail: AttemptDetail) -> list[str]:
    """c) guard tam bir kez ve deneme kaydı yükleme adımı tam bir kez listede, başarıyla bitmemiş;
    guard dışındaki her iş atlanmış (skipped) ve hiçbir adımı başlamamış."""
    reasons = []
    guards = [j for j in detail.jobs if j.name == GUARD_JOB]
    if len(guards) != 1:
        raise Undetermined(f"denemede tam bir '{GUARD_JOB}' işi bekleniyordu, {len(guards)} var")
    uploads = [s for s in guards[0].steps if s.name == ATTEMPT_UPLOAD_STEP]
    if len(uploads) != 1:
        raise Undetermined(f"'{GUARD_JOB}' işinde tam bir '{ATTEMPT_UPLOAD_STEP}' adımı bekleniyordu, {len(uploads)} var")
    if uploads[0].status != "completed":
        raise Undetermined(f"'{ATTEMPT_UPLOAD_STEP}' adımı bitmemiş")
    if uploads[0].conclusion == "success":
        reasons.append(f"'{ATTEMPT_UPLOAD_STEP}' adımı başarıyla bitmiş (deneme kaydı yüklenmiş)")
    later = [j for j in detail.jobs if j.name != GUARD_JOB]
    if not any(j.name == HUKUM_JOB for j in later):
        raise Undetermined(f"denemede '{HUKUM_JOB}' işi listede yok")
    for job in later:
        started = [s.name for s in job.steps
                   if not (s.conclusion == "skipped" or (s.status == "queued" and s.conclusion is None))]
        if job.status != "completed" or job.conclusion != "skipped" or started:
            reasons.append(f"guard'dan sonraki '{job.name}' işi başlamış ({job.status}/{job.conclusion})")
    return reasons


def check_fix_exception(records: list[AttemptRecord], current: Current, fixes: list[dict],
                        unrecorded: Callable[[dict], list[str]] | None = None) -> list[str]:
    """§14 kod hatası istisnası: başka commit'le yapılmış her deneme fixes.json'da kayıtlı olmalı;
    fixes.json'daki her kayıt gerçekten düşmüş bir doğrulanmış denemeye ait olmalı YA DA (D4c)
    deneme kaydından önce düşmüş bir denemeye ait olup check_unrecorded_fix'in bütün şartlarını
    sağlamalı (unrecorded verilmezse bu yol kapalı)."""
    reasons = []
    known = {(r.run_id, r.run_attempt) for r in records}
    for entry in fixes:
        if (entry.get("run_id"), entry.get("run_attempt")) not in known:
            why = ["kayıttan önce düşen deneme yolu kapalı"] if unrecorded is None else unrecorded(entry)
            if why:
                reasons.append(f"{FIXES_FILE}: koşu {entry.get('run_id')}/{entry.get('run_attempt')} doğrulanmış "
                               f"bir deneme değil; kayıttan önce düşen deneme olarak da kabul edilmedi: "
                               f"{'; '.join(why)}")
            elif not str(entry.get("reason") or "").strip() or not str(entry.get("error") or "").strip():
                reasons.append(f"{FIXES_FILE}: koşu {entry.get('run_id')} için gerekçe ya da hata satırı boş")
    for record in records:
        if record.commit == current.head_sha:
            continue
        entry = next((f for f in fixes if f.get("run_id") == record.run_id
                      and f.get("run_attempt") == record.run_attempt), None)
        if entry is None:
            reasons.append(f"koşu {record.run_id}/{record.run_attempt} başka commit'le yapılmış ve "
                           f"{FIXES_FILE}'da kaydı yok")
            continue
        if entry.get("failed_commit") != record.commit:
            reasons.append(f"{FIXES_FILE}: koşu {record.run_id} commit'i kayıtla uyuşmuyor")
        if not str(entry.get("reason") or "").strip() or not str(entry.get("error") or "").strip():
            reasons.append(f"{FIXES_FILE}: koşu {record.run_id} için gerekçe ya da hata satırı boş")
    return reasons


def check_start(runs: list[Run], current: Current, mine: AttemptRecord, *, lock_exists: bool,
                read_attempt: Callable[[Artifact], dict], fixes: list[dict],
                unrecorded: Callable[[dict], list[str]] | None = None) -> Decision:
    """guard ve hukum: hesap yapan gerçek deneme başlayabilir mi?"""
    decision = Decision()
    try:
        decision.reasons += check_no_lock(lock_exists)
        this = next((run for run in runs if run.id == current.run_id), None)
        if this is None:
            raise Undetermined("bu koşu v2 koşu listesinde yok")
        if this.kind != "gercek":
            decision.reasons.append("bu koşunun adı gerçek koşu adı değil")
        for run in counted(runs):
            if run.id != current.run_id and run.status != "completed":
                decision.reasons.append(f"süren başka bir koşu var: {run.id}")
            if verdict_produced(run):
                decision.reasons.append(f"hüküm koşu {run.id}'de üretildi")
        records = [r for r in attempt_records(runs, read_attempt)
                   if (r.run_id, r.run_attempt) != (current.run_id, current.run_attempt)]
        if records:
            first = records[0]
            if mine.data_sha256 != first.data_sha256:
                decision.reasons.append(f"paket özeti ilk doğrulanmış denemeyle (koşu {first.run_id}/"
                                        f"{first.run_attempt}) aynı değil")
            if mine.params_sha256 != first.params_sha256:
                decision.reasons.append("parametre özeti ilk doğrulanmış denemeyle aynı değil")
            if mine.fingerprint is None or mine.fingerprint != first.fingerprint:
                decision.reasons.append("kural parmak izi ilk doğrulanmış denemeyle aynı değil")
            decision.notes.append(f"önceki doğrulanmış deneme: {len(records)}; ilk: {first.run_id}/{first.run_attempt}")
        decision.reasons += check_fix_exception(records, current, fixes, unrecorded)
    except Undetermined as exc:
        decision.reasons.append(f"durum belirlenemedi: {exc}")
    return decision


def guard_record(runs: list[Run], current: Current, read_attempt: Callable[[Artifact], dict], *,
                 data_sha256: str, params_sha256: str) -> AttemptRecord | None:
    """hukum işi: bu koşuda aynı commit, paket ve parametreyle doğrulanmış guard kaydı.

    "Re-run failed jobs" guard'ı yeniden koşturmaz; kayıt önceki denemeden gelir.
    """
    mine = [r for r in attempt_records([run for run in runs if run.id == current.run_id], read_attempt)
            if r.commit == current.head_sha and r.data_sha256 == data_sha256 and r.params_sha256 == params_sha256]
    return mine[-1] if mine else None


def check_after_verdict(runs: list[Run], current: Current, *, lock_exists: bool) -> Decision:
    """rapor işi: hüküm BU koşuda üretilmiş olmalı (hesap yok)."""
    decision = Decision()
    try:
        decision.reasons += check_no_lock(lock_exists)
        mine = next((run for run in runs if run.id == current.run_id), None)
        if mine is None:
            raise Undetermined("bu koşu listede yok")
        if mine.kind != "gercek":
            decision.reasons.append("bu koşu gerçek koşu değil")
        if mine.head_sha != current.head_sha:
            decision.reasons.append("bu koşunun commit'i farklı")
        produced = hukum_artifacts(mine)
        if len(produced) != 1:
            decision.reasons.append(f"bu koşuda tam bir hüküm artifact'ı bekleniyordu, {len(produced)} var")
        elif produced[0].expired:
            decision.reasons.append("hüküm artifact'ının süresi dolmuş")
        for run in counted(runs):
            if run.id == current.run_id:
                continue
            if run.status != "completed":
                decision.reasons.append(f"süren başka bir koşu var: {run.id}")
            if verdict_produced(run):
                decision.reasons.append(f"hüküm başka bir koşuda ({run.id}) üretilmiş")
    except Undetermined as exc:
        decision.reasons.append(f"durum belirlenemedi: {exc}")
    return decision


def check_report_only(runs: list[Run], source_id: int, current: Current, *,
                      diff_since: Callable[[str], set[str]], is_ancestor: Callable[[str, str], bool]) -> Decision:
    """RAPOR: kaynak koşunun hükmü okunur, hesap yok; değişiklik dar listede (§14)."""
    decision = Decision()
    try:
        source = next((run for run in runs if run.id == source_id), None)
        if source is None:
            raise Undetermined(f"kaynak koşu {source_id} bulunamadı")
        if source.kind != "gercek":
            decision.reasons.append("kaynak koşu gerçek koşu değil")
        if source.status != "completed":
            decision.reasons.append("kaynak koşu bitmemiş")
        produced = hukum_artifacts(source)
        if len(produced) != 1:
            decision.reasons.append(f"kaynak koşuda tam bir hüküm artifact'ı bekleniyordu, {len(produced)} var")
        elif produced[0].expired:
            decision.reasons.append("kaynak koşunun hüküm artifact'ının süresi dolmuş; karar kullanıcıda")
        if not is_ancestor(source.head_sha, current.head_sha):
            decision.reasons.append("kaynak koşunun commit'i bugünkü commit'in atası değil")
        else:
            outside = _outside(diff_since(source.head_sha), REPORT_ALLOWED)
            if outside:
                decision.reasons.append(f"yalnız rapor yolunda izin verilmeyen değişiklik: {outside[:10]}")
        for run in counted(runs):
            if run.id != current.run_id and run.status != "completed":
                decision.reasons.append(f"süren başka bir koşu var: {run.id}")
    except Undetermined as exc:
        decision.reasons.append(f"durum belirlenemedi: {exc}")
    return decision


def check_code_freeze(added_in: list[str], head_sha: str, *, fixes: list[dict],
                      diff_since: Callable[[str], set[str]], is_ancestor: Callable[[str, str], bool],
                      commit_files: Callable[[str], set[str]]) -> list[str]:
    """Dondurma commit'i yalnız frozen.json'ı ekler; ondan sonra yalnız frozen.json (kayıtlı
    düzeltmede dar liste) değişebilir. "O commit'ten koşuya kadar" commit'in kendisini de kapsar."""
    if len(added_in) != 1:
        return [f"dondurma commit'i belirlenemedi: {FROZEN_FILE} {len(added_in)} commit'te eklenmiş "
                "(tam bir tane olmalı)"]
    base = added_in[0]
    if not is_ancestor(base, head_sha):
        return ["dondurma commit'i bugünkü commit'in atası değil"]
    in_commit = commit_files(base)
    if in_commit != {FROZEN_FILE}:
        return [f"dondurma commit'i {FROZEN_FILE} dışında da değişiklik içeriyor (yalnız o dosya olmalı): "
                f"{sorted(in_commit - {FROZEN_FILE})[:10]}"]
    allowed = FREEZE_ALLOWED + (FIX_ALLOWED if fixes else ())
    outside = _outside(diff_since(base), allowed)
    if outside:
        return [f"dondurmadan sonra izin verilmeyen değişiklik (canlı kod, belge ya da workflow ise karar "
                f"kullanıcıda): {outside[:10]}"]
    return []


def check_source(source: Run | None, v1_freeze_commit: str | None) -> list[str]:
    """v1 paketi (koşu 51931110484, artifact backtest-frozen) yerinde mi? Değilse DUR."""
    if source is None:
        raise Undetermined(f"v1 dondurma koşusu {SOURCE_RUN_ID} okunamadı")
    reasons = []
    if source.id != SOURCE_RUN_ID or source.path != SOURCE_WORKFLOW:
        reasons.append("kaynak koşu v1 veri dondurma koşusu 51931110484 değil")
    if source.kind != "gercek" or source.status != "completed" or source.conclusion != "success":
        reasons.append("kaynak koşu başarıyla bitmiş gerçek dondurma değil")
    if not v1_freeze_commit or source.head_sha != v1_freeze_commit:
        reasons.append("kaynak koşunun commit'i v1 kilidindeki dondurma commit'i değil")
    _attempts, artifacts = _need(source)
    found = [a for a in artifacts if a.name == SOURCE_ARTIFACT]
    if len(found) != 1:
        reasons.append(f"paket bulunamadı: kaynak koşuda tam bir '{SOURCE_ARTIFACT}' yok. DUR, karar kullanıcıda")
    elif found[0].expired:
        reasons.append("paketin (backtest-frozen) süresi dolmuş: DUR, karar kullanıcıda. Kilitte yeni dondurma "
                       "yolu yok (frozen.json tek kez eklenir; ikinci ekleme ve dondurmadan sonra kod ya da belge "
                       "değişikliği RET). Yeni paket ancak belgeye değişiklik kaydı ve kilit kodunda yeni bir "
                       "kullanıcı kararıyla")
    return reasons


# --- git ve dosyalar -----------------------------------------------------------------------


def _git(*args: str) -> str:
    result = subprocess.run(["git", *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise Undetermined(f"git {args[0]} çalışmadı")
    return result.stdout


def git_diff(base: str, head: str = "HEAD") -> set[str]:
    return {line.strip() for line in _git("diff", "--name-only", base, head).splitlines() if line.strip()}


def git_is_ancestor(base: str, head: str) -> bool:
    result = subprocess.run(["git", "merge-base", "--is-ancestor", base, head], capture_output=True)
    if result.returncode not in (0, 1):
        raise Undetermined("git merge-base çalışmadı")
    return result.returncode == 0


def git_added_in(path: str = FROZEN_FILE) -> list[str]:
    """Dosyanın eklendiği commit'ler (tam geçmiş gerekir; sığ kopyada eksik → RET)."""
    if _git("rev-parse", "--is-shallow-repository").strip() != "false":
        raise Undetermined("git geçmişi sığ (fetch-depth: 0 gerekir)")
    return [line.strip() for line in _git("log", "--diff-filter=A", "--format=%H", "--", path).splitlines()
            if line.strip()]


def git_head() -> str:
    return _git("rev-parse", "HEAD").strip()


def git_commit_files(sha: str) -> set[str]:
    """Commit'in tek ebeveynine göre değiştirdiği dosyalar. Birleştirme ya da kök commit →
    Undetermined (dondurma commit'i tek ebeveynli, yalnız frozen.json'ı ekleyen commit olmalı)."""
    commits = _git("rev-list", "--parents", "-n", "1", sha).split()
    if len(commits) != 2:
        raise Undetermined("dondurma commit'inin tek ebeveyni yok (birleştirme ya da kök commit)")
    return {line.strip() for line in _git("diff", "--name-only", commits[1], commits[0]).splitlines()
            if line.strip()}


def git_show_json(sha: str, path: str = FROZEN_FILE) -> dict:
    """Dosyanın verilen commit'teki hali (JSON nesnesi). Okunamazsa Undetermined."""
    try:
        document = json.loads(_git("show", f"{sha}:{path}"))
    except json.JSONDecodeError as exc:
        raise Undetermined(f"{path} {sha[:12]} commit'inde okunamadı") from exc
    if not isinstance(document, dict):
        raise Undetermined(f"{path} {sha[:12]} commit'inde nesne değil")
    return document


def doc_blob(path: str = DOC_FILE) -> str:
    """Belgenin git blob özeti (git hash-object: satır sonu dönüşümü uygulanır, çalışma kopyası
    baytlarına bağlı değil)."""
    return _git("hash-object", "--", path).strip()


def read_fixes(path: Path = Path(FIXES_FILE)) -> list[dict]:
    if not path.is_file():
        return []
    document, problems = read_json(path)
    entries = None if document is None else document.get("fixes")
    if problems or not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise Undetermined(f"{FIXES_FILE} biçimi bozuk")
    return entries


# --- komut satırı ------------------------------------------------------------------------


def _say(text: str) -> None:
    print(text, flush=True)


def _api(repo: str, token: str):
    from src.backtest import github

    return github.Api(repo, token)


def _api_errors() -> tuple[type[BaseException], ...]:
    from src.backtest import github

    return (github.ApiError,)


def _current(env) -> Current:
    try:
        return Current(int(env["GITHUB_RUN_ID"]), int(env["GITHUB_RUN_ATTEMPT"]), env["GITHUB_SHA"])
    except (KeyError, ValueError) as exc:
        raise Undetermined("koşu bilgisi eksik (GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT, GITHUB_SHA)") from exc


def static_checks(env, *, now: datetime | None, with_fingerprint: bool) -> tuple[list[str], dict]:
    """Ağsız ve paketsiz kontroller, sırayla: tür, onay, son tarih, kilit dosyası, kayıt, belge,
    parametre, kural parmak izi, commit. (sebepler, kayıt bilgisi)."""
    from src.backtest.v2 import run as v2run

    reasons: list[str] = []
    if env.get("TUR") != "gercek":
        reasons.append("gerçek iş, gerçek olmayan türde başlatıldı")
    reasons += check_confirmation(env.get("ONAY"))
    reasons += check_deadline(today_tr(now))
    reasons += check_no_lock(Path(LOCK_FILE).is_file())
    record, problems = read_json(Path(FROZEN_FILE))
    reasons += problems
    v1_frozen, v1_problems = read_json(Path(V1_FROZEN_FILE))
    reasons += v1_problems
    info: dict = {}
    if reasons:
        return reasons, info
    params = v2run.parameters_sha()
    fingerprint = v2run.fingerprint() if with_fingerprint else None
    blob = doc_blob()
    reasons += check_record(record, v1_frozen, doc_blob=blob, params_sha256=params, fingerprint=fingerprint)
    head = git_head()
    if head != env.get("GITHUB_SHA"):
        reasons.append("çalışma kopyasının commit'i bu koşunun commit'i değil")
    info.update(record=record, params=params, fingerprint=fingerprint, doc=blob)
    return reasons, info


def main(argv: list[str] | None = None, *, now: datetime | None = None, env=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="v2 tek koşu kilidi ve dondurma kaydı")
    parser.add_argument("--job", choices=("guard", "hukum", "rapor", "raporonly", "prova", "kayit"), required=True)
    parser.add_argument("--out", help="guard: ön kayıt (pre.json) klasörü; kayit: frozen.json yolu")
    parser.add_argument("--source-run", type=int)
    args = parser.parse_args(argv)
    env = os.environ if env is None else env
    if args.job in COMPUTING_JOBS:
        from src.backtest.bundle import BundleError
        from src.backtest.v2 import versions

        try:
            versions.require()  # parametre özeti ve parmak izi hesabından önce
        except BundleError as exc:
            _say(f"RET: {exc}")
            return 1
    if args.job == "kayit":
        return _record(Path(args.out or FROZEN_FILE))
    try:
        current = _current(env)
        if args.job == "prova":
            return _prova(env)
        if args.job in ("guard", "hukum"):
            decision = _start(args.job, env, current, now, Path(args.out) if args.out else None)
        elif args.job == "rapor":
            api = _api(env.get("GITHUB_REPOSITORY", ""), env.get("GH_TOKEN", ""))
            decision = check_after_verdict(api.runs(Path(RUN_WORKFLOW).name), current,
                                           lock_exists=Path(LOCK_FILE).is_file())
        else:
            if args.source_run is None:
                _say("RET: kaynak koşu numarası yok")
                return 1
            api = _api(env.get("GITHUB_REPOSITORY", ""), env.get("GH_TOKEN", ""))
            decision = check_report_only(api.runs(Path(RUN_WORKFLOW).name), args.source_run, current,
                                         diff_since=git_diff, is_ancestor=git_is_ancestor)
    except (Undetermined, OSError, ValueError, KeyError, *_api_errors()) as exc:
        _say(f"RET: durum belirlenemedi ({type(exc).__name__}: {exc})")
        return 1
    for note in decision.notes:
        _say(f"not: {note}")
    if not decision.allowed:
        for reason in decision.reasons:
            _say(f"RET: {reason}")
        return 1
    _say(f"kilit: izin ({args.job})")
    return 0


def _start(job: str, env, current: Current, now: datetime | None, out: Path | None) -> Decision:
    decision = Decision()
    reasons, info = static_checks(env, now=now, with_fingerprint=job == "guard")
    if reasons:
        decision.reasons += reasons
        return decision
    record = info["record"]
    fixes = read_fixes()
    added = git_added_in()
    decision.reasons += check_code_freeze(added, current.head_sha, fixes=fixes, diff_since=git_diff,
                                          is_ancestor=git_is_ancestor, commit_files=git_commit_files)
    api = _api(env.get("GITHUB_REPOSITORY", ""), env.get("GH_TOKEN", ""))
    runs = api.runs(Path(RUN_WORKFLOW).name)
    fingerprint = info["fingerprint"]
    if job == "hukum":
        guard = guard_record(runs, current, api.read_attempt, data_sha256=record["bundle_sha256"],
                             params_sha256=info["params"])
        if guard is None:
            decision.reasons.append("bu koşuda doğrulanmış guard kaydı yok")
            return decision
        fingerprint = guard.fingerprint
        if fingerprint != record.get("rules_fingerprint"):
            decision.reasons.append("guard kaydının kural parmak izi dondurulandan farklı")
    mine = AttemptRecord(current.run_id, current.run_attempt, current.head_sha, record["bundle_sha256"],
                         info["params"], fingerprint)
    pinned: list[Pinned] = []

    def unrecorded(entry: dict) -> list[str]:
        """fixes.json'da doğrulanmış denemeye ait olmayan kayıt: kayıttan önce düşme şartları (D4c)."""
        if not pinned:
            try:
                at_freeze = git_show_json(added[0]) if len(added) == 1 else None
            except Undetermined:
                at_freeze = None
            pinned.append(Pinned(at_freeze, record, info["doc"], info["params"], fingerprint))
        return check_unrecorded_fix(entry, runs, lambda rid, n: read_attempt_detail(api, rid, n), pinned[0])

    started = check_start(runs, current, mine, lock_exists=Path(LOCK_FILE).is_file(),
                          read_attempt=api.read_attempt, fixes=fixes, unrecorded=unrecorded)
    decision.reasons += started.reasons
    decision.notes += started.notes
    v1_lock, problems = read_json(Path(V1_LOCK_FILE))
    decision.reasons += problems
    decision.reasons += check_source(api.run(SOURCE_RUN_ID), None if v1_lock is None else v1_lock.get("freeze_commit"))
    if decision.allowed and out is not None:
        _write(out / "pre.json", {
            "kind": "gercek", "run_id": current.run_id, "run_attempt": current.run_attempt,
            "commit": current.head_sha, "data_sha256": record["bundle_sha256"], "params_sha256": info["params"],
            "fingerprint": fingerprint, "freeze_run_id": SOURCE_RUN_ID, "verified": False,
        })
    return decision


def _prova(env) -> int:
    """Kuru çalıştırma: v2 koşu listesini okur, hiçbir zaman reddetmez; gerçek kayıt, kilit
    dosyası, frozen.json ve paket okunmaz."""
    api = _api(env.get("GITHUB_REPOSITORY", ""), env.get("GH_TOKEN", ""))
    runs = api.runs(Path(RUN_WORKFLOW).name)
    real = counted(runs)
    _say(f"PROVA · kilit denemesi: {len(real)} prova olmayan v2 koşusu okundu; "
         f"hüküm üretmiş: {sum(verdict_produced(r) for r in real)}")
    return 0


def _write(path: Path, document: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(document, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _record(path: Path) -> int:
    """D5: backtest/v2/frozen.json yazılır (varsa üzerine yazılmaz)."""
    from src.backtest.v2 import run as v2run

    if path.exists():
        _say(f"RET: {path.as_posix()} zaten var, üzerine yazılmaz")
        return 1
    v1_frozen, problems = read_json(Path(V1_FROZEN_FILE))
    if problems:
        _say(f"RET: {'; '.join(problems)}")
        return 1
    if _git("status", "--porcelain", "--", DOC_FILE).strip():
        _say(f"RET: {DOC_FILE} commit edilmemiş değişiklik içeriyor")
        return 1
    try:
        record = build_record(v1_frozen, doc_blob=doc_blob(), params_sha256=v2run.parameters_sha(),
                              fingerprint=v2run.fingerprint())
    except Undetermined as exc:
        _say(f"RET: {exc}")
        return 1
    _write(path, record)
    _say(f"kayıt yazıldı: {path.as_posix()} (parametre {record['params_sha256']}, parmak izi "
         f"{record['rules_fingerprint']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
