# -*- coding: utf-8 -*-
"""
Observer: prosty systemd watcher (MVP).

Działanie:
- Pobiera listę aktywnych unitów typu service przez `systemctl list-units --type=service`.
- Dla każdej usługi wywołuje `systemctl show <unit> --property=LoadState,ActiveState,SubState,ExecMainPID,Result,Description`
- Emituje eventy o nazwie "svc.state" do bus.emit(), tylko gdy wykryje zmianę stanu (lub przy pierwszym odczycie).
- Bezpieczne zatrzymanie za pomocą threading.Event (stop_event).

Uwaga:
- Wymaga dostępności `systemctl` w allowlist PATH (utils.shell.which_executable).
- W v1.0 można podmienić na prawdziwy D-Bus (python-systemd / dbus-next) i dodać korelację flappingu.
"""
from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path
from typing import Dict, Optional

from ..logging import setup
from ..bus import emit
from ..utils.shell import which_executable

log = setup(__name__)


# Jak często pollujemy (sekundy)
DEFAULT_POLL_INTERVAL = 10.0


def _list_service_units() -> list[str]:
    """
    Pobierz listę unitów typu service (kolumna 1 to nazwa unit).
    Używa: systemctl list-units --type=service --no-legend --no-pager
    """
    jc = which_executable("systemctl")
    if jc is None:
        raise RuntimeError("systemctl nie znaleziony lub nie jest w allowlist PATH")
    cmd = [str(jc), "list-units", "--type=service", "--no-legend", "--no-pager"]
    try:
        out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL)
    except subprocess.CalledProcessError:
        return []
    units = []
    for ln in out.splitlines():
        parts = ln.split()
        if not parts:
            continue
        units.append(parts[0])
    return units


def _show_unit_props(unit: str) -> Dict[str, str]:
    """
    Wyciągnij kilka właściwości z `systemctl show`.
    Zwraca dict z kluczami: load_state, active_state, sub_state, exec_main_pid, result, description
    """
    jc = which_executable("systemctl")
    if jc is None:
        raise RuntimeError("systemctl nie znaleziony lub nie jest w allowlist PATH")
    props = ["LoadState", "ActiveState", "SubState", "ExecMainPID", "Result", "Description"]
    cmd = [str(jc), "show", unit, "--property=" + ",".join(props)]
    try:
        out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL)
    except subprocess.CalledProcessError:
        return {}
    res: Dict[str, str] = {}
    for ln in out.splitlines():
        if "=" not in ln:
            continue
        k, v = ln.split("=", 1)
        k = k.strip()
        v = v.strip()
        # mapowanie do bardziej przyjaznych kluczy
        lk = k.lower()
        res[lk] = v
    return {
        "load_state": res.get("loadstate", ""),
        "active_state": res.get("activestate", ""),
        "sub_state": res.get("substate", ""),
        "exec_main_pid": res.get("execmainpid", ""),
        "result": res.get("result", ""),
        "description": res.get("description", ""),
    }


def run_systemd_watcher(poll_interval: float = DEFAULT_POLL_INTERVAL, stop_event: Optional[threading.Event] = None) -> None:
    """
    Główny watcher:
    - poll_interval: sekundy pomiędzy pollami
    - stop_event: jeśli ustawiony, watcher zakończy się gdy event zostanie ustawiony
    """
    stop_event = stop_event or threading.Event()

    jc = which_executable("systemctl")
    if jc is None:
        log.warning("systemctl nie znaleziony lub nie jest w allowlist PATH; systemd watcher nie uruchomiony.")
        return

    log.info("Systemd watcher: uruchamiam (polling)")

    # mapa unit -> ostatnie odczytane właściwości (active_state + sub_state)
    last_states: Dict[str, Dict[str, str]] = {}

    try:
        while not stop_event.is_set():
            try:
                units = _list_service_units()
            except Exception as e:
                log.debug(f"Nie udało się pobrać listy unitów: {e!r}")
                units = []

            # Przetwarzaj jednostki (możemy też ograniczyć do subsetu jeśli za dużo)
            for unit in units:
                try:
                    props = _show_unit_props(unit)
                except Exception as e:
                    log.debug(f"Nie udało się pobrać props dla {unit}: {e!r}")
                    continue

                if not props:
                    continue

                cur_key = (props.get("active_state", ""), props.get("sub_state", ""))
                prev = last_states.get(unit)
                changed = False
                if prev is None:
                    changed = True
                else:
                    prev_key = (prev.get("active_state", ""), prev.get("sub_state", ""))
                    if prev_key != cur_key:
                        changed = True

                # Zaktualizuj pamięć
                last_states[unit] = props

                if not changed:
                    continue

                # Zbuduj event i emituj
                evt = {
                    "ts": None,
                    "name": "svc.state",
                    "src": "systemd",
                    "sev": "info" if props.get("active_state") in ("active", "running") else "warn",
                    "facts": {
                        "unit": unit,
                        "load_state": props.get("load_state"),
                        "active_state": props.get("active_state"),
                        "sub_state": props.get("sub_state"),
                        "exec_main_pid": props.get("exec_main_pid"),
                        "result": props.get("result"),
                        "description": props.get("description"),
                    },
                }
                try:
                    emit(evt)
                except Exception:
                    log.exception(f"Błąd przy emitowaniu zdarzenia svc.state dla {unit}")

            # Sleep z możliwością wcześniejszego przerwania
            for _ in range(int(max(1, poll_interval))):
                if stop_event.is_set():
                    break
                time.sleep(1)
    finally:
        log.info("Systemd watcher: zakończony.")
