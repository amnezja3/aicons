# -*- coding: utf-8 -*-
"""
telemetry.exporter — prosty HTTP exporter zdrowia/metryk (bez zależności zewnętrznych)

Udostępnia:
- /healthz  → JSON z ogólnym stanem i szczegółami
- /readyz   → 200 gdy spełnione podstawowe warunki gotowości (pliki dostępne, backlog OK)
- /metrics  → metryki w formacie Prometheus (tekstowy)

Szybki start:
    from .telemetry.exporter import serve_health
    serve_health()                         # uruchamia HTTP na 127.0.0.1:8765
    serve_health(check_only=True)          # jednorazowy wydruk stanu i wyjście

Uwaga:
- To jest lekki exporter do celów lokalnych/testowych. W produkcji możesz
  włączyć go za pomocą osobnej jednostki systemd lub flagi CLI.
"""
from __future__ import annotations

import json
import os
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Dict, Tuple

from ..paths import state_dir, log_file
from ..logging import setup

log = setup(__name__)

# Pliki, które monitorujemy
EVENTS_PATH = state_dir() / "events.jsonl"
BUS_PIDFILE = state_dir() / "bus.pid"
LOG_PATH = log_file()

# Progi / limity
MAX_EVENTS_FILE_BYTES_WARN = 500 * 1024 * 1024  # 500 MB (spójne z dokumentacją)
BACKLOG_WARN_LINES = 5000                       # ostrzegaj jeśli „duży” plik (heurystyka)

# Uptime exporter’a
_STARTED_MONO = time.monotonic()


def _file_stats(p: Path) -> Tuple[bool, int]:
    """Zwróć (exists, size_bytes)."""
    try:
        st = p.stat()
        return True, int(st.st_size)
    except FileNotFoundError:
        return False, 0
    except Exception:
        return False, 0


def _tail_count_lines(p: Path, approx_bytes: int = 64 * 1024) -> int:
    """Spróbuj policzyć przybliżoną liczbę linii na końcu pliku (heurystyka)."""
    if not p.exists():
        return 0
    try:
        size = p.stat().st_size
        with p.open("rb") as f:
            if size <= approx_bytes:
                data = f.read()
            else:
                f.seek(-approx_bytes, os.SEEK_END)
                data = f.read()
        return data.count(b"\n")
    except Exception:
        return 0


def _collect_health() -> Dict[str, object]:
    events_exists, events_size = _file_stats(EVENTS_PATH)
    log_exists, log_size = _file_stats(LOG_PATH)
    bus_pid_exists, _ = _file_stats(BUS_PIDFILE)

    events_lines_tail = _tail_count_lines(EVENTS_PATH)

    # Ocena statusu
    ok = True
    reasons = []

    if not events_exists:
        ok = False
        reasons.append("events.jsonl:not_found")
    if events_size >= MAX_EVENTS_FILE_BYTES_WARN:
        ok = False
        reasons.append("events.jsonl:too_large")
    if events_lines_tail > BACKLOG_WARN_LINES:
        # niekoniecznie krytyczne, ale sygnalizujemy degradację
        reasons.append("events.jsonl:many_lines_tail")

    # log nie jest krytyczny do gotowości, ale warto ostrzec
    if not log_exists:
        reasons.append("log:missing")

    # bus.pid nie jest wymagany, jeśli busd nie jest uruchomiony – traktujemy jako soft-warn
    if not bus_pid_exists:
        reasons.append("bus.pid:missing")

    status = "ok" if ok else "degraded" if events_exists else "error"

    return {
        "status": status,
        "files": {
            "events_jsonl": {"path": str(EVENTS_PATH), "exists": events_exists, "size_bytes": events_size},
            "bus_pid": {"path": str(BUS_PIDFILE), "exists": bus_pid_exists},
            "log": {"path": str(LOG_PATH), "exists": log_exists, "size_bytes": log_size},
        },
        "events_tail_lines_approx": events_lines_tail,
        "limits": {
            "max_events_file_bytes_warn": MAX_EVENTS_FILE_BYTES_WARN,
            "backlog_warn_lines": BACKLOG_WARN_LINES,
        },
        "uptime_seconds": int(time.monotonic() - _STARTED_MONO),
        "reasons": reasons,
    }


def _render_metrics(health: Dict[str, object]) -> str:
    """Zbuduj proste metryki Prometheus na podstawie _collect_health()."""
    files = health.get("files", {})
    def b(v: bool) -> int: return 1 if v else 0

    events = files.get("events_jsonl", {})
    logf = files.get("log", {})
    busp = files.get("bus_pid", {})

    lines = [
        "# HELP aicons_uptime_seconds Uptime exporter'a w sekundach.",
        "# TYPE aicons_uptime_seconds gauge",
        f"aicons_uptime_seconds {health.get('uptime_seconds', 0)}",

        "# HELP aicons_events_file_exists Czy plik events.jsonl istnieje.",
        "# TYPE aicons_events_file_exists gauge",
        f"aicons_events_file_exists {b(events.get('exists', False))}",

        "# HELP aicons_events_file_size_bytes Rozmiar pliku events.jsonl w bajtach.",
        "# TYPE aicons_events_file_size_bytes gauge",
        f"aicons_events_file_size_bytes {events.get('size_bytes', 0)}",

        "# HELP aicons_events_tail_lines_approx Przybliżona liczba linii w ogonie pliku zdarzeń.",
        "# TYPE aicons_events_tail_lines_approx gauge",
        f"aicons_events_tail_lines_approx {health.get('events_tail_lines_approx', 0)}",

        "# HELP aicons_log_exists Czy plik logu istnieje.",
        "# TYPE aicons_log_exists gauge",
        f"aicons_log_exists {b(logf.get('exists', False))}",

        "# HELP aicons_log_size_bytes Rozmiar pliku logu w bajtach.",
        "# TYPE aicons_log_size_bytes gauge",
        f"aicons_log_size_bytes {logf.get('size_bytes', 0)}",

        "# HELP aicons_bus_pidfile_present Czy istnieje plik bus.pid.",
        "# TYPE aicons_bus_pidfile_present gauge",
        f"aicons_bus_pidfile_present {b(busp.get('exists', False))}",
    ]
    return "\n".join(lines) + "\n"


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        health = _collect_health()

        if self.path.startswith("/healthz"):
            body = json.dumps(health, ensure_ascii=False).encode("utf-8")
            code = 200 if health["status"] in ("ok", "degraded") else 503
            self._send(code, "application/json; charset=utf-8", body)
        elif self.path.startswith("/readyz"):
            # gotowość = status "ok" (nie "degraded")
            code = 200 if health["status"] == "ok" else 503
            body = json.dumps({"ready": code == 200, "status": health["status"]}, ensure_ascii=False).encode("utf-8")
            self._send(code, "application/json; charset=utf-8", body)
        elif self.path.startswith("/metrics"):
            body = _render_metrics(health).encode("utf-8")
            self._send(200, "text/plain; version=0.0.4; charset=utf-8", body)
        else:
            self._send(404, "text/plain; charset=utf-8", b"not found\n")

    def log_message(self, fmt: str, *args):  # tłumimy głośny stdout BaseHTTPRequestHandler
        log.debug("http: " + fmt, *args)

    def _send(self, code: int, ctype: str, body: bytes):
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except BrokenPipeError:
            pass


def serve_health(check_only: bool = False, host: str = "127.0.0.1", port: int = 8765) -> None:
    """
    Jeśli check_only=True — wypisz stan i zakończ (bez serwera).
    W przeciwnym razie uruchom lekki HTTP serwer na /healthz, /readyz i /metrics.
    """
    if check_only:
        h = _collect_health()
        print(json.dumps(h, ensure_ascii=False, indent=2))
        return

    srv = HTTPServer((host, port), _Handler)
    log.info(f"Exporter zdrowia/metryk nasłuchuje na http://{host}:{port}  "
             f"({EVENTS_PATH.name}={EVENTS_PATH}, log={LOG_PATH})  — Ctrl+C aby przerwać")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        log.info("Zatrzymuję exporter…")
    finally:
        srv.server_close()
