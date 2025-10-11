# -*- coding: utf-8 -*-
"""
planner.tools.svc_systemd — narzędzie do operacji na usługach systemd (MVP)

Obsługiwane akcje:
- status   → odczyt statusu (bez zmian w systemie)
- restart  → restart usługi
- start    → start usługi
- stop     → stop usługi
- reload   → reload usługi

Argumenty (args):
- unit: str        (wymagane, np. "nginx.service")
- action: str      (domyślnie "status"; jeden z powyższych)
- sudo: bool       (domyślnie True — wykonywanie z sudo -n)

Zachowanie:
- simulate(): zwraca podgląd + planowane komendy
- execute(): wykonuje `systemctl`, zwraca stdout i rc
- snapshot(): zwraca podstawowe właściwości stanu unit (ActiveState/SubState/PID)
- run(): nadpisane po to, aby wypełnić wynikową listę `commands` w ToolResult

Uwaga:
- Wymaga, aby `systemctl` był na allow-liście PATH (utils.shell.which_executable).
- `sudo -n` jest używany, gdy `sudo=True`. Upewnij się, że polityki sudoers na to pozwalają.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from .base import Tool, ToolResult
from ...utils.shell import run_command, which_executable


_ALLOWED_ACTIONS = {"status", "restart", "start", "stop", "reload"}


class SystemdTool(Tool):
    name = "svc.systemd"
    CAP = {"simulate": True, "rollback": False, "requires_tty": False}

    # --- pomocnicze ---------------------------------------------------------

    def prepare(self, args: Dict[str, Any]) -> Dict[str, Any]:
        a = dict(args or {})
        unit = str(a.get("unit", "")).strip()
        if not unit:
            raise ValueError("svc.systemd: wymagany args.unit (np. 'nginx.service')")
        # Dla wygody: jeśli ktoś poda "nginx", dolej ".service"
        if "." not in unit:
            unit = unit + ".service"
        a["unit"] = unit

        action = str(a.get("action", "status")).lower()
        if action not in _ALLOWED_ACTIONS:
            raise ValueError(f"svc.systemd: nieobsługiwana akcja {action!r}, dozwolone: {_ALLOWED_ACTIONS}")
        a["action"] = action

        a["sudo"] = bool(a.get("sudo", True))
        return a

    def _build_commands(self, a: Dict[str, Any]) -> List[List[str]]:
        unit = a["unit"]
        action = a["action"]
        cmds: List[List[str]] = []
        if action == "status":
            cmds.append(["systemctl", "is-active", unit])
            cmds.append(["systemctl", "show", unit, "--property=LoadState,ActiveState,SubState,ExecMainPID,Result"])
        else:
            cmds.append(["systemctl", action, unit])
            # Po akcji pokaż krótki status
            cmds.append(["systemctl", "is-active", unit])
        return cmds

    # --- snapshot/status -----------------------------------------------------

    def snapshot(self, args: Dict[str, Any]) -> Dict[str, Any]:
        a = self.prepare(args)
        unit = a["unit"]
        # `systemctl show` wyciągnij kilka pól
        show = run_command(
            ["systemctl", "show", unit, "--property=LoadState,ActiveState,SubState,ExecMainPID,Result"],
            sudo=False,  # show do odczytu
            timeout_s=10,
        )
        state = {
            "unit": unit,
            "rc": show.rc,
            "raw": show.stdout.strip(),
            "load_state": "",
            "active_state": "",
            "sub_state": "",
            "exec_main_pid": "",
            "result": "",
        }
        for line in (show.stdout or "").splitlines():
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip()
            lk = k.lower()
            if lk == "loadstate":
                state["load_state"] = v
            elif lk == "activestate":
                state["active_state"] = v
            elif lk == "substate":
                state["sub_state"] = v
            elif lk == "execmainpid":
                state["exec_main_pid"] = v
            elif lk == "result":
                state["result"] = v
        return state

    # --- simulate/execute ----------------------------------------------------

    def simulate(self, args: Dict[str, Any]) -> Tuple[str, int]:
        a = self.prepare(args)
        unit = a["unit"]
        action = a["action"]
        cmds = self._build_commands(a)
        lines = [f"[simulate] systemd {action} {unit}"]
        for c in cmds:
            lines.append("  $ " + " ".join(c))
        return ("\n".join(lines), 0)

    def execute(self, args: Dict[str, Any]) -> Tuple[str, int]:
        a = self.prepare(args)
        cmds = self._build_commands(a)

        # Weryfikacja obecności systemctl w allowliście
        if which_executable("systemctl") is None:
            return ("systemctl: not allowed or not found in PATH allowlist", 127)

        acc_stdout: List[str] = []
        rc_final = 0

        # Pierwsza komenda może wymagać sudo (dla restart/start/stop/reload)
        for idx, argv in enumerate(cmds):
            use_sudo = a["sudo"] and (idx == 0 and a["action"] != "status")
            res = run_command(argv, sudo=use_sudo, timeout_s=30)
            acc_stdout.append(f"$ {' '.join(argv)}\n{res.stdout}")
            if res.rc != 0 and rc_final == 0:
                rc_final = res.rc  # zapamiętaj pierwszy błąd

        return ("\n\n".join(s for s in acc_stdout if s.strip()), rc_final)

    # --- run z uzupełnieniem commands ---------------------------------------

    def run(self, args: Dict[str, Any], *, dry_run: bool = True, take_snapshot: bool = False) -> ToolResult:
        a = self.prepare(args)
        planned = [" ".join(c) for c in self._build_commands(a)]
        result = super().run(a, dry_run=dry_run, take_snapshot=take_snapshot)
        result.commands = planned
        return result


__all__ = ["SystemdTool"]
