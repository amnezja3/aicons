# -*- coding: utf-8 -*-
"""
utils.time — wygodne funkcje czasu dla aicons.

Funkcje:
- utc_now_iso()              → ISO8601 z sufiksem 'Z'
- to_utc_iso(dt)             → datetime → ISO8601Z
- parse_iso8601(s)           → str ISO8601(Z) → datetime (UTC)
- monotonic_ms()             → monotoniczny zegar w ms (do pomiaru trwania)
- human_duration(seconds)    → "1h 2m 3s"
- sleep_until(dt_utc)        → śpij do wskazanego czasu UTC (bez spin)
"""
from __future__ import annotations

import re
import time as _time
from datetime import datetime, timedelta, timezone
from typing import Optional

_ISO_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})[T ](?P<time>\d{2}:\d{2}:\d{2})(?P<frac>\.\d+)?(?P<tz>Z|[+-]\d{2}:\d{2})?$"
)


def utc_now_iso() -> str:
    """Bieżący czas w ISO8601 z sufiksem 'Z' (UTC)."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def to_utc_iso(dt: datetime) -> str:
    """Zwróć czas w ISO8601Z. Jeśli dt jest naive — traktujemy jako UTC."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


def parse_iso8601(s: str) -> datetime:
    """
    Parsuj ISO8601 (z 'Z' lub offsetem). Zwraca datetime w UTC.
    Akceptuje również format bez części ułamkowej.
    """
    if not s:
        raise ValueError("pusty timestamp")
    m = _ISO_RE.match(s)
    if not m:
        # spróbuj standardowego fromisoformat (Python 3.11+ obsługuje 'Z' po zamianie)
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
    else:
        frac = m.group("frac") or ""
        tz = m.group("tz") or "Z"
        txt = f"{m.group('date')}T{m.group('time')}{frac}{tz}"
        if txt.endswith("Z"):
            txt = txt[:-1] + "+00:00"
        dt = datetime.fromisoformat(txt)

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def monotonic_ms() -> int:
    """Monotoniczny czas w milisekundach (do pomiaru trwania; niewrażliwy na zmiany zegara systemowego)."""
    return int(_time.monotonic() * 1000)


def human_duration(seconds: float) -> str:
    """Zamień liczbę sekund na czytelny format '1h 2m 3s' (pomija zera)."""
    if seconds < 0:
        seconds = 0
    sec = int(round(seconds))
    parts = []
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        parts.append(f"{h}h")
    if m:
        parts.append(f"{m}m")
    if s or not parts:
        parts.append(f"{s}s")
    return " ".join(parts)


def sleep_until(dt_utc: datetime) -> None:
    """
    Śpij do wskazanego czasu UTC. Jeśli czas już minął — nic nie rób.
    dt_utc może mieć dowolną strefę; zostanie przeliczony do UTC.
    """
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    else:
        dt_utc = dt_utc.astimezone(timezone.utc)
    now = datetime.now(timezone.utc)
    delta = (dt_utc - now).total_seconds()
    if delta > 0:
        _time.sleep(delta)
