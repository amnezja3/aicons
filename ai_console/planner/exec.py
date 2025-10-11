# -*- coding: utf-8 -*-
"""
ai_console.planner.tools.registry — rejestr narzędzi (MVP)

Zapewnia leniwe ładowanie klas narzędzi po nazwie „tool”.
Domyślnie rejestruje:
  - "pkg.apt"     -> AptTool
  - "svc.systemd" -> SystemdTool
  - "fs.edit"     -> FsEditTool
  - "sh"          -> ShTool

API:
    get("svc.systemd") -> <class SystemdTool>
    list_tools() -> ["pkg.apt", "svc.systemd", "fs.edit", "sh"]
    register("alias", "ai_console.planner.tools.svc_systemd", "SystemdTool")
"""
from __future__ import annotations

from importlib import import_module
from typing import Dict, Tuple, Type

from .tools.base import Tool  # tylko do typu (nie importujemy podklas tutaj)

# nazwa_tool → (moduł, klasa)
_TOOLS: Dict[str, Tuple[str, str]] = {
    "pkg.apt":     ("ai_console.planner.tools.pkg_apt", "AptTool"),
    "svc.systemd": ("ai_console.planner.tools.svc_systemd", "SystemdTool"),
    "fs.edit":     ("ai_console.planner.tools.fs_edit", "FsEditTool"),
    "sh":          ("ai_console.planner.tools.sh", "ShTool"),
}

# cache załadowanych klas
_CACHE: Dict[str, Type[Tool]] = {}


def register(tool_name: str, module_name: str, class_name: str) -> None:
    """
    Zarejestruj nowe narzędzie lub nadpisz istniejące mapowanie.
    """
    if not tool_name or not module_name or not class_name:
        raise ValueError("register: wymagane (tool_name, module_name, class_name)")
    _TOOLS[tool_name] = (module_name, class_name)
    # wyczyść ewentualny cache tego wpisu
    _CACHE.pop(tool_name, None)


def get(tool_name: str) -> Type[Tool]:
    """
    Zwróć klasę narzędzia dla danej nazwy. Rzuca KeyError, jeśli brak wpisu
    lub ImportError/AttributeError z owiniętą informacją, jeśli nie udało się załadować.
    """
    if tool_name in _CACHE:
        return _CACHE[tool_name]

    if tool_name not in _TOOLS:
        raise KeyError(f"Nieznane narzędzie: {tool_name!r}. Dostępne: {', '.join(sorted(_TOOLS))}")

    mod_name, cls_name = _TOOLS[tool_name]
    try:
        mod = import_module(mod_name)
        cls = getattr(mod, cls_name)
    except Exception as e:
        raise ImportError(f"Nie mogę załadować '{tool_name}' → {mod_name}.{cls_name}: {e}") from e

    # podstawowa weryfikacja typu (nie twarda — pozwalamy na kompatybilne klasy)
    if not hasattr(cls, "run"):
        raise TypeError(f"Narzędzie '{tool_name}' ({mod_name}.{cls_name}) nie wygląda na kompatybilne (brak metody run)")

    _CACHE[tool_name] = cls  # cache
    return cls


def list_tools() -> list[str]:
    """Zwróć listę nazw zarejestrowanych narzędzi."""
    return sorted(_TOOLS.keys())


__all__ = ["get", "list_tools", "register"]
