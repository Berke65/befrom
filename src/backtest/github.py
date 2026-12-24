"""GitHub Actions API okuyucusu (yalnız GITHUB_TOKEN, actions: read). Token yazdırılmaz.

Her okuma eksiksiz olmalı: sayfa toplamı tutmazsa ya da bir istek düşerse ApiError;
kilit bunu "durum belirlenemedi → RET" sayar.
"""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
import zipfile

from src.backtest.lock import Artifact, Job, Run

_API = "https://api.github.com"
PER_PAGE = 100
MAX_PAGES = 50


class ApiError(RuntimeError):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: ANN002, ANN003
        return None


class Api:
    def __init__(self, repo: str, token: str) -> None:
        if not repo or not token:
            raise ApiError("depo ya da token yok")
        self.repo = repo
        self.token = token

    def _request(self, url: str, *, follow: bool = True):
        request = urllib.request.Request(url, headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "befrom-backtest-lock",
        })
        opener = urllib.request.build_opener() if follow else urllib.request.build_opener(_NoRedirect)
        try:
            return opener.open(request, timeout=30)
        except urllib.error.HTTPError as exc:
            if not follow and exc.code in (301, 302, 303, 307, 308):
                return exc
            raise ApiError(f"GitHub HTTP {exc.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ApiError(f"GitHub'a ulaşılamadı ({type(exc).__name__})") from None

    def get(self, path: str) -> dict:
        with self._request(f"{_API}/repos/{self.repo}/{path}") as response:
            return json.load(response)

    def _pages(self, path: str, key: str) -> list[dict]:
        items: list[dict] = []
        total = None
        for page in range(1, MAX_PAGES + 1):
            joiner = "&" if "?" in path else "?"
            data = self.get(f"{path}{joiner}per_page={PER_PAGE}&page={page}")
            total = data.get("total_count", total)
            chunk = data.get(key)
            if not isinstance(chunk, list):
                raise ApiError(f"beklenmeyen cevap: {key} yok")
            items.extend(chunk)
            if len(chunk) < PER_PAGE:
                break
        else:
            raise ApiError("sayfa sınırı aşıldı")
        if total is None or len(items) != int(total):
            raise ApiError(f"eksik sayfa: {len(items)} / {total}")
        return items

    def _jobs(self, run_id: int, attempt: int) -> list[Job]:
        raw = self._pages(f"actions/runs/{run_id}/attempts/{attempt}/jobs", "jobs")
        return [Job(str(j.get("name")), str(j.get("status")), j.get("conclusion")) for j in raw]

    def _artifacts(self, run_id: int) -> list[Artifact]:
        raw = self._pages(f"actions/runs/{run_id}/artifacts", "artifacts")
        return [Artifact(int(a["id"]), str(a["name"]), bool(a.get("expired"))) for a in raw]

    def _run(self, raw: dict) -> Run:
        run_id = int(raw["id"])
        attempts_count = int(raw.get("run_attempt") or 1)
        attempts = {n: self._jobs(run_id, n) for n in range(1, attempts_count + 1)}
        return Run(
            id=run_id, title=str(raw.get("display_title") or ""), head_sha=str(raw.get("head_sha") or ""),
            status=str(raw.get("status") or ""), conclusion=raw.get("conclusion"),
            run_attempt=attempts_count, attempts=attempts, artifacts=self._artifacts(run_id),
            path=str(raw.get("path") or "").split("@", 1)[0],
        )

    def runs(self, workflow_file: str) -> list[Run]:
        raw = self._pages(f"actions/workflows/{workflow_file}/runs", "workflow_runs")
        return [self._run(item) for item in raw]

    def run(self, run_id: int) -> Run:
        return self._run(self.get(f"actions/runs/{int(run_id)}"))

    def read_attempt(self, artifact: Artifact) -> dict:
        """Deneme kaydı artifact'ını indirir (yönlendirme adresine token gönderilmez)."""
        response = self._request(f"{_API}/repos/{self.repo}/actions/artifacts/{artifact.id}/zip", follow=False)
        location = response.headers.get("Location")
        if not location:
            raise ApiError("artifact indirme adresi yok")
        try:
            with urllib.request.urlopen(location, timeout=60) as blob:
                data = blob.read()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ApiError(f"artifact indirilemedi ({type(exc).__name__})") from None
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = [n for n in archive.namelist() if n.endswith("attempt.json")]
            if len(names) != 1:
                raise ApiError("deneme kaydında attempt.json yok")
            return json.loads(archive.read(names[0]).decode("utf-8"))
