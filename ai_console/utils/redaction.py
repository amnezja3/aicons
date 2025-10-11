# -*- coding: utf-8 -*-
"""
utils.redaction — maskowanie danych wrażliwych i ograniczanie rozmiarów logów.

Zakres:
- Maskowanie tokenów/sekretów/JWT/e-maili/IP/ścieżek domowych.
- Proste ograniczanie rozmiaru (KB) stdout/stderr w logach.
- Rekurencyjna redakcja obiektów JSON-opodobnych (dict/list/str).

Szybki start:
    from .utils.redaction import mask_line, redact_obj, clamp_text

    safe_msg = mask_line(log_msg)
    safe_payload = redact_obj(payload_dict)
    short_tail = clamp_text(long_stdout, kb=32)

Uwaga:
- Wzorce pochodzą z polityk w dokumentacji projektu (sekcja „Redakcja danych i maskowanie”).
- Staramy się nie psuć oryginalnych treści: gdy regex zawiedzie, zwracamy oryginał.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, MutableMapping, Sequence, Tuple, Union

# --- Wzorce maskowania ---

_PATTERNS: List[Tuple[str, re.Pattern[str], str]] = [
    # token=xxxx, apikey: xxxx, secret=xxxx, passwd: xxxx → token=****xxxx
    (
        "token_generic",
        re.compile(r"(?i)(token|apikey|api_key|secret|passwd|password)\s*[:=]\s*([A-Za-z0-9_\-\.]{16,})"),
        r"\1=****\2",
    ),
    # JWT (trzy kropki Base64Url) → ****.****.****
    (
        "jwt",
        re.compile(r"eyJ[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}"),
        "****.****.****",
    ),
    # E-mail → ***@***
    ("email", re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[A-Za-z]{2,}"), "***@***"),
    # IPv4 → x.x.x.last
    (
        "ipv4",
        re.compile(r"\b((25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(25[0-5]|2[0-4]\d|[01]?\d\d?)\b"),
        r"x.x.x.\4",
    ),
    # Ścieżka domowa → /home/***
    ("home_path", re.compile(r"(/home/[^/\s]+)"), r"/home/***"),
]


def mask_line(s: str) -> str:
    """Zamaskuj wrażliwe dane w pojedynczym stringu."""
    if not s:
        return s
    out = s
    try:
        for _, pat, repl in _PATTERNS:
            out = pat.sub(repl, out)
    except Exception:
        return s
    return out


def clamp_text(s: str, *, kb: int) -> str:
    """
    Zwróć tekst ograniczony do `kb` kilobajtów (UTF-8), dodając sufiks '…(truncated)' gdy przycięto.
    """
    if s is None:
        return s
    b = s.encode("utf-8", errors="replace")
    limit = max(kb, 0) * 1024
    if len(b) <= limit or limit == 0:
        return s
    # Przytnij na granicy bajtów, potem bezpiecznie zdekoduj
    trimmed = b[:limit]
    txt = trimmed.decode("utf-8", errors="ignore")
    return txt + " …(truncated)"


def redact_obj(obj: Any) -> Any:
    """
    Rekurencyjnie zredaguj obiekt JSON-opodobny (dict/list/str).
    - Dla kluczy sugerujących sekret (token/secret/password) — maskuj wartości.
    - Dla stringów — maskuj wzorcami.
    Zwraca NOWY obiekt (bez modyfikacji wejścia).
    """
    if obj is None:
        return None

    if isinstance(obj, str):
        return mask_line(obj)

    if isinstance(obj, Mapping):
        redacted: Dict[str, Any] = {}
        for k, v in obj.items():
            if _looks_secret_key(str(k)):
                redacted[k] = _mask_value(v)
            else:
                redacted[k] = redact_obj(v)
        return redacted

    if isinstance(obj, (list, tuple)):
        return type(obj)(redact_obj(v) for v in obj)

    # inne typy (int/float/bool) — bez zmian
    return obj


def _looks_secret_key(key: str) -> bool:
    key_l = key.lower()
    return any(tag in key_l for tag in ("secret", "token", "passwd", "password", "apikey", "api_key"))


def _mask_value(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, str):
        if len(v) <= 8:
            return "****"
        return "****" + v[-4:]
    # dla nie-stringów zamień na placeholder
    return "***"


# Wygodne aliasy zgodne z komentarzami w innych modułach
mask_text = mask_line  # alias kompatybilności
