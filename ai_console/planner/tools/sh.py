# -*- coding: utf-8 -*-
"""
planner.tools.sh — bezpieczne uruchamianie poleceń (read-only / allowlista)

Założenia (MVP):
- Domyślnie tryb „read-only” — do komend inspekcyjnych (ls, cat, systemctl show, …).
- Walidacja: pierwsza binarka z argv musi być w allowliście PATH (utils.shell.which_executable).
- Brak symulacji (CAP.simulate=False) — to narzędzie albo wykonuje, albo nie.
- Obsługa sudo, timeout, env, cwd.

Argumenty (args):
- cmd: str | list[str]   (wymagane; np. "ls -l /etc" lub ["ls","-l","/etc"])
- sudo: bool             (domyślnie False)
- timeout_s: int         (domyślnie 30)
- env: dict[str,str]     (opcjonalnie)
- cwd: str               (opcjonalnie)
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple, Union

from .base import Tool, ToolResult
from ...utils.shell import run_command, which_executable


class ShTool(Tool):
    name = "sh"
    CAP = {"simulate": False, "rollback": False, "requires_tty": False}

    def prepare(self, args: Dict[str, Any]) -> Dict[str, Any]:
        a = dict(args or {})
        cmd = a.get("cmd")
        if not cmd:
            raise ValueError("sh: wymagany args.cmd (str lub list[str])")
        if isinstance(cmd, str):
            # rozbijanie pozostawiamy run_command (który przyjmuje argv),
            # więc tu tylko prosty split jak w wielu przypadkach:
            import shlex
            argv = shlex.split(cmd)
        elif isinstance(cmd, (list, tuple)) and all(isinstance(x, str) for x in cmd):
            argv = list(cmd)
        else:
            raise ValueError("sh: args.cmd musi być stringiem lub listą stringów")

        if not argv:
            raise ValueError("sh: puste argv po przetworzeniu cmd")

        bin_name = argv[0]
        if which_executable(bin_name) is None:
            raise ValueError(f"sh: binarka '{bin_name}' nie jest dozwolona (allowlista PATH) lub nie istnieje")

        a["argv"] = argv
        a["sudo"] = bool(a.get("sudo", False))
        a["timeout_s"] = int(a.get("timeout_s", 30))
        a["env"] = dict(a.get("env", {}))
        a["cwd"] = a.get("cwd") or None
        return a

    def execute(self, args: Dict[str, Any]) -> Tuple[str, int]:
        a = self.prepare(args)
        res = run_command(
            a["argv"],
            sudo=a["sudo"],
            timeout_s=a["timeout_s"],
            env=a["env"] or None,
            cwd=a["cwd"] or None,
        )
        # stdout + stderr w jedną strunę (łatwiej do TUI)
        out = (res.stdout or "") + (("\n" + res.stderr) if res.stderr else "")
        return (out.strip(), res.rc)

    def run(self, args: Dict[str, Any], *, dry_run: bool = True, take_snapshot: bool = False) -> ToolResult:
        # to narzędzie nie ma trybu simulate — dry_run ignorujemy (wykonamy komendę)
        a = self.prepare(args)
        result = super().run(a, dry_run=False, take_snapshot=False)
        result.commands = [" ".join(a["argv"])]
        return result


__all__ = ["ShTool"]
