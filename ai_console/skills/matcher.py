# -*- coding: utf-8 -*-
"""
skills.matcher — dopasowywanie zapytań NL do „skills” (Tryb Eksperta)

Założenia:
- Skill to rekord (np. z YAML/SQLite) o polach:
    {
      "id": "open_port",
      "nl": "otwórz port 443",
      "template": "sudo ufw allow {port}/tcp",
      "params": {
        "port": {"type": "int", "min": 1, "max": 65535, "default": 443}
      },
      "tags": ["security","ufw"],
      "desc": "Otwiera port w UFW (TCP)."
    }
- Matcher nie zakłada konkretnego backendu — oczekuje iteratora rekordów (store.get_all()).

API:
- match_skills(query, store, top_k=5) -> List[MatchResult]
- best_match(query, store) -> Optional[MatchResult]
- fill_template(skill, args) -> str
- quick_test(query, skills_iterable) -> List[MatchResult]   (wygodny helper bez store)

Scoring:
- token_overlap (Jaccard) na (nl + tags + id)
- fuzzy (SequenceMatcher) na (query vs nl)
- tag_boost: dopasowane tagi
- startswith_boost: jeśli początek NL/verbum się zgadza
- final_score w [0..1.0] (przycięte)

Ekstrakcja parametrów:
- int/float: wykrywanie liczb; priorytet „nazwa parametru” +/-1 token
- enum/choices: dopasowanie do listy „choices”
- regex: jeśli param ma klucz „pattern”
- default: jeśli nie wykryto — użyj default (jeśli jest)
Zwraca args + „reasons” (lista stringów, dlaczego taki wynik).
"""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

# Typ luźny na skill
SkillLike = Mapping[str, Any]


# --- Normalizacja / tokenizacja --------------------------------------------

_WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9_]+")


def _normalize(text: str) -> str:
    if not text:
        return ""
    # NFKD → bez akcentów, lower, trywialne spacje
    t = unicodedata.normalize("NFKD", text)
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return t.lower().strip()


def _tokens(text: str) -> List[str]:
    t = _normalize(text)
    return _WORD_RE.findall(t)


def _ngrams(tokens: List[str], n: int = 2) -> List[str]:
    if n <= 1 or len(tokens) < n:
        return []
    return [" ".join(tokens[i : i + n]) for i in range(0, len(tokens) - n + 1)]


# --- Scoring ----------------------------------------------------------------

def _jaccard(a: List[str], b: List[str]) -> float:
    if not a or not b:
        return 0.0
    sa, sb = set(a), set(b)
    inter = len(sa & sb)
    union = len(sa | sb)
    return inter / union if union else 0.0


def _fuzzy(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, _normalize(a), _normalize(b)).ratio()


def _startswith_boost(q: str, nl: str) -> float:
    q_tok = _tokens(q)[:2]
    nl_tok = _tokens(nl)[:2]
    if not q_tok or not nl_tok:
        return 0.0
    return 0.07 if q_tok[0] == nl_tok[0] else 0.0


def _tag_boost(q_tokens: List[str], tags: Iterable[str]) -> float:
    if not tags:
        return 0.0
    tags_n = set(_normalize(t) for t in tags if t)
    inter = len(set(q_tokens) & tags_n)
    if inter == 0:
        return 0.0
    # 1 tag: +0.05, 2+: +0.08
    return 0.08 if inter >= 2 else 0.05


# --- Param extraction --------------------------------------------------------

_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_/])(-?\d+(?:\.\d+)?)(?![A-Za-z0-9_/])")


def _find_numbers(tokens: List[str]) -> List[str]:
    # wyłuskaj liczby zarówno tokenowo jak i z regexp z całego tekstu
    nums = [t for t in tokens if t.isdigit()]
    return nums


def _nearby_index(tokens: List[str], key: str) -> Optional[int]:
    key = _normalize(key)
    for i, t in enumerate(tokens):
        if t == key:
            return i
    return None


def _extract_param_from_text(param_name: str, pdef: Mapping[str, Any], q: str, q_tokens: List[str]) -> Tuple[Any, Optional[str]]:
    """Zwraca (value, reason) — jeśli brak dopasowania zwraca (None, None)."""
    ptype = str(pdef.get("type", "str"))
    reason: Optional[str] = None

    # 1) regex pattern
    pattern = pdef.get("pattern")
    if pattern:
        try:
            m = re.search(pattern, q, flags=re.I)
            if m:
                val = m.group(1) if m.groups() else m.group(0)
                return val, f"{param_name}=regex"
        except re.error:
            pass

    # 2) enum / choices
    choices = pdef.get("choices")
    if isinstance(choices, (list, tuple)) and choices:
        choices_n = [ _normalize(str(c)) for c in choices ]
        for tok in q_tokens:
            if _normalize(tok) in choices_n:
                # zwróć oryginalny wariant z listy (zachowaj wielkość liter)
                idx = choices_n.index(_normalize(tok))
                return choices[idx], f"{param_name}=choice({choices[idx]})"

    # 3) liczby blisko nazwy parametru
    if ptype in ("int", "float"):
        idx = _nearby_index(q_tokens, param_name)
        candidates: List[str] = []
        if idx is not None:
            window = q_tokens[max(0, idx - 2) : idx + 3]
            candidates += [t for t in window if re.fullmatch(r"-?\d+(?:\.\d+)?", t or "")]

        # fallback: pierwsza liczba w całym tekście
        if not candidates:
            candidates = [t for t in q_tokens if re.fullmatch(r"-?\d+(?:\.\d+)?", t or "")]

        for raw in candidates:
            try:
                if ptype == "int":
                    v = int(float(raw))
                    if "min" in pdef and v < int(pdef["min"]):
                        continue
                    if "max" in pdef and v > int(pdef["max"]):
                        continue
                    return v, f"{param_name}=int({v})"
                else:
                    v = float(raw)
                    if "min" in pdef and v < float(pdef["min"]):
                        continue
                    if "max" in pdef and v > float(pdef["max"]):
                        continue
                    return v, f"{param_name}=float({v})"
            except ValueError:
                continue

    # 4) string — jeśli po nazwie parametru coś stoi (np. 'użytkownik jan')
    if ptype == "str":
        idx = _nearby_index(q_tokens, param_name)
        if idx is not None and idx + 1 < len(q_tokens):
            val = q_tokens[idx + 1]
            if val:
                return val, f"{param_name}=word({val})"

    # 5) brak dopasowania
    return None, None


def extract_params(query: str, skill: SkillLike) -> Tuple[Dict[str, Any], List[str]]:
    """Spróbuj wyciągnąć wartości parametrów na podstawie zapytania NL i definicji skill."""
    q_tokens = _tokens(query)
    params: Dict[str, Any] = {}
    reasons: List[str] = []
    for pname, pdef in (skill.get("params") or {}).items():
        val, why = _extract_param_from_text(pname, pdef or {}, query, q_tokens)
        if val is not None:
            params[pname] = val
            if why:
                reasons.append(why)
        elif "default" in (pdef or {}):
            params[pname] = pdef["default"]
            reasons.append(f"{pname}=default({pdef['default']})")
    return params, reasons


# --- Wynik dopasowania ------------------------------------------------------

@dataclass(order=True)
class MatchResult:
    score: float
    skill_id: str = field(compare=False)
    skill: SkillLike = field(compare=False)
    args: Dict[str, Any] = field(default_factory=dict, compare=False)
    reasons: List[str] = field(default_factory=list, compare=False)

    def display(self) -> str:
        args_txt = ", ".join(f"{k}={v!r}" for k, v in self.args.items())
        why = "; ".join(self.reasons)
        return f"{self.skill_id} score={self.score:.3f} args=({args_txt}) [{why}]"


# --- Dopasowanie główne -----------------------------------------------------

def _score_query_to_skill(query: str, skill: SkillLike) -> Tuple[float, List[str]]:
    q_toks = _tokens(query)
    corpus = " ".join([skill.get("nl", ""), " ".join(skill.get("tags") or []), skill.get("id", "")])
    s_toks = _tokens(corpus)

    # komponenty
    j = _jaccard(q_toks + _ngrams(q_toks, 2), s_toks + _ngrams(s_toks, 2))
    f = _fuzzy(query, skill.get("nl", "") or skill.get("template", ""))
    tb = _tag_boost(q_toks, skill.get("tags") or [])
    sb = _startswith_boost(query, skill.get("nl", ""))

    # wagi (sumarycznie dążą do 1.0)
    score = (
        0.45 * j +
        0.40 * f +
        tb +
        sb
    )
    score = max(0.0, min(1.0, score))

    reasons = []
    if j > 0:
        reasons.append(f"jaccard={j:.2f}")
    if f > 0:
        reasons.append(f"fuzzy={f:.2f}")
    if tb > 0:
        reasons.append(f"tag_boost={tb:.2f}")
    if sb > 0:
        reasons.append(f"start_boost={sb:.2f}")

    return score, reasons


def match_skills(query: str, store, top_k: int = 5, score_threshold: float = 0.25) -> List[MatchResult]:
    """
    Dopasuj query do skills ze store.
    Store musi udostępniać metodę: store.get_all() -> Iterable[SkillLike]
    """
    results: List[MatchResult] = []
    for skill in store.get_all():  # type: ignore[attr-defined]
        sid = skill.get("id") or skill.get("nl") or skill.get("template") or "<unknown>"
        score, why = _score_query_to_skill(query, skill)
        if score < score_threshold:
            continue
        args, reasons = extract_params(query, skill)
        results.append(MatchResult(score=score, skill_id=str(sid), skill=skill, args=args, reasons=why + reasons))

    results.sort(reverse=True)  # dataclass(order=True) sortuje po score desc
    return results[:top_k]


def best_match(query: str, store, score_threshold: float = 0.35) -> Optional[MatchResult]:
    matches = match_skills(query, store, top_k=1, score_threshold=score_threshold)
    return matches[0] if matches else None


# --- Render/Template --------------------------------------------------------

def fill_template(skill: SkillLike, args: Mapping[str, Any]) -> str:
    """
    Wypełnij template (np. 'sudo ufw allow {port}/tcp') argumentami.
    Brakujące parametry zostaną podstawione wartościami domyślnymi, jeśli istnieją.
    """
    template = skill.get("template") or ""
    params_def = skill.get("params") or {}
    full_args = dict((k, v.get("default")) for k, v in params_def.items())
    full_args.update({k: v for k, v in args.items() if v is not None})
    try:
        return template.format(**full_args)
    except KeyError:
        # jeżeli brakuje kluczy — wstaw surowe „{name}” (bez wyjątku)
        def _safe_format(m):
            key = m.group(1)
            return str(full_args.get(key, "{" + key + "}"))
        return re.sub(r"\{(\w+)\}", _safe_format, template)


# --- Helper do szybkich testów bez store -----------------------------------

class _ListStore:
    def __init__(self, skills: Iterable[SkillLike]):
        self._skills = list(skills)

    def get_all(self) -> Iterable[SkillLike]:
        return list(self._skills)


def quick_test(query: str, skills: Iterable[SkillLike], top_k: int = 5) -> List[MatchResult]:
    """
    Umożliwia testowanie matcher’a bez implementacji store:
        quick_test("otwórz port 8080", [ {...skill...}, ... ])
    """
    return match_skills(query, _ListStore(skills), top_k=top_k)


__all__ = [
    "MatchResult",
    "match_skills",
    "best_match",
    "fill_template",
    "extract_params",
    "quick_test",
]
