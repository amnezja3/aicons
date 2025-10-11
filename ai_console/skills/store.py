# -*- coding: utf-8 -*-
"""
skills.store — przechowywanie „skills” (Tryb Eksperta)

Cele:
- Prosty magazyn oparty o pliki YAML/JSON (user/system).
- API do odczytu i modyfikacji w pamięci z możliwością zapisu.
- Walidacja minimalna pól i normalizacja.

Lokalizacje domyślne:
- System:  /etc/aicons/skills.yaml          (opcjonalnie)
- Użytk.:  $XDG_CONFIG_HOME/aicons/skills.yaml  lub ~/.config/aicons/skills.yaml

Format YAML (lista rekordów):
- id: unikalny identyfikator (string)
- nl: natural language (string)
- template: szablon komendy (string, Python .format)
- params: mapa definicji parametrów (opcjonalnie)
- tags: lista tagów (opcjonalnie)
- desc: opis (opcjonalnie)

Przykład:
- id: open_port
  nl: "otwórz port 443"
  template: "sudo ufw allow {port}/tcp"
  params:
    port: { type: int, min: 1, max: 65535, default: 443 }
  tags: [security, ufw]
  desc: "Otwiera port w UFW (TCP)."

Uwaga:
- W razie konfliktu `id` — wariant użytkownika nadpisuje systemowy.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

import yaml

from ..paths import etc_dir

Skill = Dict[str, Any]


def _xdg_config_home() -> Path:
    xdg = os.getenv("XDG_CONFIG_HOME")
    return Path(xdg) if xdg else Path.home() / ".config"


def _user_skills_path() -> Path:
    return _xdg_config_home() / "aicons" / "skills.yaml"


def _system_skills_path() -> Path:
    return etc_dir() / "skills.yaml"


def _load_yaml_or_json(path: Path) -> List[Skill]:
    """
    Wczytaj listę skills z YAML lub JSON.
    Zwróć [] jeśli plik nie istnieje lub jest pusty/błędny.
    """
    try:
        if not path.exists():
            return []
        text = path.read_text(encoding="utf-8")
        if not text.strip():
            return []
        # Najpierw spróbuj YAML (obsłuży też JSON) — safe_load
        data = yaml.safe_load(text)
        if data is None:
            return []
        if isinstance(data, dict):
            # wspieramy też mapę {id: {skill..}} — zamień na listę
            items = []
            for sid, body in data.items():
                if isinstance(body, dict):
                    body.setdefault("id", sid)
                    items.append(body)
            return items
        if isinstance(data, list):
            return [s for s in data if isinstance(s, dict)]
        # w ostateczności spróbuj jawnego JSON-a
        data = json.loads(text)
        if isinstance(data, list):
            return [s for s in data if isinstance(s, dict)]
        return []
    except Exception:
        return []


def _ensure_user_parent_dir(path: Path) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass


def _validate_skill(s: Mapping[str, Any]) -> Optional[str]:
    # minimalna walidacja
    if not isinstance(s.get("id"), str) or not s["id"].strip():
        return "brak/nieprawidłowe 'id'"
    if not (isinstance(s.get("nl"), str) or isinstance(s.get("template"), str)):
        return "wymagane przynajmniej jedno z: 'nl' lub 'template'"
    params = s.get("params")
    if params is not None and not isinstance(params, Mapping):
        return "'params' musi być mapą (dict)"
    tags = s.get("tags")
    if tags is not None and not isinstance(tags, (list, tuple)):
        return "'tags' musi być listą"
    return None


def _normalize_skill(s: Mapping[str, Any]) -> Skill:
    norm: Skill = {
        "id": str(s.get("id", "")).strip(),
        "nl": str(s.get("nl", "")).strip(),
        "template": str(s.get("template", "")).strip(),
        "params": dict(s.get("params") or {}),
        "tags": list(s.get("tags") or []),
        "desc": str(s.get("desc", "")).strip(),
    }
    return norm


@dataclass
class SkillsStore:
    """
    Magazyn skillów trzymający rekordy w pamięci oraz ścieżki źródłowe.
    - System i User są łączone; user nadpisuje system po `id`.
    - Można dodawać/usuwać w runtime i zapisywać do ścieżki użytkownika.
    """
    system_path: Path = _system_skills_path()
    user_path: Path = _user_skills_path()
    _skills_by_id: Dict[str, Skill] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        self.reload()

    # --- IO -----------------------------------------------------------------

    def reload(self) -> None:
        system = _load_yaml_or_json(self.system_path)
        user = _load_yaml_or_json(self.user_path)

        combined: Dict[str, Skill] = {}
        for s in system:
            if _validate_skill(s) is None:
                ss = _normalize_skill(s)
                combined[ss["id"]] = ss
        for s in user:
            if _validate_skill(s) is None:
                ss = _normalize_skill(s)
                # user nadpisuje
                combined[ss["id"]] = ss

        self._skills_by_id = combined

    def save_user(self) -> None:
        """
        Zapisz aktualny stan do pliku użytkownika (YAML).
        Zapisujemy tylko te rekordy, które pochodzą z usera lub zostały zmodyfikowane.
        Na tym etapie: zapisujemy wszystko jako „snapshot” do user_path.
        """
        _ensure_user_parent_dir(self.user_path)
        skills_list = list(self._skills_by_id.values())
        try:
            text = yaml.safe_dump(skills_list, sort_keys=False, allow_unicode=True)
        except Exception:
            # fallback awaryjny — JSON
            text = json.dumps(skills_list, ensure_ascii=False, indent=2)
        self.user_path.write_text(text, encoding="utf-8")

    # --- CRUD ----------------------------------------------------------------

    def get_all(self) -> Iterable[Skill]:
        return list(self._skills_by_id.values())

    def get(self, skill_id: str) -> Optional[Skill]:
        return self._skills_by_id.get(skill_id)

    def upsert(self, skill: Mapping[str, Any]) -> None:
        err = _validate_skill(skill)
        if err:
            raise ValueError(f"Skill nieprawidłowy: {err}")
        ss = _normalize_skill(skill)
        self._skills_by_id[ss["id"]] = ss

    def remove(self, skill_id: str) -> bool:
        return self._skills_by_id.pop(skill_id, None) is not None

    # --- Wygodne dodawanie NL→template --------------------------------------

    def add_simple(
        self,
        *,
        skill_id: str,
        nl: str,
        template: str,
        params: Optional[Mapping[str, Any]] = None,
        tags: Optional[Iterable[str]] = None,
        desc: str = "",
        save: bool = False,
    ) -> None:
        self.upsert(
            {
                "id": skill_id,
                "nl": nl,
                "template": template,
                "params": dict(params or {}),
                "tags": list(tags or []),
                "desc": desc,
            }
        )
        if save:
            self.save_user()


__all__ = ["SkillsStore"]
