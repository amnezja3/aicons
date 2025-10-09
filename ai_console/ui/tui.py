import json, time
from pathlib import Path
from ..paths import state_dir
from ..logging import setup

log = setup()

def _load_last_events(n=20):
    p = state_dir() / "events.jsonl"
    if not p.exists():
        return []
    lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()[-n:]
    out = []
    for ln in lines:
        try:
            out.append(json.loads(ln))
        except Exception:
            continue
    return out

def run_tui():
    """Bardzo prosty podgląd: odświeża listę zdarzeń co 1 s. Ctrl+C aby wyjść."""
    log.info("TUI — podgląd zdarzeń (Ctrl+C aby zakończyć)")
    try:
        while True:
            events = _load_last_events(20)
            print("\033[2J\033[H", end="")  # czyść ekran
            print("AI-Console — Events (ostatnie 20)\n")
            if not events:
                print("Brak zdarzeń. Uruchom w innej konsoli: `aicons busd` lub `aicons demo ...`")
            for e in events:
                name = e.get("name")
                sev = e.get("sev", "info")
                ts  = e.get("ts", "")[-15:]
                facts = e.get("facts", {})
                print(f"[{ts}] {sev.upper():5} {name:15} {facts}")
            print("\nTIP: w innej konsoli uruchom `aicons demo svc.flap nginx` albo `aicons demo disk.full 92 /`")
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nBye.")
