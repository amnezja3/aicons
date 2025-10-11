# -*- coding: utf-8 -*-
"""
rules.dsl — mini-język warunków (MVP)

Cel:
- Bezpieczne ewaluowanie prostych wyrażeń tekstowych z dostępem do pól zdarzenia.
- Dozwolone operatory: ==, !=, <, <=, >, >=, and, or, not, in
- Literale: int/float/str/bool/None, list/tuple
- Odwołania do kontekstu: name, src, sev, ts, facts oraz kropkowane klucze (np. facts.service)

API:
    ok = eval_where(event_dict, "name == 'svc.flap' and facts.restarts_1m >= 3")
    ok = eval_when(step_context, "facts.service in ['nginx','apache2']")

Wyrażenia są parsowane przez ast, a następnie interpretowane przez bezpieczny evaluator
z whitelistą nodów i operatorów. Brak eval/exec, brak dostępu do __dunder__.
"""
from __future__ import annotations

import ast
from typing import Any, Dict, Mapping, Optional


class DSLSyntaxError(ValueError):
    """Błąd składni lub użycia niedozwolonych konstrukcji w DSL."""


# --- Pomoc: dostęp do słowników jak do atrybutów ----------------------------

def _dict_get(obj: Any, key: str, default: Any = None) -> Any:
    """Łagodny get: dla dict zwraca obj.get(key), w p.p. getattr jeśli istnieje."""
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    try:
        return getattr(obj, key)
    except Exception:
        return default


# --- Ewalutor AST -----------------------------------------------------------

_ALLOWED_BINOPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod)  # ewentualnie przydatne
_ALLOWED_CMPOPS = (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn)
_ALLOWED_BOOL_OPS = (ast.And, ast.Or)
_ALLOWED_UNARY_OPS = (ast.Not, ast.USub, ast.UAdd)


class _SafeEval(ast.NodeVisitor):
    def __init__(self, context: Mapping[str, Any]):
        self.ctx = dict(context)

    # --- Główne wejście
    def eval(self, expr: str) -> Any:
        try:
            tree = ast.parse(expr, mode="eval")
        except SyntaxError as e:
            raise DSLSyntaxError(f"Błąd składni DSL: {e}") from e
        return self.visit(tree.body)

    # --- Literale / kolekcje
    def visit_Constant(self, node: ast.Constant):
        return node.value

    def visit_List(self, node: ast.List):
        return [self.visit(e) for e in node.elts]

    def visit_Tuple(self, node: ast.Tuple):
        return tuple(self.visit(e) for e in node.elts)

    def visit_Dict(self, node: ast.Dict):
        return {self.visit(k): self.visit(v) for k, v in zip(node.keys, node.values)}

    # --- Nazwy i atrybuty
    def visit_Name(self, node: ast.Name):
        if node.id.startswith("__"):
            raise DSLSyntaxError("Niedozwolona nazwa")
        return self.ctx.get(node.id, None)

    def visit_Attribute(self, node: ast.Attribute):
        base = self.visit(node.value)
        if node.attr.startswith("__"):
            raise DSLSyntaxError("Niedozwolony atrybut")
        # traktuj atrybut jako klucz w dict
        return _dict_get(base, node.attr, None)

    def visit_Subscript(self, node: ast.Subscript):
        base = self.visit(node.value)
        key = self.visit(node.slice)
        try:
            if isinstance(base, Mapping):
                return base.get(key, None)
            return base[key]
        except Exception:
            return None

    def visit_Index(self, node: ast.Index):  # py<3.9 compat (nie szkodzi)
        return self.visit(node.value)

    # --- Operatory logiczne / porównania / unarne
    def visit_BoolOp(self, node: ast.BoolOp):
        if not isinstance(node.op, _ALLOWED_BOOL_OPS):
            raise DSLSyntaxError("Niedozwolony operator boolowski")
        if isinstance(node.op, ast.And):
            v = True
            for val in node.values:
                v = v and bool(self.visit(val))
                if not v:
                    break
            return v
        else:  # Or
            v = False
            for val in node.values:
                v = v or bool(self.visit(val))
                if v:
                    break
            return v

    def visit_Compare(self, node: ast.Compare):
        left = self.visit(node.left)
        result = True
        for op, comparator in zip(node.ops, node.comparators):
            right = self.visit(comparator)
            result = result and self._apply_cmp(op, left, right)
            left = right
            if not result:
                break
        return result

    def _apply_cmp(self, op, a, b) -> bool:
        if isinstance(op, ast.Eq):
            return a == b
        if isinstance(op, ast.NotEq):
            return a != b
        if isinstance(op, ast.Lt):
            try:
                return a < b
            except Exception:
                return False
        if isinstance(op, ast.LtE):
            try:
                return a <= b
            except Exception:
                return False
        if isinstance(op, ast.Gt):
            try:
                return a > b
            except Exception:
                return False
        if isinstance(op, ast.GtE):
            try:
                return a >= b
            except Exception:
                return False
        if isinstance(op, ast.In):
            try:
                return a in b
            except Exception:
                return False
        if isinstance(op, ast.NotIn):
            try:
                return a not in b
            except Exception:
                return False
        raise DSLSyntaxError("Niedozwolony operator porównania")

    def visit_UnaryOp(self, node: ast.UnaryOp):
        if not isinstance(node.op, _ALLOWED_UNARY_OPS):
            raise DSLSyntaxError("Niedozwolony operator unarny")
        operand = self.visit(node.operand)
        if isinstance(node.op, ast.Not):
            return not bool(operand)
        if isinstance(node.op, ast.USub):
            try:
                return -operand  # type: ignore[operator]
            except Exception:
                return 0
        if isinstance(node.op, ast.UAdd):
            return operand
        raise DSLSyntaxError("Niedozwolony operator unarny")

    def visit_BinOp(self, node: ast.BinOp):
        if not isinstance(node.op, _ALLOWED_BINOPS):
            raise DSLSyntaxError("Niedozwolony operator arytmetyczny")
        a = self.visit(node.left)
        b = self.visit(node.right)
        try:
            if isinstance(node.op, ast.Add):
                return a + b
            if isinstance(node.op, ast.Sub):
                return a - b
            if isinstance(node.op, ast.Mult):
                return a * b
            if isinstance(node.op, ast.Div):
                return a / b
            if isinstance(node.op, ast.Mod):
                return a % b
        except Exception:
            return 0
        raise DSLSyntaxError("Niedozwolony operator arytmetyczny")

    # --- Zabroń pozostałych konstrukcji
    def generic_visit(self, node):
        raise DSLSyntaxError(f"Niedozwolona konstrukcja DSL: {node.__class__.__name__}")


# --- Publiczne API ----------------------------------------------------------

def make_context(event: Mapping[str, Any]) -> Dict[str, Any]:
    """
    Zbuduj kontekst dla wyrażeń DSL na bazie zdarzenia.
    Dostępne skróty: name, src, sev, ts, facts, event (całość).
    """
    ev = dict(event or {})
    facts = ev.get("facts") or {}
    return {
        "event": ev,
        "name": ev.get("name"),
        "src": ev.get("src"),
        "sev": ev.get("sev"),
        "ts": ev.get("ts"),
        "facts": facts,
    }


def eval_expr(expr: str, context: Mapping[str, Any]) -> Any:
    """
    Ewaluuj wyrażenie DSL w danym kontekście.
    Zwraca wartość Python (najczęściej bool).
    """
    if not isinstance(expr, str) or not expr.strip():
        raise DSLSyntaxError("Puste wyrażenie DSL")
    evaluator = _SafeEval(context)
    return evaluator.eval(expr)


def eval_where(event: Mapping[str, Any], expr: Optional[str]) -> bool:
    """
    Wygodny helper do `match.where` i `step.when`.
    Puste/NONE → traktuj jako True (brak warunku).
    """
    if not expr:
        return True
    ctx = make_context(event)
    try:
        val = eval_expr(expr, ctx)
        return bool(val)
    except DSLSyntaxError:
        # Bezpiecznie: jeśli warunek jest błędny — nie dopasowuj
        return False
