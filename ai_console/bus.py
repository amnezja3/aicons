import json, time
from pathlib import Path
from datetime import datetime, timezone
from .paths import state_dir
from .logging import setup

log = setup()

EVENTS = state_dir() / "events.jsonl"

def _ensure_dirs():
    EVENTS.parent.mkdir(parents=True, exist_ok=True)
    if not EVENTS.exists():
        EVENTS.touch()

def emit(event: dict):
    """Zapisz pojedynczy event do JSONL (append-only)."""
    _ensure_dirs()
    with EVENTS.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")

def run_bus():
    """Tryb demo: ‘bus’ żyje i co 5 s emituje heartbeat (do testów TUI)."""
    _ensure_dirs()
    log.info(f"Event Bus: {EVENTS} (JSONL)")
    i = 0
    try:
        while True:
            i += 1
            event = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "name": "bus.heartbeat",
                "src": "bus",
                "sev": "info",
                "facts": {"seq": i}
            }
            emit(event)
            time.sleep(5)
    except KeyboardInterrupt:
        log.info("Event Bus: stop")
