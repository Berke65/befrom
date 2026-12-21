"""EVDS'ye bu makineden erişilebiliyor mu? Anahtarsız, veritabanısız, elle tetiklenen tanı.

Her host için sırayla: DNS (IP), TCP 443 bağlantı süresi, HTTPS GET'in HTTP kodu. EVDS
uç noktası anahtarsız çağrıldığında 403 beklenir; 403 gelmesi sunucuya ulaşıldığı demektir.
Kıyas hostu (www.tcmb.gov.tr) aynı kurumun başka sunucusudur: ikisi de zaman aşımına
düşüyorsa kurum tarafında IP/ülke engeli, yalnız EVDS düşüyorsa EVDS'ye özgü bir sorun.
"""

from __future__ import annotations

import logging
import socket
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

from src.logging_setup import setup_logging

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 15
TARGETS = (
    ("evds3", "evds3.tcmb.gov.tr", "/igmevdsms-dis/serieList/type=json&code=TP.TRY.MT01"),
    ("evds2", "evds2.tcmb.gov.tr", "/"),
    ("tcmb", "www.tcmb.gov.tr", "/"),
)


@dataclass(frozen=True)
class Probe:
    label: str
    host: str
    ip: str
    connect: str
    http: str

    def line(self) -> str:
        return (
            f"{self.label} host={self.host} ip={self.ip} tcp={self.connect} http={self.http}"
        )


def _why(exc: BaseException) -> str:
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(reason, BaseException):
        return f"{type(reason).__name__}: {reason}"[:160]
    return str(reason)[:160]


def probe(
    label: str,
    host: str,
    path: str,
    *,
    resolve: Callable[[str], str] = socket.gethostbyname,
    connect: Callable[[str, float], None] | None = None,
    get: Callable[[str, float], int] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> Probe:
    connect = connect or _tcp
    get = get or _http
    try:
        ip = resolve(host)
    except OSError as exc:
        return Probe(label, host, f"yok ({_why(exc)})", "-", "-")
    started = clock()
    try:
        connect(host, TIMEOUT_SECONDS)
        tcp = f"ok {clock() - started:.2f}s"
    except OSError as exc:
        tcp = f"hata {clock() - started:.1f}s ({_why(exc)})"
    started = clock()
    try:
        code = get(f"https://{host}{path}", TIMEOUT_SECONDS)
        http = f"{code} {clock() - started:.2f}s"
    except urllib.error.HTTPError as exc:
        http = f"{exc.code} {clock() - started:.2f}s"
    except (urllib.error.URLError, OSError) as exc:
        http = f"hata {clock() - started:.1f}s ({_why(exc)})"
    return Probe(label, host, ip, tcp, http)


def _tcp(host: str, timeout: float) -> None:
    socket.create_connection((host, 443), timeout=timeout).close()


def _http(url: str, timeout: float) -> int:
    request = urllib.request.Request(url, headers={"User-Agent": "befrom-probe"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return int(getattr(response, "status", 0) or 0)


def main() -> int:
    setup_logging()
    logger.info("EVDS tanı: anahtarsız, timeout=%ss", TIMEOUT_SECONDS)
    for label, host, path in TARGETS:
        logger.info(probe(label, host, path).line())
    return 0


if __name__ == "__main__":
    sys.exit(main())
