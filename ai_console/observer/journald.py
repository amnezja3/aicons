# -*- coding: utf-8 -*-
"""
Observer: journald watcher (MVP).

Tryb działania (MVP):
- Uruchamia `journalctl -n 0 -f -o json` i czyta linia-po-linii (stream).
- Dla każdego JSON-line tworzy event o nazwie "log.entry" i emituje do bus.emit().
- Minimalne facts: message, unit, syslog_identifier, pid, comm, priority.
- Bezpieczeństwo: używa utils.shell.which_executable do walidacji binarki.

Uwaga:
- journalctl może wymagać uprawnień do czytania systemowych logów (np. group=systemd-journal).
- W v1.0 można dodać filtry jednostek, mapowania wzorców (ssh.bruteforce) i agregacje.
"""
from __future__ import annotations

import json
import subprocess
import threading
import time
from typing import Any, Dict, Optional

from ..logging import setup
from ..bus import emit
from ..utils.shell import which_executable

log = setup(__name__)


def _map_priority_to_sev(priority: Optional[str]) -> str:
    """
    Mapowanie priorytetu journald (string/number) na nasz poziom 'sev'.
    journald PRIORITY: 0 (emerg) .. 7 (debug)
    Mapujemy: 0-2 -> crit, 3-4 -> err, 5 -> warn, 6-7 -> info
    """
    try:
        p = int(priority)
    except Exception:
        # przyjmij stringowe wartości (np. "info")
        if not priority:
            return "info"
        low = str(priority).lower()
        if low in ("emerg", "alert", "crit", "critical"):
            return "crit"
        if low in ("err", "error"):
            return "err"
        if low in ("warning", "warn"):
            return "warn"
        return "info"

    if p <= 2:
        return "crit"
    if p <= 4:
        return "err"
    if p == 5:
        return "warn"
    return "info"


def _normalize_entry(raw: Dict[str, Any]) -> Dict[str, Any]:
    """
    Wyciągnij sensowne facts z surowego JSONa journald.
    Zwraca słownik facts.
    """
    facts: Dict[str, Any] = {}
    # Pola które zwykle występują:
    for key in ("MESSAGE", "SYSLOG_IDENTIFIER", "_SYSTEMD_UNIT", "_PID", "_COMM", "PRIORITY", "SYSLOG_FACILITY"):
        if key in raw:
            facts[key.lower()] = raw.get(key)
    # Dodatkowe: jeśli są pola customowe, nie wrzucaj wszystkich — ogranicz do kilku
    # ale zachowamy `_EXE` i `_HOSTNAME` jeśli są
    for key in ("_EXE", "_HOSTNAME"):
        if key in raw:
            facts[key.lower()] = raw.get(key)
    return facts


def run_journald(stop_event: Optional[threading.Event] = None) -> None:
    """
    Główna pętla watchera journald.
    Jeśli stop_event przekazany — watcher zakończy się, gdy zostanie ustawiony.
    """
    stop_event = stop_event or threading.Event()

    jc = which_executable("journalctl")
    if jc is None:
        log.warning("journalctl nie znaleziony lub nie jest w allowlist PATH; journald watcher nie uruchomiony.")
        return

    cmd = [str(jc), "-n", "0", "-f", "-o", "json"]

    log.info(f"Journald watcher: uruchamiam {' '.join(cmd)}")

    # Uruchamiamy Popen i czytamy stdout linia-po-linii
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    except Exception as e:
        log.exception(f"Nie udało się uruchomić journalctl: {e!r}")
        return

    try:
        # Czytanie stdout w pętli; reagujemy na stop_event lub zakończenie procesu
        while True:
            if stop_event.is_set():
                log.info("Journald watcher: stop_event ustawiony, kończę.")
                break

            line = proc.stdout.readline() if proc.stdout is not None else None
            if line is None:
                # brak strumienia? przerwij
                break
            if not line:
                # pusty string = EOF
                if proc.poll() is not None:
                    # proces zakończony
                    break
                # chwilowe uśpienie, unikamy busy-loop
                time.sleep(0.1)
                continue

            line = line.strip()
            if not line:
                continue

            try:
                raw = json.loads(line)
            except Exception:
                log.debug("Nieprawidłowa linia JSON z journalctl (pomiń).")
                continue

            # Zbuduj event
            facts = _normalize_entry(raw)
            ts = raw.get("__REALTIME_TIMESTAMP") or raw.get("_SOURCE_REALTIME_TIMESTAMP") or raw.get("__MONOTONIC_TIMESTAMP") or None
            # Jeśli timestamp w mikrosekundach (journalctl może zwracać), spróbuj skonwertować:
            # jednak prostsze: jeśli jest 'timestamp' pole -> use it; inaczej zostaw None i let bus fill default ts
            evt = {
                "ts": None,
                "name": "log.entry",
                "src": "journald",
                "sev": _map_priority_to_sev(raw.get("PRIORITY")),
                "facts": facts,
            }
            # preferowane pole z journalctl: "__REALTIME_TIMESTAMP" jest mikrosekundami od epoki
            rt = raw.get("__REALTIME_TIMESTAMP")
            try:
                if rt:
                    # journalctl gives microseconds as string int; convert to ISO8601Z
                    us = int(rt)
                    # us to mikrosekundy od epoch; convert
                    import datetime
                    ts = datetime.datetime.utcfromtimestamp(us / 1_000_000).isoformat() + "Z"
                    evt["ts"] = ts
                elif raw.get("__REALTIME_TIMESTAMP") is None and raw.get("timestamp"):
                    evt["ts"] = str(raw.get("timestamp"))
            except Exception:
                evt["ts"] = None

            try:
                emit(evt)
            except Exception:
                log.exception("Błąd przy emitowaniu eventu z journald (pomijam).")
    finally:
        try:
            proc.terminate()
        except Exception:
            pass
        try:
            proc.wait(timeout=1)
        except Exception:
            proc.kill()
        log.info("Journald watcher: zakończony.")
