"""Deploy öncesi kapı: bu commit dalda zaten tam test edildi mi?

Yalnız AYNI commit kimliği için ci.yml'nin tamamı başarıyla bittiyse "test edildi" der.
İptal edilmiş, yarım, başka workflow'a ait ya da pull_request koşusu sayılmaz; her
işin (test ve worker) son denemesi "success" olmalı. Şüphede ya da GitHub'a
ulaşılamazsa "test edilmedi" der ve deploy tam testi koşar (güvenli taraf).

Yalnız standart kütüphane; GITHUB_TOKEN (actions: read) kullanılır, canlı secret yok.
Token yazdırılmaz.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request

CI_WORKFLOW = ".github/workflows/ci.yml"
# ci.yml'deki işlerin hepsi; biri eksikse ya da başarılı değilse koşu sayılmaz.
REQUIRED_JOBS = frozenset({"test", "worker"})
COUNTED_EVENTS = frozenset({"push", "workflow_dispatch"})
_API = "https://api.github.com"


def run_counts(run: dict, sha: str) -> bool:
    """Koşu kaydı (jobs hariç) bu commit için sayılabilir bir tam ci.yml koşusu mu?"""
    path = str(run.get("path") or "").split("@", 1)[0]
    return (
        bool(sha)
        and run.get("head_sha") == sha
        and path == CI_WORKFLOW
        and run.get("event") in COUNTED_EVENTS
        and run.get("status") == "completed"
        and run.get("conclusion") == "success"
    )


def jobs_complete(jobs: list[dict]) -> bool:
    """Son denemedeki bütün işler bitmiş ve başarılı; gerekli işlerin hepsi var."""
    if not jobs:
        return False
    names = {str(job.get("name")) for job in jobs}
    if not REQUIRED_JOBS <= names:
        return False
    return all(
        job.get("status") == "completed" and job.get("conclusion") == "success" for job in jobs
    )


def find_tested_run(runs: list[dict], sha: str, jobs_of) -> dict | None:
    """Sayılabilir ilk koşu; jobs_of(run) o koşunun son deneme işlerini verir."""
    for run in runs:
        if run_counts(run, sha) and jobs_complete(jobs_of(run)):
            return run
    return None


def _get(url: str, token: str) -> dict:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def _decide(repo: str, sha: str, token: str) -> tuple[bool, str]:
    query = urllib.parse.urlencode({"head_sha": sha, "per_page": 100})
    runs = _get(f"{_API}/repos/{repo}/actions/workflows/ci.yml/runs?{query}", token)
    found = find_tested_run(
        runs.get("workflow_runs") or [],
        sha,
        lambda run: _get(
            f"{_API}/repos/{repo}/actions/runs/{int(run['id'])}/jobs?filter=latest&per_page=100",
            token,
        ).get("jobs")
        or [],
    )
    if found is None:
        return False, "bu commit için tam ve başarılı ci.yml koşusu yok, tam test koşacak"
    return True, f"zaten test edildi: koşu {found.get('id')} ({found.get('head_branch')})"


def main() -> int:
    repo = os.environ.get("REPO", "").strip()
    sha = os.environ.get("SHA", "").strip()
    token = os.environ.get("GH_TOKEN", "").strip()
    try:
        tested, reason = _decide(repo, sha, token) if repo and sha and token else (
            False,
            "kapı bilgisi eksik, tam test koşacak",
        )
    except Exception as exc:  # ağ/API hatası: güvenli taraf, tam test
        tested, reason = False, f"GitHub'a sorulamadı ({type(exc).__name__}), tam test koşacak"
    print(f"kapı: {reason}")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"tested={'true' if tested else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
