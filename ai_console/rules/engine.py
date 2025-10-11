# -*- coding: utf-8 -*-
"""
rules.engine — dopasowanie Event → Plan (MVP)

Zadania:
- Wybór reguły na podstawie `match.name` oraz opcjonalnego `match.where` (DSL).
- Budowa planu: filtr `step.when`, proste template'owanie pól step/title/args
  w stylu Jinja-lite: używamy `{{ facts.service }}` / `{{ name }}` / `{{ sev }}` itd.
- Zwracamy pierwszy pasujący plan (domyślnie), albo listę wszystkich — wg parametru.

Wejście (reguła — patrz rule.schema.json):
  - id: "R_SVC_FLAP"
  - match: { name: "svc.flap", where: "facts.restarts_1m >= 3" }
  - actions:
      summary: "Restart usługi {{ facts.service }}"
      plan:
        - title: "Restart {{ facts.service }}"
          tool: "svc.systemd"
          args: { action: "restart", unit: "{{ facts.service }}.service" }
          risk: "medium"
          requires_root: true
          when: "facts.service in ['nginx','apache2']"

Publiczne API:
- match(event: dict, rules: list[dict], *, first_only=True) -> dict | list[dict] | None
- render_template(value, ctx) -> value_with_placeholders_resolved
"""
from __future__ import annotations

import re
from copy import deepcopy
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import yaml  # opcjonalnie używane w helperze load_rules()

from .dsl import eval_where, make_context

# --- Prosty resolver {{ dotted.path }} --------------------------------------

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_\.]*)\s*\}\}")

def _get_dotted(ctx: Mapping[str, Any], dotted: str) -> Any:
    """Pobierz wartość z kontekstu po kropkowanej ścieżce (np. 'facts.service')."""
    cur: Any = ctx
    for part in dotted.split("."):
        if isinstance(cur, Mapping) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def render_template(value: Any, ctx: Mapping[str, Any]) -> Any:
    """
    Zastąp wystąpienia `{{ dotted.path }}` w stringach wartościami z kontekstu.
    - Jeśli placeholder nie zostanie rozwiązany → pozostaw w oryginale.
    - Dla typów innych niż str — rekurencyjnie przejdź po dict/list.
    """
    if value is None:
        return None
    if isinstance(value, str):
        def _repl(m: re.Match) -> str:
            key = m.group(1)
            v = _get_dotted(ctx, key)
            return str(v) if v is not None else m.group(0)
        return _PLACEHOLDER_RE.sub(_repl, value)
    if isinstance(value, list):
        return [render_template(v, ctx) for v in value]
    if isinstance(value, tuple):
        return type(value)(render_template(v, ctx) for v in value)
    if isinstance(value, Mapping):
        return {k: render_template(v, ctx) for k, v in value.items()}
    return value


# --- Dopasowanie reguł ------------------------------------------------------

def _rule_enabled(rule: Mapping[str, Any]) -> bool:
    return bool(rule.get("enabled", True))


def _rule_matches_event(rule: Mapping[str, Any], event: Mapping[str, Any]) -> bool:
    m = rule.get("match") or {}
    name_ok = (m.get("name") == event.get("name"))
    if not name_ok:
        return False
    where_expr = m.get("where")
    return eval_where(event, where_expr)


def _build_plan_for_rule(rule: Mapping[str, Any], event: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    actions = rule.get("actions") or {}
    steps = list(actions.get("plan") or [])
    if not steps:
        return None

    ctx = make_context(event)

    out_steps: List[Dict[str, Any]] = []
    for st in steps:
        st = dict(st or {})
        # per-step when
        if not eval_where(event, st.get("when")):
            continue
        # templating: title + args (rekurencyjnie)
        if "title" in st:
            st["title"] = render_template(st["title"], ctx)
        if "args" in st:
            st["args"] = render_template(st["args"], ctx)
        # domyślne wartości
        st.setdefault("risk", "low")
        st.setdefault("requires_root", False)
        out_steps.append(st)

    if not out_steps:
        return None

    # summary z templatingiem
    summary = actions.get("summary")
    if isinstance(summary, str):
        summary = render_template(summary, ctx)
    else:
        # fallback: zbuduj krótki opis na podstawie eventu
        summary = f"Plan dla {event.get('name')}"

    return {
        "rule_id": rule.get("id"),
        "intent": actions.get("intent", "auto"),
        "summary": summary,
        "steps": out_steps,
    }


def match(event: Mapping[str, Any], rules: Iterable[Mapping[str, Any]], *, first_only: bool = True):
    """
    Dopasuj event do reguł i zbuduj plan(y).
    - first_only=True → zwraca pierwszy pasujący plan lub None
    - first_only=False → lista wszystkich pasujących planów (może być pusta)
    """
    matched: List[Dict[str, Any]] = []
    for rule in rules or []:
        if not _rule_enabled(rule):
            continue
        if not _rule_matches_event(rule, event):
            continue
        plan = _build_plan_for_rule(rule, event)
        if plan:
            if first_only:
                return plan
            matched.append(plan)
    return None if first_only else matched


# --- Helpery IO (opcjonalne, użyteczne dla lintera/testów) ------------------

def load_rules(path: str) -> List[Dict[str, Any]]:
    """
    Wczytaj reguły z pliku YAML/JSON. Zwróć listę (może być pusta).
    Przy błędzie parsowania — podnieś ValueError (by linter/rules_lint to zobaczył).
    """
    p = path
    try:
        text = open(p, "r", encoding="utf-8").read()
        data = yaml.safe_load(text)
        if data is None:
            return []
        if isinstance(data, list):
            return [dict(x) for x in data if isinstance(x, Mapping)]
        if isinstance(data, Mapping):
            # wspieramy mapę id->rule
            out = []
            for rid, body in data.items():
                if isinstance(body, Mapping):
                    r = dict(body)
                    r.setdefault("id", rid)
                    out.append(r)
            return out
        raise ValueError("Plik reguł musi zawierać listę lub mapę.")
    except Exception as e:
        raise ValueError(f"Nie można wczytać reguł z {path}: {e}") from e


__all__ = ["render_template", "match", "load_rules"]
