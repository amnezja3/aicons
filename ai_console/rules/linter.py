# -*- coding: utf-8 -*-
"""
rules.linter — walidacja plików reguł (MVP)

Sprawdza:
- Parsowalność YAML/JSON i typ top-level (lista lub mapa id->rule).
- Wymagane pola w regule: id, match.name, actions.plan[*].(title, tool)
- Typy podstawowe (string/bool/list/dict) i wartości dozwolone (risk).
- „Suche” uruchomienie DSL: syntaktyka `where` oraz `when` dla kroków (na pustym evencie).
- (Opcjonalnie) walidacja JSON Schema, jeśli dostępny `jsonschema`.

Zwraca: listę błędów (strings). Pusta lista = OK.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Tuple

import yaml

from .dsl import DSLSyntaxError, eval_where, make_context
from .engine import load_rules as _load_rules_for_mapsupport

# Opcjonalny walidator JSON Schema (jeśli biblioteka jest zainstalowana)
try:
    import json
    from jsonschema import Draft7Validator  # type: ignore
    _HAVE_JSONSCHEMA = True
except Exception:  # pragma: no cover
    _HAVE_JSONSCHEMA = False

_ID_RE = re.compile(r"^[A-Z0-9_.\-]+$")
_EVENT_NAME_RE = re.compile(r"^[a-z][a-z0-9_.\-]*$")
_RISK_SET = {"low", "medium", "high"}


def _load_yaml_or_json_with_map_support(path: Path) -> List[Dict[str, Any]]:
    """
    Wczytaj reguły z pliku:
    - lista reguł LUB mapa id -> reguła (wtedy wstawiamy id do obiektu).
    Zwraca listę (może być pustą). Rzuca ValueError przy błędzie parsowania.
    """
    text = path.read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    if data is None:
        return []
    if isinstance(data, list):
        return [dict(x) for x in data if isinstance(x, Mapping)]
    if isinstance(data, Mapping):
        out = []
        for rid, body in data.items():
            if isinstance(body, Mapping):
                r = dict(body)
                r.setdefault("id", rid)
                out.append(r)
        return out
    raise ValueError("Top-level musi być listą lub mapą id->rule.")


def _validate_schema_optional(rules: List[Dict[str, Any]], schema_path: Path) -> List[str]:
    """Walidacja via JSON Schema jeśli dostępny jsonschema i schema istnieje."""
    if not _HAVE_JSONSCHEMA or not schema_path.exists():
        return []
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        v = Draft7Validator(schema)
        # Uwaga: nasza schema przyjmuje array — opakowujemy w całość
        errors = []
        for err in v.iter_errors(rules):
            errors.append(f"schema: {err.message} at {'/'.join(str(x) for x in err.path)}")
        return errors
    except Exception as e:
        # Nie blokuj — traktuj jako ostrzeżenie
        return [f"schema: błąd walidacji JSON Schema: {e}"]


def _err(path: str, idx: int, msg: str) -> str:
    return f"{path}: rule[{idx}] {msg}"


def _validate_rule_struct(path: str, idx: int, r: Mapping[str, Any]) -> List[str]:
    errs: List[str] = []

    rid = str(r.get("id", "")).strip()
    if not rid:
        errs.append(_err(path, idx, "brak 'id'"))
    elif not _ID_RE.match(rid):
        errs.append(_err(path, idx, f"nieprawidłowe 'id' (regex {_ID_RE.pattern})"))

    m = r.get("match") or {}
    if not isinstance(m, Mapping):
        errs.append(_err(path, idx, "'match' musi być mapą"))
    else:
        name = str(m.get("name", "")).strip()
        if not name:
            errs.append(_err(path, idx, "brak 'match.name'"))
        elif not _EVENT_NAME_RE.match(name):
            errs.append(_err(path, idx, f"match.name ma zły format (regex {_EVENT_NAME_RE.pattern})"))

        where = m.get("where")
        if where is not None and not isinstance(where, str):
            errs.append(_err(path, idx, "match.where musi być stringiem"))

    a = r.get("actions") or {}
    if not isinstance(a, Mapping):
        errs.append(_err(path, idx, "'actions' musi być mapą"))
        return errs

    plan = a.get("plan")
    if not isinstance(plan, list) or not plan:
        errs.append(_err(path, idx, "'actions.plan' musi być niepustą listą"))
        return errs

    for sidx, step in enumerate(plan):
        if not isinstance(step, Mapping):
            errs.append(_err(path, idx, f"plan[{sidx}] musi być mapą"))
            continue
        title = step.get("title")
        tool = step.get("tool")
        if not isinstance(title, str) or not title.strip():
            errs.append(_err(path, idx, f"plan[{sidx}].title musi być niepustym stringiem"))
        if not isinstance(tool, str) or not tool.strip():
            errs.append(_err(path, idx, f"plan[{sidx}].tool musi być niepustym stringiem"))

        args = step.get("args", {})
        if args is not None and not isinstance(args, Mapping):
            errs.append(_err(path, idx, f"plan[{sidx}].args musi być mapą (lub pominięte)"))

        risk = step.get("risk", "low")
        if risk not in _RISK_SET:
            errs.append(_err(path, idx, f"plan[{sidx}].risk musi być w {_RISK_SET}"))

        when = step.get("when")
        if when is not None and not isinstance(when, str):
            errs.append(_err(path, idx, f"plan[{sidx}].when musi być stringiem"))

    return errs


def _dry_run_dsl(path: str, idx: int, r: Mapping[str, Any]) -> List[str]:
    """
    „Suche” sprawdzenie wyrażeń DSL: parsujemy je z kontekstem pustego eventu.
    Nie wymagamy, żeby warunek zwrócił True — chodzi o złapanie błędów składni.
    """
    errs: List[str] = []
    empty_event = {
        "name": r.get("match", {}).get("name"),
        "src": "",
        "sev": "info",
        "ts": "",
        "facts": {},
    }

    # match.where
    where = (r.get("match") or {}).get("where")
    if isinstance(where, str) and where.strip():
        try:
            eval_where(empty_event, where)
        except DSLSyntaxError as e:
            errs.append(_err(path, idx, f"match.where DSL error: {e}"))

    # steps[*].when
    for sidx, step in enumerate((r.get("actions") or {}).get("plan") or []):
        if not isinstance(step, Mapping):
            continue
        when = step.get("when")
        if isinstance(when, str) and when.strip():
            try:
                eval_where(empty_event, when)
            except DSLSyntaxError as e:
                errs.append(_err(path, idx, f"plan[{sidx}].when DSL error: {e}"))

    return errs


def lint_rules(path: str) -> List[str]:
    """
    Waliduj plik reguł i zwróć listę błędów (pusta lista = OK).
    """
    p = Path(path)
    errs: List[str] = []

    if not p.exists():
        return [f"{path}: not found"]

    # 1) Wczytanie z obsługą mapy id->rule
    try:
        rules = _load_yaml_or_json_with_map_support(p)
    except Exception as e:
        return [f"{path}: yaml/json error: {e}"]

    if not isinstance(rules, list):
        return [f"{path}: rules: expected list at top level"]

    # 2) (opcjonalnie) JSON Schema
    schema_path = Path(__file__).with_suffix("").parent / "schemas" / "rule.schema.json"
    errs.extend(_validate_schema_optional(rules, schema_path))

    # 3) Struktura i typy + 4) suche DSL
    for idx, r in enumerate(rules):
        errs.extend(_validate_rule_struct(path, idx, r))
        errs.extend(_dry_run_dsl(path, idx, r))

    return errs
