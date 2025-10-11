# -*- coding: utf-8 -*-
"""
planner.guard — walidacje i polityki wykonania (MVP)

Zakres (MVP):
- Sprawdzenie, czy plan nie jest pusty.
- Polityka ryzyka: blokada kroków ponad `risk.max_allowed`.
- Polityka root: np. zabronione `sh` z `requires_root` jeśli `exec.allow_shell_as_root` = False.
- Polityka edycji plików: allow/deny paths dla `fs.edit`.

API:
    errs = validate_plan(plan)   # plan: Plan lub dict-kompatybilny

Uwaga:
- Funkcja zwraca LISTĘ BŁĘDÓW. Brak błędów => plan może iść dalej do preview/exec.
- Walidacje są „statyczne” (na danych), nie uruchamiamy żadnych komend.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

from ..config import load_config

# Typy luźne – działamy zarówno z dataclass Plan/Step jak i dictami
def _get(obj: Any, key: str, default=None):
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _iter_steps(plan: Any) -> Iterable[Any]:
    steps = _get(plan, "steps", [])
    return steps or []


# --- Polityki / konfiguracja ------------------------------------------------

def _cfg() -> Dict[str, Any]:
    cfg = load_config() or {}
    return cfg if isinstance(cfg, dict) else {}


def _risk_level_num(name: str) -> int:
    return {"low": 1, "medium": 2, "high": 3}.get((name or "").lower(), 2)


def _max_allowed_risk(cfg: Mapping[str, Any]) -> int:
    level = _get(cfg.get("risk", {}), "max_allowed", "medium")
    return _risk_level_num(str(level))


def _fs_allow_paths(cfg: Mapping[str, Any]) -> List[str]:
    return list(_get(cfg.get("fs_edit", {}), "allow_paths", []))


def _fs_deny_paths(cfg: Mapping[str, Any]) -> List[str]:
    # twarde bezpieczniki + polityka z configa
    base = ["/etc/shadow", "/etc/passwd"]
    return base + list(_get(cfg.get("fs_edit", {}), "deny_paths", []))


def _allow_shell_as_root(cfg: Mapping[str, Any]) -> bool:
    return bool(_get(cfg.get("exec", {}), "allow_shell_as_root", False))


# --- Helpery ścieżek --------------------------------------------------------

def _normalize_abs(p: str) -> Optional[Path]:
    try:
        path = Path(p).expanduser()
        # Użyj resolve z strict=False, żeby nie wymagać istnienia; normalizujemy segmenty.
        return path.resolve(strict=False)
    except Exception:
        return None


def _is_under(path: Path, prefixes: Iterable[str]) -> bool:
    """Czy path zaczyna się którymś z dozwolonych prefiksów (po normalizacji)."""
    ps = str(path)
    for pref in prefixes:
        try:
            pref_p = _normalize_abs(pref)
            if pref_p and (ps == str(pref_p) or ps.startswith(str(pref_p) + "/")):
                return True
        except Exception:
            continue
    return False


def _matches_any(path: Path, prefixes: Iterable[str]) -> bool:
    """Czy path ma prefiks z listy (używane dla deny)."""
    return _is_under(path, prefixes)


# --- Walidacje narzędzi -----------------------------------------------------

def _validate_fs_edit(step: Any, cfg: Mapping[str, Any]) -> List[str]:
    errs: List[str] = []
    args = _get(step, "args", {}) or {}
    # akceptowane klucze ścieżki
    path_val = args.get("path") or args.get("file") or args.get("target")
    if not isinstance(path_val, str) or not path_val.strip():
        errs.append("fs.edit: brak ścieżki (args.path/file/target)")
        return errs

    p = _normalize_abs(path_val)
    if not p:
        errs.append(f"fs.edit: nieprawidłowa ścieżka: {path_val!r}")
        return errs
    if not str(p).startswith("/"):
        errs.append(f"fs.edit: ścieżka musi być absolutna: {p}")
        return errs

    deny = _fs_deny_paths(cfg)
    if deny and _matches_any(p, deny):
        errs.append(f"fs.edit: ścieżka zabroniona przez deny_paths: {p}")
        return errs

    allow = _fs_allow_paths(cfg)
    if allow and not _is_under(p, allow):
        errs.append(f"fs.edit: ścieżka poza allow_paths: {p}")
    return errs


def _validate_svc_systemd(step: Any) -> List[str]:
    errs: List[str] = []
    args = _get(step, "args", {}) or {}
    unit = args.get("unit")
    if not isinstance(unit, str) or not unit.strip():
        errs.append("svc.systemd: wymagany args.unit (np. 'nginx.service')")
    return errs


def _validate_sh(step: Any, cfg: Mapping[str, Any]) -> List[str]:
    errs: List[str] = []
    requires_root = bool(_get(step, "requires_root", False))
    if requires_root and not _allow_shell_as_root(cfg):
        errs.append("sh: requires_root=True zabronione przez exec.allow_shell_as_root=false")
    # Opcjonalnie: możesz sprawdzić obecność 'argv' lub 'cmd'
    args = _get(step, "args", {}) or {}
    if not args:
        errs.append("sh: brak args (oczekiwane np. {'argv': ['ls','-l']})")
    return errs


# --- Główna walidacja planu -------------------------------------------------

def validate_plan(plan: Any) -> List[str]:
    """
    Zwróć listę błędów polityk/bezpieczeństwa.
    """
    cfg = _cfg()
    errs: List[str] = []

    # pusta lista kroków
    steps = list(_iter_steps(plan))
    if not steps:
        return ["empty plan"]

    # Polityka ryzyka — globalny limit
    max_risk_num = _max_allowed_risk(cfg)

    for idx, step in enumerate(steps):
        title = _get(step, "title", "") or f"step#{idx+1}"
        tool = str(_get(step, "tool", "")).strip()
        risk = str(_get(step, "risk", "low")).lower()
        requires_root = bool(_get(step, "requires_root", False))

        # 1) risk vs policy
        if _risk_level_num(risk) > max_risk_num:
            errs.append(f"{title}: risk '{risk}' przekracza policy risk.max_allowed")

        # 2) per-tool walidacje
        if tool in {"fs.edit", "fs_edit"}:
            errs.extend(_prefix(title, _validate_fs_edit(step, cfg)))
        elif tool in {"svc.systemd", "svc_systemd"}:
            errs.extend(_prefix(title, _validate_svc_systemd(step)))
        elif tool in {"sh"}:
            errs.extend(_prefix(title, _validate_sh(step, cfg)))
        else:
            # dla nieznanego narzędzia tylko lekki check
            if not tool:
                errs.append(f"{title}: brak 'tool'")

        # 3) Wskazówka dot. roota — nie błąd, ale jeśli ktoś chce zgłaszać, można dodać politykę
        # if requires_root and some_policy_denies_root:
        #     errs.append(f"{title}: requires_root zabronione polityką")

    return errs


def _prefix(title: str, sub_errs: List[str]) -> List[str]:
    return [f"{title}: {e}" for e in sub_errs]
