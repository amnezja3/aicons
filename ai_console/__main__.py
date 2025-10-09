import typer
from .ui.tui import run_tui
from .observer.observer import run_observer
from .bus import run_bus, emit
from .rules.linter import lint_rules
from datetime import datetime, timezone

app = typer.Typer(help="AI-konsola (aicons)")

@app.command()
def tui():
    """Uruchom interfejs czatowy."""
    run_tui()

@app.command()
def observer():
    """Uruchom obserwatora (journald/dbus/inotify/metrics)."""
    run_observer()

@app.command()
def busd():
    """Uruchom Event Bus (UNIX socket + JSONL)."""
    run_bus()

@app.command()
def rules_lint(path: str = "/etc/aicons/rules.yaml"):
    """Lint i walidacja reguł."""
    errs = lint_rules(path)
    if errs:
        for e in errs:
            print(e)
        raise SystemExit(1)
    print("rules ok")

@app.command()
def health():
    print("health: OK (stub)")

@app.command()
def demo(name: str, arg1: str = "", arg2: str = ""):
    """
    Wstrzyknij testowy event do busa.
    Przykłady:
      aicons demo svc.flap nginx
      aicons demo disk.full 92 /
    """
    facts = {}
    if name == "svc.flap":
        facts = {"service": arg1 or "nginx", "restarts_1m": 3}
    elif name == "disk.full":
        pct = float(arg1 or "91")
        mount = arg2 or "/"
        facts = {"pct": pct, "mount": mount}
    elif name == "ssh.bruteforce":
        facts = {"ip": arg1 or "1.2.3.4", "attempts": int(arg2 or "7")}
    event = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "name": name,
        "src": "demo",
        "sev": "warn" if name != "bus.heartbeat" else "info",
        "facts": facts
    }
    emit(event)
    typer.echo(f"OK: demo event -> {name} {facts}")

if __name__ == "__main__":
    app()
