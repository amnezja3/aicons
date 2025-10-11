# -*- coding: utf-8 -*-
"""
Observer: inotify/polling watcher (MVP).

Cel (MVP):
- Prosty „stat polling” (mtime/size) dla podanej listy ścieżek (pliki lub katalogi).
- Wysyła zdarzenia `fs.change` przy wykryciu: created / modified / deleted.
- Bezpieczne zakończenie przez threading.Event.

v1.0 (plan):
- Prawdziwy inotify (inotify_simple/pyinotify) + agregacja burstów i ignore-listy per glob.

Konfiguracja (opcjonalna, z policies.yaml):
observer:
  fs_watch:
    paths: ["/etc"]           # lista ścieżek do obserwacji
    recursive: true           # wchodź w podkatalogi
    ignore_globs: ["*.tmp"]   # wzorce do ignorowania (fnmatch)
    interval_s: 5             # odstęp między snapshotami

API:
    run_inotify_poll(paths=None, interval_s=5, recursive=True, ignore_globs=None, stop_event=None)
"""
from __future__ import annotations

import fnmatch
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Tuple

from ..bus import emit
from ..config import load_config
from ..logging import setup

log = setup(__name__)


@dataclass(frozen=True)
class _Entry:
    path: Path
    is_dir: bool
    size: int
    mtime_ns: int


Snapshot = Dict[Path, _Entry]


def _iter_paths(root: Path, *, recursive: bool, ignore_globs: List[str]) -> Iterator[Path]:
    """Iteruj po plikach/katalogach pod root. Dla katalogów — listuj zawartość (rekurencyjnie opcjonalnie)."""
    try:
        if not root.exists():
            return
        if root.is_file():
            if not _ignored(root, ignore_globs):
                yield root
            return
        if root.is_dir():
            # zawsze emitujemy również katalog sam w sobie (przydatne do wykrycia usunięcia całości)
            if not _ignored(root, ignore_globs):
                yield root
            if recursive:
                for p in root.rglob("*"):
                    if _ignored(p, ignore_globs):
                        continue
                    yield p
            else:
                for p in root.iterdir():
                    if _ignored(p, ignore_globs):
                        continue
                    yield p
    except PermissionError:
        log.debug(f"Brak uprawnień do {root}")
    except Exception as e:
        log.debug(f"Problem z iteracją {root}: {e!r}")


def _ignored(p: Path, patterns: List[str]) -> bool:
    name = str(p)
    for pat in patterns:
        try:
            if fnmatch.fnmatch(name, pat):
                return True
        except Exception:
            continue
    return False


def _stat_entry(p: Path) -> Optional[_Entry]:
    """Pobierz metadane entry; zwróć None, jeśli nie istnieje/nieczytelny."""
    try:
        st = p.stat()
        return _Entry(path=p, is_dir=p.is_dir(), size=st.st_size, mtime_ns=int(st.st_mtime_ns))
    except FileNotFoundError:
        return None
    except PermissionError:
        return None
    except Exception:
        return None


def _make_snapshot(paths: Iterable[Path], *, recursive: bool, ignore_globs: List[str]) -> Snapshot:
    snap: Snapshot = {}
    for root in paths:
        for p in _iter_paths(root, recursive=recursive, ignore_globs=ignore_globs):
            ent = _stat_entry(p)
            if ent is None:
                continue
            # Limituj do regularnych plików + katalogów (ignorujemy FIFO/sock/dev)
            if not ent.is_dir and not p.is_file():
                continue
            snap[p] = ent
    return snap


def _compare_snapshots(prev: Snapshot, cur: Snapshot) -> List[Tuple[str, _Entry, Optional[_Entry]]]:
    """
    Porównaj snapshoty i zwróć listę zmian:
    - ("created", new, None)
    - ("deleted", old, None)            (uwaga: oddamy old, new=None)
    - ("modified", new, old)
    """
    changes: List[Tuple[str, _Entry, Optional[_Entry]]] = []

    # created + modified
    for p, ent in cur.items():
        old = prev.get(p)
        if old is None:
            changes.append(("created", ent, None))
            continue
        # katalogi traktujemy jako zmienione, gdy zmienił się mtime (np. dodany plik)
        if ent.mtime_ns != old.mtime_ns or (not ent.is_dir and ent.size != old.size):
            changes.append(("modified", ent, old))

    # deleted
    for p, old in prev.items():
        if p not in cur:
            changes.append(("deleted", old, None))

    return changes


def _emit_change(kind: str, new: Optional[_Entry], old: Optional[_Entry]) -> None:
    """Zbuduj i wyślij event fs.change."""
    try:
        facts = {
            "path": str((new or old).path) if (new or old) else "",
            "kind": kind,  # created | modified | deleted
            "is_dir": bool((new or old).is_dir) if (new or old) else False,
        }
        if old:
            facts.update(
                {
                    "size_old": old.size,
                    "mtime_ns_old": old.mtime_ns,
                }
            )
        if new:
            facts.update(
                {
                    "size_new": new.size,
                    "mtime_ns_new": new.mtime_ns,
                }
            )
        evt = {
            "ts": None,
            "name": "fs.change",
            "src": "inotify-poll",
            "sev": "info" if kind in ("created", "modified") else "warn",
            "facts": facts,
        }
        emit(evt)
    except Exception:
        log.exception("Nie udało się wyemitować zdarzenia fs.change")


def run_inotify_poll(
    paths: Optional[Iterable[str | Path]] = None,
    *,
    interval_s: float = None,
    recursive: Optional[bool] = None,
    ignore_globs: Optional[Iterable[str]] = None,
    stop_event: Optional[threading.Event] = None,
) -> None:
    """
    Uruchom watcher stat-polling dla wskazanych ścieżek.

    - paths: lista ścieżek; jeśli None, spróbuj z config.observer.fs_watch.paths (domyślnie ['/etc'])
    - interval_s: odstęp między snapshotami; default z config (5s)
    - recursive: rekurencyjne przechodzenie po katalogach; default z config (True)
    - ignore_globs: lista wzorców do ignorowania; default z config ([])
    - stop_event: zakończ, gdy event ustawiony
    """
    stop_event = stop_event or threading.Event()

    cfg = load_config()
    fs_cfg = (cfg.get("observer", {}) or {}).get("fs_watch", {}) if isinstance(cfg, dict) else {}

    paths_in = list(paths) if paths is not None else list(fs_cfg.get("paths", ["/etc"]))
    paths_p = [Path(p) for p in paths_in]
    if not paths_p:
        log.warning("Brak ścieżek do obserwacji — kończę watcher.")
        return

    interval = float(interval_s if interval_s is not None else fs_cfg.get("interval_s", 5))
    recursive = bool(fs_cfg.get("recursive", True) if recursive is None else recursive)
    ignore = list(ignore_globs) if ignore_globs is not None else list(fs_cfg.get("ignore_globs", []))

    # Wstępny snapshot
    prev = _make_snapshot(paths_p, recursive=recursive, ignore_globs=ignore)
    log.info(f"inotify-poll: start (paths={paths_in}, recursive={recursive}, interval={interval}s, ignore={ignore})")

    try:
        while not stop_event.is_set():
            cur = _make_snapshot(paths_p, recursive=recursive, ignore_globs=ignore)
            changes = _compare_snapshots(prev, cur)
            if changes:
                for kind, new, old in changes:
                    _emit_change(kind, new, old)
            prev = cur

            # Sleep z możliwością przerwania
            end_time = time.time() + interval
            while time.time() < end_time:
                if stop_event.is_set():
                    break
                time.sleep(0.2)
    finally:
        log.info("inotify-poll: stop")
