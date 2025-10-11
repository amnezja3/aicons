# -*- coding: utf-8 -*-
"""
Model zdarzenia (Event) zgodny z kontraktem aicons.event/1.

Minimalny kontrakt:
{
  "schema": "aicons.event/1",
  "ts": "2025-10-09T17:42:13.528Z",
  "name": "svc.flap",
  "src": "journald|dbus|psutil|inotify|sh|demo|bus|unknown",
  "sev": "info|warn|err|crit",
  "facts": { ... <= ~8KB ... },
  "event_id": "uuid4",
  "host": "opcjonalnie"
}
"""
from __future__ import annotations

import json
import re
import socket
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Dict, Mapping, Optional

ISO8601Z = "%Y-%m-%dT%H:%M:%S.%fZ"
_ALLOWED_SEV = {"info", "warn", "err", "crit"}
_NAME_RE = re.compile(r"^[a-z][a-z0-9_.-]*$")
_MAX_FACTS_BYTES = 8 * 1024  # ~8KB limit na fakty (po serializacji JSON)


def _now_iso() -> str:
    # ISO8601 z 'Z'; zgodnie z konwencją w projekcie.
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _is_iso8601z(ts: str) -> bool:
    # Akceptuj zarówno ułamki sekund jak i bez nich
    try:
        if ts.endswith("Z"):
            # próbuj z mikrosekundami
            try:
                datetime.strptime(ts, ISO8601Z)
                return True
            except ValueError:
                # spróbuj bez mikrosekund
                datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ")
                return True
        return False
    except Exception:
        return False


@dataclass
class Event:
    ts: str
    name: str
    src: str
    sev: str = "info"
    facts: Dict[str, Any] = field(default_factory=dict)
    event_id: str = ""
    schema: str = "aicons.event/1"
    host: Optional[str] = None

    # --- API ---

    def validate(self) -> None:
        """Walidacja pól zgodnie z kontraktem."""
        if not _is_iso8601z(self.ts):
            raise ValueError(f"ts nie jest w ISO8601Z: {self.ts!r}")
        if not _NAME_RE.match(self.name or ""):
            raise ValueError(f"niedozwolona nazwa zdarzenia: {self.name!r}")
        if self.sev not in _ALLOWED_SEV:
            raise ValueError(f"sev musi być w {_ALLOWED_SEV}, dostałem {self.sev!r}")
        if not isinstance(self.facts, dict):
            raise ValueError("facts musi być słownikiem")
        # limit rozmiaru facts po serializacji
        try:
            facts_json = json.dumps(self.facts, ensure_ascii=False)
        except TypeError as e:
            raise ValueError(f"facts nie-serializowalne do JSON: {e}") from e
        if len(facts_json.encode("utf-8")) > _MAX_FACTS_BYTES:
            raise ValueError("facts przekracza limit 8KB po serializacji")

        # event_id w formacie uuid4 (opcjonalnie puste przed fill_defaults)
        if self.event_id:
            try:
                uuid_obj = uuid.UUID(self.event_id)
                if uuid_obj.version != 4:
                    raise ValueError("event_id nie jest uuid4")
            except Exception as e:
                raise ValueError(f"event_id nieprawidłowe: {e}") from e

        if not isinstance(self.schema, str) or not self.schema.startswith("aicons.event/"):
            raise ValueError("schema musi zaczynać się od 'aicons.event/'")

    def fill_defaults(self) -> None:
        """Uzupełnij brakujące pola domyślne (ts, sev, facts, event_id, schema, host)."""
        if not self.ts:
            self.ts = _now_iso()
        if not self.sev:
            self.sev = "info"
        if self.facts is None:
            self.facts = {}
        if not self.event_id:
            self.event_id = str(uuid.uuid4())
        if not self.schema:
            self.schema = "aicons.event/1"
        if self.host is None:
            # host opcjonalny, ale domyślnie ustawiamy bieżącą nazwę hosta
            try:
                self.host = socket.gethostname()
            except Exception:
                self.host = None

    def to_dict(self) -> Dict[str, Any]:
        """Słownik gotowy do JSONL."""
        d = asdict(self)
        # Nie zapisuj host jeśli None (czyściej w logach)
        if d.get("host") is None:
            d.pop("host", None)
        return d

    # --- Fabryki ---

    @classmethod
    def new(
        cls,
        name: str,
        src: str,
        *,
        sev: str = "info",
        facts: Optional[Mapping[str, Any]] = None,
        ts: Optional[str] = None,
        event_id: Optional[str] = None,
        host: Optional[str] = None,
    ) -> "Event":
        """Wygodny konstruktor nowego zdarzenia z domyślnymi polami."""
        e = cls(
            ts=ts or _now_iso(),
            name=name,
            src=src,
            sev=sev,
            facts=dict(facts or {}),
            event_id=event_id or str(uuid.uuid4()),
            schema="aicons.event/1",
            host=host if host is not None else None,
        )
        e.validate()
        return e

    @classmethod
    def from_raw(cls, raw: Mapping[str, Any]) -> "Event":
        """
        Zbuduj Event z niepewnych danych (np. z watchera).
        Uzupełni brakujące pola i zwaliduje.
        """
        e = cls(
            ts=str(raw.get("ts") or _now_iso()),
            name=str(raw.get("name") or ""),
            src=str(raw.get("src") or "unknown"),
            sev=str(raw.get("sev") or "info"),
            facts=dict(raw.get("facts") or {}),
            event_id=str(raw.get("event_id") or ""),
            schema=str(raw.get("schema") or "aicons.event/1"),
            host=raw.get("host") if raw.get("host") is not None else None,
        )
        e.fill_defaults()
        e.validate()
        return e
