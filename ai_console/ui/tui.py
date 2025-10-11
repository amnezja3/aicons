# -*- coding: utf-8 -*-
"""
Prosty TUI — podgląd zdarzeń z events.jsonl.
Odświeża ekran co 1s i wyświetla ostatnie N rekordów z pliku stanu.

Uruchom:
    aicons tui
W drugiej konsoli:
    aicons busd
    aicons demo svc.flap nginx
    aicons demo disk.full 92 /
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List

from ..paths import state_dir
from ..logging import setup

log = setup(__name__)

EVENTS_PATH: Path = state_dir() / "events.jsonl"
DEFAULT_TAIL = 50  # ile ostatnich zdarzeń wyświetlać


# --- Kolorki/formatowanie ---------------------------------------------------

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"

COL = {
    "info": "\033[38;5;246m",   # szary
    "warn": "\033[38;5;214m",   # żółty
    "err":  "\033[38;5;203m",   # czerwony
    "crit": "\033[38;5;196m",   # ciemnoczerwony
    "title": "\033[38;5;45m",
}


def _supports_color() -> bool:
    return os.getenv("NO_COLOR") is None and os.isatty(1)


def _c(s: str, color: str) -> str:
    if not _supports_color():
        return s
    return f"{COL.get(color, '')}{s}{RESET}"


# --- I/O --------------------------------------------------------------------

def _read_last_lines(path: Path, n: int) -> List[str]:
    """
    Szybkie tailowanie: wczytaj ostatnie ~N linii (heurystyka: 4KB * ceil(n/20)).
    Dla małych plików – czytamy całość.
    """
    if not path.exists():
        return []
    try:
        size = path.stat().st_size
        if size == 0:
            return []
        # heurystyka okna (każde ~20 linii ~4KB, skalujemy do n)
        approx = max(4096 * ((n + 19) // 20), 4096)
        with path.open("rb") as f:
            if size <= approx:
                data = f.read()
            else:
                f.seek(-approx, os.SEEK_END)
                data = f.read()
        text = data.decode("utf-8", errors="ignore")
        lines = text.splitlines()
        return lines[-n:]
    except Exception as e:
        log.debug(f"Problem z odczytem {path}: {e!r}")
        try:
            return path.read_text(encoding="utf-8", errors="ignore").splitlines()[-n:]
        except Exception:
            return []


def _load_last_events(n: int = DEFAULT_TAIL) -> List[Dict[str, Any]]:
    lines = _read_last_lines(EVENTS_PATH, n)
    out: List[Dict[str, Any]] = []
    for ln in lines:
        try:
            out.append(json.loads(ln))
        except Exception:
            continue
    return out


# --- Rendering --------------------------------------------------------------

def _clear_screen() -> None:
    # ESC: clear + home
    print("\033[2J\033[H", end="")


def _short_ts(ts: str) -> str:
    if not ts:
        return ""
    # Ostatnie 15 znaków (HH:MM:SS.mmmZ) jeśli jest ISO8601
    return ts[-15:]


def _fmt_facts(facts: Dict[str, Any], maxlen: int) -> str:
    try:
        txt = json.dumps(facts, ensure_ascii=False, separators=(",", ":"))
    except Exception:
        txt = str(facts)
    if len(txt) <= maxlen:
        return txt
    return txt[: max(0, maxlen - 1)] + "…"


def run_tui() -> None:
    """Bardzo prosty podgląd: odświeża listę zdarzeń co 1 s. Ctrl+C aby wyjść."""
    EVENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    log.info(f"TUI — podgląd zdarzeń z {EVENTS_PATH} (Ctrl+C aby zakończyć)")

    try:
        while True:
            events = _load_last_events(DEFAULT_TAIL)

            _clear_screen()
            title = "AI-Console — Events (ostatnie {})".format(DEFAULT_TAIL)
            print(_c(BOLD + title + RESET, "title"))
            print()

            if not events:
                print("Brak zdarzeń.")
                print("Uruchom w innej konsoli: " + _c("aicons busd", "info") + " lub " + _c("aicons demo …", "info"))
                print()
                time.sleep(1)
                continue

            # oszacuj szerokość terminala
            try:
                import shutil

                width = shutil.get_terminal_size((100, 25)).columns
            except Exception:
                width = 100

            # nagłówek
            print(f"{DIM}{'TS':>15}  {'SEV':<5} {'NAME':<18} FACTS{RESET}")

            # miejsce na fakty
            facts_space = max(10, width - (15 + 2 + 5 + 1 + 18 + 1))

            for e in events:
                name = str(e.get("name", ""))[:18]
                sev = str(e.get("sev", "info")).lower()
                ts = _short_ts(str(e.get("ts", "")))
                facts = e.get("facts", {})
                facts_txt = _fmt_facts(facts if isinstance(facts, dict) else {}, facts_space)

                sev_col = "info"
                if sev in COL:
                    sev_col = sev

                print(
                    f"{DIM}{ts:>15}{RESET}  "
                    f"{_c(f'{sev.upper():<5}', sev_col)} "
                    f"{name:<18} "
                    f"{facts_txt}"
                )

            print()
            print(
                "TIP: "
                + _c("aicons demo svc.flap nginx", "info")
                + "  |  "
                + _c('aicons demo disk.full 92 /', "info")
            )

            time.sleep(1)

    except KeyboardInterrupt:
        print("\nBye.")
