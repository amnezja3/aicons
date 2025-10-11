# -*- coding: utf-8 -*-
"""
planner.tools.pkg_apt — operacje APT (MVP: preview + confirm)

Zakres (MVP):
- Akcje: update | upgrade | install | remove
- Symulacja (dry_run=True): pokazuje planowane komendy
- Wykonanie (dry_run=False) wymaga `confirm=True` w args — inaczej zwraca błąd kontrolowany
- `sudo -n` domyślnie włączone (args.sudo=True)

Argumenty (args):
- action: "update" | "upgrade" | "install" | "remove"   [default: "install"]
- packages: list[str] (dla install/remove/upgrade)
- assume_yes: bool (domyślnie True przy wykonaniu)
- sudo: bool (domyślnie True)
- confirm: bool (wymagane do realnego wykonania; w przeciwnym razie RC=2)

Uwaga:
- Narzędzie wymaga obecności `apt-get` w allow-liście PATH (utils.shell.which_executable).
- Dla bezpieczeństwa w `execute` ustawiamy `DEBIAN_FRONTEND=noninteractive`.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from .base import Tool, ToolResult
from ...utils.shell import run_command, which_executable


_ALLOWED_ACTIONS = {"update", "upgrade", "install", "remove"}


class AptTool(Tool):
    name = "pkg.apt"
    CAP = {"simulate": True, "rollback": False, "requires_tty": False}

    # --- przygotowanie ------------------------------------------------------

    def prepare(self, args: Dict[str, Any]) -> Dict[str, Any]:
        a = dict(args or {})
        action = str(a.get("action", "install")).lower()
        if action not in _ALLOWED_ACTIONS:
            raise ValueError(f"pkg.apt: nieobsługiwana akcja {action!r}, dozwolone: {_ALLOWED_ACTIONS}")
        a["action"] = action

        pkgs = a.get("packages") or a.get("pkgs") or []
        if action in {"install", "remove", "upgrade"}:
            if not isinstance(pkgs, list) or not all(isinstance(x, str) and x.strip() for x in pkgs):
                raise ValueError("pkg.apt: 'packages' musi być listą niepustych stringów dla install/remove/upgrade")
        a["packages"] = [p.strip() for p in pkgs]

        a["assume_yes"] = bool(a.get("assume_yes", True))
        a["sudo"] = bool(a.get("sudo", True))
        a["confirm"] = bool(a.get("confirm", False))
        return a

    def _build_commands(self, a: Dict[str, Any]) -> List[List[str]]:
        cmds: List[List[str]] = []
        # zawsze update przed operacjami modyfikującymi (poza czystym 'update')
        if a["action"] in {"install", "remove", "upgrade"}:
            cmds.append(["apt-get", "update"])

        if a["action"] == "update":
            cmds.append(["apt-get", "update"])
        elif a["action"] == "upgrade":
            base = ["apt-get", "-o", "Dpkg::Options::=--force-confnew", "upgrade"]
            if a["assume_yes"]:
                base.insert(1, "-y")
            # allow pkgs subset (apt-get upgrade <pkgs...> nie jest standardowe; zwykle używa się dist-upgrade/--only-upgrade)
            if a["packages"]:
                base = ["apt-get", "install", "--only-upgrade"] + (["-y"] if a["assume_yes"] else []) + a["packages"]
            cmds.append(base)
        elif a["action"] == "install":
            base = ["apt-get", "install"]
            if a["assume_yes"]:
                base.append("-y")
            base.extend(a["packages"])
            cmds.append(base)
        elif a["action"] == "remove":
            base = ["apt-get", "remove"]
            if a["assume_yes"]:
                base.append("-y")
            base.extend(a["packages"])
            cmds.append(base)
        return cmds

    # --- simulate / execute --------------------------------------------------

    def simulate(self, args: Dict[str, Any]) -> Tuple[str, int]:
        a = self.prepare(args)
        cmds = self._build_commands(a)
        lines = [f"[simulate] apt {a['action']} {(' '.join(a['packages'])) if a['packages'] else ''}".strip()]
        for c in cmds:
            # pokażemy też wersję z `-s` (simulate) dla komend modyfikujących
            show = list(c)
            if any(x in c for x in ("install", "remove", "upgrade")):
                if "-s" not in show:
                    show.insert(1, "-s")
            lines.append("  $ " + " ".join(show))
        return ("\n".join(lines), 0)

    def execute(self, args: Dict[str, Any]) -> Tuple[str, int]:
        a = self.prepare(args)

        if which_executable("apt-get") is None:
            return ("apt-get: not allowed or not found in PATH allowlist", 127)

        if not a["confirm"]:
            return ("pkg.apt: wymagane confirm=True do wykonania (MVP: tylko preview + confirm)", 2)

        cmds = self._build_commands(a)

        acc_out: List[str] = []
        rc_final = 0
        # Ustaw nieinteraktywne środowisko
        env = {"DEBIAN_FRONTEND": "noninteractive"}

        for argv in cmds:
            res = run_command(argv, sudo=a["sudo"], timeout_s=600, env=env)
            acc_out.append(f"$ {' '.join(argv)}\n{res.stdout}")
            if res.rc != 0 and rc_final == 0:
                rc_final = res.rc

        return ("\n\n".join(s for s in acc_out if s.strip()), rc_final)

    # --- run: dołącz planowane komendy --------------------------------------

    def run(self, args: Dict[str, Any], *, dry_run: bool = True, take_snapshot: bool = False) -> ToolResult:
        a = self.prepare(args)
        planned = [" ".join(c) for c in self._build_commands(a)]
        # w symulacji pokażemy wersje z -s przy modyfikujących
        planned_preview = []
        for c in self._build_commands(a):
            show = list(c)
            if any(x in c for x in ("install", "remove", "upgrade")) and "-s" not in show:
                show.insert(1, "-s")
            planned_preview.append(" ".join(show))

        result = super().run(a, dry_run=dry_run, take_snapshot=take_snapshot)
        result.commands = planned_preview if dry_run else planned
        return result


__all__ = ["AptTool"]
