# -*- coding: utf-8 -*-
"""
planner.tools.base — wspólne interfejsy i klasa bazowa narzędzi (MVP)

Cel:
- Ujednolicone API uruchamiania kroków planu w trybie „preview” (symulacja) i „apply”.
- Standardowy wynik: ToolResult(preview, commands, changes, rc, stdout, stderr, took_ms).
- Opcjonalne snapshoty przed/po (dla wyliczenia `changes`) oraz rollback.

Konwencja implementacji narzędzi:
- Nadpisz metody:
    - prepare(args) -> dict            # walidacja/normalizacja argumentów
    - simulate(args) -> (text, rc)     # zbuduj podgląd (bez efektów ubocznych)
    - execute(args) -> (stdout, rc)    # wykonaj operację; stdout/stderr logujemy w ToolResult
    - snapshot(args) -> dict           # mierz stan (np. treść pliku), by policzyć `changes`
    - rollback(snap, args) -> (text, rc)  # cofnięcie (jeśli CAP["rollback"] = True)
- Opcjonalnie ustaw `name` i `CAP` (zdolności narzędzia).

MVP:
- Klasa Tool z `run(args, dry_run=True, take_snapshot=False)`.

Uwaga:
- `commands` to lista „propozycji komend” (np. argv) które narzędzie zamierza wykonać;
  klasa bazowa ich nie generuje — to zadanie konkretnego narzędzia (np. sh, fs.edit).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple


# --- Wynik narzędzia --------------------------------------------------------

@dataclass
class ToolResult:
    ok: bool
    rc: int
    preview: str = ""               # podgląd (opis kroków/co się stanie)
    commands: List[str] = field(default_factory=list)  # planowane/wykonane komendy do audytu
    changes: List[Dict[str, Any]] = field(default_factory=list)  # diff stanu (wysokopoziomowo)
    stdout: str = ""
    stderr: str = ""
    took_ms: int = 0


# --- Klasa bazowa -----------------------------------------------------------

class Tool:
    name = "base"
    CAP = {"simulate": True, "rollback": False, "requires_tty": False}

    # --- Punkty rozszerzeń dla narzędzi ---

    def prepare(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """Walidacja/normalizacja argumentów. Domyślnie zwraca kopię args."""
        return dict(args or {})

    def simulate(self, args: Dict[str, Any]) -> Tuple[str, int]:
        """Zbuduj podgląd (bez zmian w systemie). Zwraca (text, rc)."""
        return ("", 0)

    def execute(self, args: Dict[str, Any]) -> Tuple[str, int]:
        """Wykonaj operację. Zwraca (stdout, rc)."""
        return ("", 0)

    def snapshot(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """
        Złap stan przed/po by policzyć `changes` (np. treść pliku, owner, uprawnienia).
        Domyślnie brak.
        """
        return {}

    def rollback(self, snap: Dict[str, Any], args: Dict[str, Any]) -> Tuple[str, int]:
        """Cofnij zmianę korzystając z `snap` (jeśli CAP['rollback'])."""
        return ("", 0)

    # --- Główna metoda uruchomienia ---

    def run(
        self,
        args: Dict[str, Any],
        *,
        dry_run: bool = True,
        take_snapshot: bool = False,
    ) -> ToolResult:
        """
        Uruchom narzędzie:
        - dry_run=True  → simulate()
        - dry_run=False → execute(); opcjonalnie snapshot() przed i po, by policzyć `changes`

        Zwraca ToolResult spójny dla TUI/exec/logów.
        """
        a = self.prepare(args)
        start = time.monotonic()
        pre_snap: Dict[str, Any] = {}
        post_snap: Dict[str, Any] = {}
        preview = ""
        stdout = ""
        rc = 0

        try:
            if dry_run:
                if not self.CAP.get("simulate", True):
                    preview, rc = ("(brak trybu symulacji dla tego narzędzia)", 0)
                else:
                    preview, rc = self.simulate(a)
                ok = (rc == 0)
                took = int((time.monotonic() - start) * 1000)
                return ToolResult(
                    ok=ok,
                    rc=rc,
                    preview=str(preview or "").strip(),
                    commands=[],         # konkretne narzędzia mogą nadpisać w swoich klasach
                    changes=[],
                    stdout="",
                    stderr="",
                    took_ms=took,
                )

            # APPLY
            if take_snapshot:
                pre_snap = self.snapshot(a)

            stdout, rc = self.execute(a)

            if take_snapshot:
                post_snap = self.snapshot(a)
                changes = _diff_snapshots(pre_snap, post_snap)
            else:
                changes = []

            ok = (rc == 0)
            took = int((time.monotonic() - start) * 1000)

            return ToolResult(
                ok=ok,
                rc=rc,
                preview=str(preview or "").strip(),
                commands=[],
                changes=changes,
                stdout=str(stdout or ""),
                stderr="",
                took_ms=took,
            )
        except Exception as e:
            took = int((time.monotonic() - start) * 1000)
            return ToolResult(
                ok=False,
                rc=1,
                preview="",
                commands=[],
                changes=[],
                stdout="",
                stderr=f"{self.name}: exception: {e}",
                took_ms=took,
            )


# --- Prosty diff snapshotów -------------------------------------------------

def _diff_snapshots(a: Dict[str, Any], b: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Bardzo proste porównanie dwóch słowników stanu:
    - wykrywa klucze added/removed/changed (shallow)
    Zwraca listę wpisów: {"key": "...", "kind": "added|removed|changed", "old": ..., "new": ...}
    """
    changes: List[Dict[str, Any]] = []
    a_keys = set(a.keys())
    b_keys = set(b.keys())

    for k in sorted(a_keys - b_keys):
        changes.append({"key": k, "kind": "removed", "old": a.get(k)})

    for k in sorted(b_keys - a_keys):
        changes.append({"key": k, "kind": "added", "new": b.get(k)})

    for k in sorted(a_keys & b_keys):
        if a.get(k) != b.get(k):
            changes.append({"key": k, "kind": "changed", "old": a.get(k), "new": b.get(k)})

    return changes


__all__ = ["Tool", "ToolResult"]
