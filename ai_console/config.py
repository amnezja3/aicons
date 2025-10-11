# -*- coding: utf-8 -*-
"""
Konfiguracja aicons:
- Domyślne wartości (DEFAULTS)
- Ładowanie z /etc/aicons/policies.yaml (lub ze ścieżki wskazanej AICONS_CONFIG)
- Nadpisania przez zmienne środowiska z prefiksem AICONS_*
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

import yaml

from .paths import etc_dir

# Minimalny zestaw domyślnych flag/ustawień
DEFAULTS: Dict[str, Any] = {
    "features": {"llm": True, "expert_mode": True},
    "mode": {"view_only": False},
    "risk": {"max_allowed": "medium", "confirm_required_for": ["medium", "high"]},
    "exec": {
        "allow_shell_as_root": False,
        "path_whitelist": ["/usr/bin", "/usr/sbin", "/bin", "/sbin"],
    },
    "fs_edit": {"allow_paths": ["/etc", "/usr/local/etc"], "deny_paths": ["/etc/shadow", "/etc/passwd"]},
    "llm": {"enabled": True, "remote": False, "redaction_level": "strict"},
}


def _deep_merge(dst: Dict[str, Any], src: Dict[str, Any]) -> Dict[str, Any]:
    """Rekurencyjne łączenie słowników (src nadpisuje dst)."""
    for k, v in (src or {}).items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            dst[k] = _deep_merge(dict(dst[k]), v)
        else:
            dst[k] = v
    return dst


def _parse_env_value(val: str) -> Any:
    """Proste parsowanie wartości z ENV na bool/int/list/str."""
    v = val.strip()
    low = v.lower()
    if low in {"true", "yes", "1"}:
        return True
    if low in {"false", "no", "0"}:
        return False
    # lista rozdzielana przecinkami
    if "," in v:
        return [x.strip() for x in v.split(",") if x.strip()]
    # liczby
    try:
        if v.isdigit() or (v.startswith("-") and v[1:].isdigit()):
            return int(v)
        return float(v)
    except ValueError:
        return v


def _apply_env_overrides(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """
    Nadpisania przez ENV:
      AICONS_features.llm=false
      AICONS_llm.redaction_level=normal
      AICONS_mode.view_only=true
    Kropka oznacza zejście w głąb słownika.
    """
    prefix = "AICONS_"
    for key, raw in os.environ.items():
        if not key.startswith(prefix):
            continue
        path = key[len(prefix) :].split(".")
        if not path:
            continue
        cur = cfg
        for part in path[:-1]:
            if part not in cur or not isinstance(cur[part], dict):
                cur[part] = {}
            cur = cur[part]
        cur[path[-1]] = _parse_env_value(raw)
    return cfg


def _load_yaml(path: Path) -> Dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
            if not isinstance(data, dict):
                return {}
            return data
    except FileNotFoundError:
        return {}
    except Exception:
        # celowo nie przerywamy startu aplikacji
        return {}


@lru_cache(maxsize=1)
def load_config() -> Dict[str, Any]:
    """
    Zwraca zmergowaną konfigurację:
    DEFAULTS ← /etc/aicons/policies.yaml (lub AICONS_CONFIG) ← ENV (AICONS_*)
    """
    cfg = dict(DEFAULTS)

    # 1) plik konfiguracyjny
    cfg_path = os.environ.get("AICONS_CONFIG")
    if cfg_path:
        file_cfg = _load_yaml(Path(cfg_path))
    else:
        file_cfg = _load_yaml(etc_dir() / "policies.yaml")
    cfg = _deep_merge(cfg, file_cfg)

    # 2) nadpisania ENV
    cfg = _apply_env_overrides(cfg)

    return cfg
