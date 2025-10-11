# -*- coding: utf-8 -*-
"""
Observer — spina watchery i publikuje zdarzenia do Event Busa (MVP).

Założenia (MVP):
- Każdy watcher pracuje w osobnym wątku-daemonie.
- Bezpieczne zatrzymanie przez wspólny `stop_event` (KeyboardInterrupt / SIGTERM).
- Automatyczny restart watchera po wyjątku z prostym backoffem (1s → 2s → 4s → max 30s).

Watchery uruchamiane domyślnie:
- journald.run_journald
- dbus_systemd.run_systemd_watcher
- inotify_watch.run_inotify_poll
- metrics.run_metrics_watcher

Na później (v1.0):
- Rejestr pluginów + konfiguracja, które źródła włączać/wyłączać z policies.yaml.
"""
from __future__ import annotations

import signal
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

from ..logging import setup

# Lokalny import (unikamy kosztów importu jeśli ktoś nie korzysta z observera)
from . import journald, dbus_systemd, inotify_watch, metrics  # type: ignore

log = setup(__name__)


def _runner_loop(name: str, fn: Callable[..., None], stop_event: threading.Event, *args, **kwargs) -> None:
    """
    Uruchamiaj watcher w pętli z backoffem.
    Gdy watcher zakończy się normalnie (zwróci) — restart po krótkiej pauzie,
    chyba że `stop_event` ustawiony.
    """
    backoff = 1.0
    while not stop_event.is_set():
        try:
            log.info(f"[{name}] start")
            fn(*args, stop_event=stop_event, **kwargs)
            # Jeśli funkcja wróciła bez wyjątku — to oznacza „grzeczne” wyjście (np. brak journalctl).
            # Nie spamujemy restartami: odczekaj chwilę i spróbuj ponownie.
            if stop_event.wait(timeout=5.0):
                break
        except Exception as e:
            log.exception(f"[{name}] błąd watchera: {e!r}")
            # Backoff z limitem
            delay = min(backoff, 30.0)
            log.info(f"[{name}] ponowna próba za {delay:.1f}s")
            if stop_event.wait(timeout=delay):
                break
            backoff = min(backoff * 2, 30.0)
        else:
            # Po spokojnym wyjściu — zresetuj backoff
            backoff = 1.0
    log.info(f"[{name}] stop")


def _make_worker(
    name: str,
    target: Callable[..., None],
    stop_event: threading.Event,
    *args,
    **kwargs,
) -> threading.Thread:
    t = threading.Thread(
        target=_runner_loop,
        name=f"observer-{name}",
        args=(name, target, stop_event) + args,
        kwargs=kwargs,
        daemon=True,
    )
    return t


def run_observer() -> None:
    """
    Start wszystkich watcherów i czekaj aż użytkownik przerwie (Ctrl+C) lub przyjdzie SIGTERM.
    """
    stop_event = threading.Event()

    # Obsługa sygnałów do łagodnego zamknięcia
    def _handle_sig(signum, frame):  # noqa: ANN001
        log.info(f"Observer: otrzymano sygnał {signum}, zamykam…")
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle_sig)
        except Exception:
            pass

    # Konfiguracja (na razie domyślna; w v1.0 wczytamy z policies.yaml)
    workers: List[threading.Thread] = [
        _make_worker("journald", journald.run_journald, stop_event),
        _make_worker("systemd", dbus_systemd.run_systemd_watcher, stop_event),
        _make_worker("inotify", inotify_watch.run_inotify_poll, stop_event),
        _make_worker("metrics", metrics.run_metrics_watcher, stop_event),
    ]

    log.info("Observer: uruchamiam watchery…")
    for t in workers:
        t.start()

    # Pętla główna: czekaj aż któryś wątek zakończy się _i_ mamy stop_event,
    # albo po prostu do momentu Ctrl+C/SIGTERM
    try:
        while not stop_event.is_set():
            # sprawdź co 0.5s
            time.sleep(0.5)
    except KeyboardInterrupt:
        log.info("Observer: KeyboardInterrupt, zatrzymuję…")
        stop_event.set()
    finally:
        # Daj wątkom czas na zakończenie
        deadline = time.time() + 5.0
        for t in workers:
            remaining = max(0.0, deadline - time.time())
            t.join(timeout=remaining)

        log.info("Observer: zakończony.")
