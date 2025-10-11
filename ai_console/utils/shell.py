# -*- coding: utf-8 -*-
"""
utils.shell — bezpieczne wywołania procesów (argv-only, bez shell=True).

Założenia bezpieczeństwa:
- TYLKO argv (lista) — żadnego `shell=True`.
- PATH whitelist z konfiguracji (exec.path_whitelist).
- ENV whitelist (exec.env_allow), domyślnie LANG/LC_ALL = C.
- Opcjonalny `sudo` (bez TTY), ale NIE dla ogólnych shelli — zakłada poprawny sudoers.
- Limit czasu (timeout) na każde wywołanie.
- Redakcja stdout/stderr i logów (maskowanie + limit KB).

API (skrót):
- ExecResult: rc, stdout, stderr, dur_ms, argv_effective, cmd_display
- run_command(argv, *, timeout_s=30, cwd=None, env=None, sudo=False) -> ExecResult
- which_executable(name) -> Path | None  (uwzględnia whitelistę PATH)
"""
from __future__ import annotations

import os
import shlex
import subprocess as sp
import time
from dataclasses import dataclass
from pathlib import Path
from shutil import which
from typing import Dict, Iterable, List, Mapping, Optional, Sequence

from ..config import load_config
from ..logging import setup
from .redaction import clamp_text, mask_line

log = setup(__name__)


@dataclass
class ExecResult:
    rc: int
    stdout: str
    stderr: str
    dur_ms: int
    argv_effective: List[str]
    cmd_display: str  # zmaskowany, do logów


# --- PATH/ENV polityki -----------------------------------------------------


def _path_whitelist() -> List[str]:
    cfg = load_config()
    return list(cfg.get("exec", {}).get("path_whitelist", ["/usr/bin", "/usr/sbin", "/bin", "/sbin"]))


def _env_allow() -> List[str]:
    cfg = load_config()
    return list(cfg.get("exec", {}).get("env_allow", ["LANG=C", "LC_ALL=C"]))


def _build_env(user_env: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    # Start z minimalnego, przewidywalnego ENV
    env: Dict[str, str] = {"LANG": "C", "LC_ALL": "C"}
    # Przenieś whitelisted zmienne z hosta
    for item in _env_allow():
        if "=" in item:
            # pozwalamy nadawać stałe wartości w policies (np. "FOO=bar")
            k, v = item.split("=", 1)
            env[k] = v
        else:
            v = os.environ.get(item)
            if v is not None:
                env[item] = v
    # Nadpisania użytkownika (ograniczone tylko do kluczy whitelisted)
    if user_env:
        for k, v in user_env.items():
            if k in env or k in [e.split("=", 1)[0] for e in _env_allow()]:
                env[k] = v
    return env


def _bin_is_allowed(resolved: str) -> bool:
    try:
        p = Path(resolved).resolve()
    except Exception:
        return False
    return any(str(p).startswith(prefix) for prefix in _path_whitelist())


def which_executable(name: str) -> Optional[Path]:
    """Znajdź binarkę w PATH i zweryfikuj whitelistę katalogów."""
    resolved = which(name)
    if not resolved:
        return None
    if not _bin_is_allowed(resolved):
        return None
    return Path(resolved)


# --- Masowanie komendy do logów --------------------------------------------


def _format_cmd_for_log(argv: Sequence[str]) -> str:
    """Zwróć bezpieczną, zmaskowaną reprezentację komendy do logów."""
    try:
        text = " ".join(shlex.quote(x) for x in argv)
        return mask_line(text)
    except Exception:
        return " ".join(argv)


# --- Główne API -------------------------------------------------------------


def run_command(
    argv: Sequence[str],
    *,
    timeout_s: int = 30,
    cwd: Optional[Path] = None,
    env: Optional[Mapping[str, str]] = None,
    sudo: bool = False,
    capture_kb_stdout: int = 64,
    capture_kb_stderr: int = 32,
) -> ExecResult:
    """
    Uruchom polecenie w trybie bezpiecznym.
    - argv: lista argumentów (bezpiecznie; brak `shell=True`)
    - timeout_s: limit czasu
    - cwd: katalog roboczy
    - env: nadpisania ENV (tylko klucze dopuszczone przez exec.env_allow)
    - sudo: jeśli True, poprzedź `sudo -n` (non-interactive). Wymaga poprawnego sudoers.
    - capture_kb_*: limity rozmiaru przechwyconych strumieni.

    Zwraca ExecResult z zredagowanymi (mask_line + clamp_text) stdout/stderr.
    Podnosi sp.TimeoutExpired tylko w wyjątkowych sytuacjach (standardowo zwracamy rc=124).
    """
    if not argv or not isinstance(argv, (list, tuple)):
        raise ValueError("argv musi być niepustą listą/tuplą argumentów")

    # Weryfikacja binarki względem whitelisty PATH
    exe = argv[0]
    exe_path = which_executable(exe)
    if exe_path is None:
        raise PermissionError(f"Polecenie nie dozwolone lub nie znalezione w allowlist PATH: {exe!r}")

    # Sklej finalną komendę z sudo (jeśli wymagane)
    final_argv: List[str] = []
    if sudo:
        # -n: non-interactive (bez promptu hasła)
        final_argv.extend(["sudo", "-n"])
    final_argv.append(str(exe_path))
    final_argv.extend(argv[1:])

    env_final = _build_env(env)
    cmd_for_log = _format_cmd_for_log(final_argv)
    start = time.monotonic()

    try:
        proc = sp.run(
            final_argv,
            cwd=str(cwd) if cwd else None,
            env=env_final,
            stdin=sp.DEVNULL,
            stdout=sp.PIPE,
            stderr=sp.PIPE,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        dur_ms = int((time.monotonic() - start) * 1000)
        # Redakcja + przycięcie
        out = clamp_text(mask_line(proc.stdout or ""), kb=capture_kb_stdout)
        err = clamp_text(mask_line(proc.stderr or ""), kb=capture_kb_stderr)
        res = ExecResult(
            rc=proc.returncode,
            stdout=out,
            stderr=err,
            dur_ms=dur_ms,
            argv_effective=list(final_argv),
            cmd_display=cmd_for_log,
        )
        log.debug(f"exec rc={res.rc} dur_ms={res.dur_ms} cmd={res.cmd_display}")
        if res.rc != 0:
            log.debug(f"stderr: {res.stderr}")
        return res

    except sp.TimeoutExpired as e:
        dur_ms = int((time.monotonic() - start) * 1000)
        # rc 124 jako konwencja dla timeoutu
        out = clamp_text(mask_line((e.stdout or "")), kb=capture_kb_stdout)
        err = clamp_text(mask_line((e.stderr or "")) + " (timeout)", kb=capture_kb_stderr)
        res = ExecResult(
            rc=124,
            stdout=out,
            stderr=err,
            dur_ms=dur_ms,
            argv_effective=list(final_argv),
            cmd_display=cmd_for_log,
        )
        log.debug(f"exec TIMEOUT dur_ms={res.dur_ms} cmd={res.cmd_display}")
        return res


__all__ = ["ExecResult", "run_command", "which_executable"]
