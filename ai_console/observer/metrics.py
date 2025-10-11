# -*- coding: utf-8 -*-
"""
Observer: host metrics (MVP).

Cel (MVP):
- Sprawdzaj zajętość dysku (`shutil.disk_usage("/")`) co X sekund.
- Emituj zdarzenie `disk.full` gdy procent zajętości przekroczy próg.
- Ogranicz spam: emituj tylko przy zmianie stanu (poniżej/ponad progiem)
  lub gdy zmieni się "przedział" zajętości (np. 90–95–98%).

v1.0 (na później):
- psutil (CPU/RAM/NET/IO), temperatury, per-mount statystyki.

Konfiguracja (opcjonalna; policies.yaml):
observer:
  metrics:
    interval_s: 10
    disk:
      paths: ["/"]         # listę mount-pointów możesz rozszerzyć
      threshold_pct: 90    # próg ostrzegawczy
      crit_pct: 98         # próg krytyczny (opcjonalny)

API:
    run_metrics_watcher(interval_s=None, paths=None, threshold_pct=None, crit_pct=None, stop_event=None)
"""
from __future__ import annotations

import shutil
import threading
import time
from pathlib import Path
from typing import Dict, Iterable, Optional, Tuple

from ..bus import emit
from ..config import load_config
from ..logging import setup

log = setup(__name__)

# Domyślne wartości, jeśli brak w configu
DEFAULT_INTERVAL_S = 10
DEFAULT_THRESHOLD = 90  # %
DEFAULT_CRIT = 98       # %


def _disk_usage_pct(path: Path) -> Tuple[int, int, int, float]:
    """
    Zwraca (total, used, free, pct_used) dla danego path.
    pct_used jako float (0..100).
    """
    try:
        du = shutil.disk_usage(str(path))
        total, used, free = int(du.total), int(du.used), int(du.free)
        # Używamy used/total * 100.0; unikamy dzielenia przez 0.
        pct = (used / total * 100.0) if total > 0 else 0.0
        return total, used, free, pct
    except Exception as e:
        log.debug(f"metrics: nie można pobrać disk_usage dla {path}: {e!r}")
        return 0, 0, 0, 0.0


def _sev_for_pct(pct: float, threshold: float, crit: float) -> str:
    if pct >= crit:
        return "crit"
    if pct >= threshold:
        return "warn"
    return "info"


def _emit_disk_event(path: Path, pct: float, total: int, used: int, free: int, sev: str) -> None:
    evt = {
        "ts": None,
        "name": "disk.full",
        "src": "metrics",
        "sev": sev,
        "facts": {
            "mount": str(path),
            "pct": round(pct, 2),
            "total_bytes": total,
            "used_bytes": used,
            "free_bytes": free,
        },
    }
    try:
        emit(evt)
    except Exception:
        log.exception("metrics: błąd emitowania disk.full")


def run_metrics_watcher(
    *,
    interval_s: Optional[int | float] = None,
    paths: Optional[Iterable[str | Path]] = None,
    threshold_pct: Optional[float] = None,
    crit_pct: Optional[float] = None,
    stop_event: Optional[threading.Event] = None,
) -> None:
    """
    Pętla watchera metryk dysku (MVP).
    - Emituje `disk.full` przy przekroczeniu progów lub zmianie „przedziału” zajętości.
    """
    stop_event = stop_event or threading.Event()

    cfg = load_config()
    mcfg = (cfg.get("observer", {}) or {}).get("metrics", {}) if isinstance(cfg, dict) else {}
    dcfg = mcfg.get("disk", {}) if isinstance(mcfg, dict) else {}

    interval = float(interval_s if interval_s is not None else mcfg.get("interval_s", DEFAULT_INTERVAL_S))
    threshold = float(threshold_pct if threshold_pct is not None else dcfg.get("threshold_pct", DEFAULT_THRESHOLD))
    crit = float(crit_pct if crit_pct is not None else dcfg.get("crit_pct", DEFAULT_CRIT))
    watch_paths = [Path(p) for p in (paths if paths is not None else dcfg.get("paths", ["/"]))]

    # Ostatnio znana „klasa” stanu per mount (info/warn/crit) + ostatni okrąglony procent
    last_state: Dict[Path, Tuple[str, int]] = {}

    log.info(f"metrics: start (paths={', '.join(map(str, watch_paths))}, interval={interval}s, "
             f"threshold={threshold}%, crit={crit}%)")

    try:
        while not stop_event.is_set():
            for mp in watch_paths:
                total, used, free, pct = _disk_usage_pct(mp)
                sev = _sev_for_pct(pct, threshold, crit)

                # Zaokrąglamy pct do 1% do celów „zmiany”
                pct_rounded = int(round(pct))

                prev = last_state.get(mp)
                changed = False
                if prev is None:
                    changed = True  # pierwsze odczytanie
                else:
                    prev_sev, prev_pct = prev
                    # Emituj, jeśli zmienił się poziom severity albo różnica >= 2%
                    if prev_sev != sev or abs(prev_pct - pct_rounded) >= 2:
                        changed = True

                if sev != "info" and changed:
                    _emit_disk_event(mp, pct, total, used, free, sev)

                # Zaktualizuj pamięć (zawsze)
                last_state[mp] = (sev, pct_rounded)

            # Usypiaj z możliwością przerwania
            end = time.time() + interval
            while time.time() < end:
                if stop_event.is_set():
                    break
                time.sleep(0.2)
    finally:
        log.info("metrics: stop")
