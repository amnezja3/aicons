# -*- coding: utf-8 -*-
"""
Event Bus (demo) — zapis zdarzeń do JSONL (append-only).
Ścieżka pliku: ~/.local/state/aicons/events.jsonl (patrz paths.state_dir)
"""
from __future__ import annotations

import json
import os
import time
import uuid
import signal
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any

from .paths import state_dir
from .logging import setup

log = setup()

EVENTS: Path = state_dir() / "events.jsonl"
_PIDFILE: Path = state_dir() / "bus.pid"


def _ensure_dirs() -> None:
    EVENTS.parent.mkdir(parents=True, exist_ok=True)
    if not EVENTS.exists():
        EVENTS.touch()


def _append_jsonl(record: Dict[str, Any]) -> None:
    """
    Bezpieczne dopisanie w trybie append + fsync.
    Używamy os.open(O_APPEND) aby uniknąć wyścigów przy współbieżnych zapisach.
    """
    payload = json.dumps(record, ensure_ascii=False) + "\n"
    fd = os.open(EVENTS, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, payload.encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)


def emit(event: Dict[str, Any]) -> None:
    """Zapisz pojedynczy event do JSONL (append-only)."""
    _ensure_dirs()

    # Uzupełnij minimalny kontrakt, jeśli brakuje pól
    event.setdefault("ts", datetime.now(timezone.utc).isoformat())
    event.setdefault("src", "unknown")
    event.setdefault("sev", "info")
    event.setdefault("facts", {})
    event.setdefault("schema", "aicons.event/1")
    event.setdefault("event_id", str(uuid.uuid4()))

    _append_jsonl(event)


def _write_pidfile() -> None:
    try:
        _PIDFILE.write_text(str(os.getpid()), encoding="utf-8")
    except Exception:  # pragma: no cover
        log.warning("Nie udało się zapisać pliku PID (kontynuuję).")


def _remove_pidfile() -> None:
    try:
        if _PIDFILE.exists():
            _PIDFILE.unlink()
    except Exception:  # pragma: no cover
        pass


def run_bus() -> None:
    """
    Tryb demo: ‘bus’ żyje i co 5 s emituje heartbeat (do testów TUI).
    W prawdziwej implementacji tutaj byłaby obsługa UNIX socketa / kolejki.
    """
    _ensure_dirs()
    _write_pidfile()
    log.info(f"Event Bus: {EVENTS} (JSONL)")

    running = True

    def _stop(signum, frame):  # noqa: ANN001
        nonlocal running
        running = False

    # Łagodne zakończenie
    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    i = 0
    try:
        while running:
            i += 1
            event = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "name": "bus.heartbeat",
                "src": "bus",
                "sev": "info",
                "facts": {"seq": i},
            }
            emit(event)
            time.sleep(5)
    finally:
        _remove_pidfile()
        log.info("Event Bus: stop")
