"""Sonuç sızmasın: geriye dönük test komutlarında çıktı denetimi (F3-e, BACKTEST.md §13).

Hesap yapan komutlar (units, verdict, report, fingerprint) silent() içinde koşar:
- Süreç düzeyinde stdout ve stderr (fd 1 ve 2) boş aygıta yönlendirilir: kütüphanelerin
  (numpy, pandas, pandas-ta) print'leri, C düzeyi yazıları ve alt süreçler dahil hiçbir şey
  loga gitmez. Yalnız say() ile yazılan, beyaz listedeki satırlar asıl stderr'e gider.
- Python logları kapatılır; uyarılar (warnings) mesajsız, yalnız sınıf ve konumla yazılır.
- Yakalanmayan hata yalnız sınıf, dosya, satır ve fonksiyonla yazılır; mesaj, zincir
  (__cause__/__context__) ve yerel değerler yazılmaz.
- Paralel iş parçaları (spawn süreçleri) aynı korumayı kendileri kurar; hata ebeveyne
  yalnız temizlenmiş satır olarak döner.
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import sys
import threading
import traceback
import warnings
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from queue import Empty

_REPO = Path(__file__).resolve().parents[2]
_out_fd: int | None = None


def _where(path: str) -> str:
    try:
        return Path(path).resolve().relative_to(_REPO).as_posix()
    except ValueError:
        return Path(path).name


def describe(exc: BaseException) -> str:
    """'HATA: Sınıf · dosya:satır (fonksiyon)'; mesaj yok."""
    frames = traceback.extract_tb(exc.__traceback__)
    if frames:
        last = frames[-1]
        place = f"{_where(last.filename)}:{last.lineno} ({last.name})"
    else:
        place = "konum yok"
    return f"HATA: {type(exc).__name__} · {place}"


def say(text: str) -> None:
    """Beyaz listedeki satırı asıl stderr'e yazar (silent() içinde de görünür)."""
    fd = _out_fd if _out_fd is not None else 2
    os.write(fd, (text.rstrip("\n") + "\n").encode("utf-8"))


def _showwarning(message, category, filename, lineno, file=None, line=None) -> None:
    say(f"UYARI: {category.__name__} · {_where(filename)}:{lineno}")


def _excepthook(kind, value, tb) -> None:
    if value is None:
        value = kind()
    value.__traceback__ = tb
    say(describe(value))


def _thread_hook(args) -> None:
    if args.exc_value is not None:
        say(describe(args.exc_value))


@contextmanager
def silent():
    """Süreç çıktısını kapatır; yalnız say() görünür. İç içe çağrı güvenli."""
    global _out_fd
    if _out_fd is not None:
        yield
        return
    sys.stdout.flush()
    sys.stderr.flush()
    saved_out, saved_err = os.dup(1), os.dup(2)
    devnull = os.open(os.devnull, os.O_WRONLY)
    previous = (sys.stdout, sys.stderr, sys.excepthook, threading.excepthook, warnings.showwarning,
                logging.root.manager.disable)
    _out_fd = saved_err
    os.dup2(devnull, 1)
    os.dup2(devnull, 2)
    sink = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    sys.stdout = sys.stderr = sink
    sys.excepthook = _excepthook
    threading.excepthook = _thread_hook
    warnings.showwarning = _showwarning
    logging.disable(logging.CRITICAL)
    try:
        yield
    finally:
        sink.close()
        os.dup2(saved_out, 1)
        os.dup2(saved_err, 2)
        os.close(saved_out)
        os.close(devnull)
        (sys.stdout, sys.stderr, sys.excepthook, threading.excepthook, warnings.showwarning) = previous[:5]
        logging.disable(previous[5])
        _out_fd = None
        os.close(saved_err)


def guarded(main: Callable[[], int]) -> int:
    """silent() içinde çalıştırır; hata → temizlenmiş satır ve çıkış kodu 1."""
    with silent():
        try:
            return main()
        except SystemExit as exc:
            code = exc.code
            return code if isinstance(code, int) else 1
        except BaseException as exc:  # noqa: BLE001 - mesaj bilerek yazılmaz
            say(describe(exc))
            return 1


@dataclass(frozen=True)
class Outcome:
    ok: bool
    error: str = ""


def _child(target: Callable[..., None], args: tuple) -> Outcome:
    """Alt süreçte: aynı koruma; dönüş yalnız temizlenmiş durum."""
    with silent():
        try:
            target(*args)
            return Outcome(True)
        except BaseException as exc:  # noqa: BLE001
            return Outcome(False, describe(exc))


def _child_entry(target, args, queue) -> None:
    queue.put(_child(target, args))


def run_parallel(tasks: list[tuple[Callable[..., None], tuple]]) -> list[Outcome]:
    """Her görev ayrı spawn sürecinde. Sonuç verisi dosyadan döner, burada yalnız durum."""
    context = multiprocessing.get_context("spawn")
    queues, processes = [], []
    for target, args in tasks:
        queue = context.Queue()
        process = context.Process(target=_child_entry, args=(target, args, queue))
        process.start()
        queues.append(queue)
        processes.append(process)
    outcomes = []
    for queue, process in zip(queues, processes, strict=True):
        outcome = None
        while outcome is None:
            try:
                outcome = queue.get(timeout=2)
            except Empty:
                if not process.is_alive():
                    try:
                        outcome = queue.get(timeout=2)
                    except Empty:
                        outcome = Outcome(False, f"HATA: alt süreç sonuç vermeden bitti (çıkış kodu {process.exitcode})")
        process.join()
        if process.exitcode not in (0, None) and outcome.ok:
            outcome = Outcome(False, f"HATA: alt süreç çıkış kodu {process.exitcode}")
        outcomes.append(outcome)
    return outcomes
