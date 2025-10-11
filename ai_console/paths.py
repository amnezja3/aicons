# -*- coding: utf-8 -*-
"""
Ścieżki dla aicons (konfiguracja, stan, logi) z uwzględnieniem:
- Linux/Unix (XDG Base Directory: XDG_STATE_HOME, XDG_CONFIG_HOME),
- Windows (%LOCALAPPDATA%, %APPDATA%),
- Nadpisy przez ENV: AICONS_ETC_DIR, AICONS_STATE_DIR, AICONS_LOG_FILE.

Uwaga: funkcje ZWRACAJĄ ścieżki, ale ich nie tworzą (to robią moduły wyższego poziomu).
"""
from __future__ import annotations

import os
import platform
from pathlib import Path


def _is_windows() -> bool:
    return platform.system() == "Windows"


def etc_dir() -> Path:
    """
    Katalog na „systemowe” pliki konfiguracyjne.
    - Linux/Unix: /etc/aicons (domyślnie)
    - Windows: %APPDATA%/aicons/etc
    - ENV override: AICONS_ETC_DIR
    """
    if env := os.getenv("AICONS_ETC_DIR"):
        return Path(env)

    if _is_windows():
        base = Path(os.getenv("APPDATA", Path.home() / "AppData" / "Roaming"))
        return base / "aicons" / "etc"

    # Unix-like
    return Path("/etc/aicons")


def state_dir() -> Path:
    """
    Katalog na stan runtime (append-only JSONL itp.).
    - Linux/Unix: $XDG_STATE_HOME/aicons lub ~/.local/state/aicons
    - Windows: %LOCALAPPDATA%/aicons/state
    - ENV override: AICONS_STATE_DIR
    """
    if env := os.getenv("AICONS_STATE_DIR"):
        return Path(env)

    if _is_windows():
        base = Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return base / "aicons" / "state"

    # Unix-like: XDG_STATE_HOME first, fallback do ~/.local/state
    xdg_state = os.getenv("XDG_STATE_HOME")
    base = Path(xdg_state) if xdg_state else Path.home() / ".local" / "state"
    return base / "aicons"


def log_file() -> Path:
    """
    Pełna ścieżka do pliku logu głównego (rotowanego przez logrotate na Linuksie).
    - Linux/Unix: /var/log/ai-console.log
    - Windows: %LOCALAPPDATA%/aicons/ai-console.log
    - ENV override: AICONS_LOG_FILE
    """
    if env := os.getenv("AICONS_LOG_FILE"):
        return Path(env)

    if _is_windows():
        base = Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return base / "aicons" / "ai-console.log"

    return Path("/var/log/ai-console.log")
