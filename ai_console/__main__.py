#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Entrypoint CLI dla pakietu aicons.
Uruchamiaj jako: python -m ai_console
"""
from __future__ import annotations

import typer
from datetime import datetime, timezone
from typing import Any, Dict

from .ui.tui import run_tui
from .observer.observer import run_observer
from .bus import run_bus, emit
from .rules.linter import lint_rules

app = typer.Typer(help="AI-konsola (aicons)")


@app.command()
def tui() -> None:
    """Uruchom interfejs czatowy (TUI)."""
    run_tui()


@app.command()
def observer() -> None:
    """Uruchom obserwatora (journald / dbus / inotify / metrics)."""
    run_observer()


@app.command()
def busd() -> None:
    """Uruchom Event Bus (UNIX socket + JSONL)."""
    run_bus()


@app.command()
def rules_lint(path: str = "/etc/aicons/rules.yaml") -> None:
    """Lint i walidacja reguł YAML."""
    errs = lint_rules(path)
    if errs:
        for e in errs:
            typer.echo(f"ERROR: {e}")
        raise SystemExit(1)
    typer.echo("rules ok")


@app.command()
def health() -> None:
    """Prosty health-check (stub)."""
    typer.echo("health: OK (stub)")


@app.command()
def demo(name: str, arg1: str = "", arg2: str = "") -> None:
    """
    Wstrzyknij testowy event do busa.

    Przykłady:
      aicons demo svc.flap nginx
      aicons demo disk.full 92 /
    """
    facts: Dict[str, Any] = {}

    if name == "svc.flap":
        facts = {"service": arg1 or "nginx", "restarts_1m": 3}
    elif name == "disk.full":
        try:
            pct = float(arg1 or "91")
        except ValueError:
            raise typer.BadParameter("arg1 powinno być liczbą dla disk.full (procent)")
        mount = arg2 or "/"
        facts = {"pct": pct, "mount": mount}
    elif name == "ssh.bruteforce":
        try:
            attempts = int(arg2 or "7")
        except ValueError:
            raise typer.BadParameter("arg2 powinno być liczbą prób dla ssh.bruteforce")
        facts = {"ip": arg1 or "1.2.3.4", "attempts": attempts}
    else:
        # Domyślny, elastyczny demo-event
        facts = {"arg1": arg1, "arg2": arg2}

    event = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "name": name,
        "src": "demo",
        "sev": "warn" if name != "bus.heartbeat" else "info",
        "facts": facts,
    }

    # emit powinien obsłużyć serializację i zapis do busa
    emit(event)
    typer.echo(f"OK: demo event -> {name} {facts}")


if __name__ == "__main__":
    app()
