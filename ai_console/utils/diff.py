# -*- coding: utf-8 -*-
"""
utils.diff — pomocniki do generowania unified diffów.

Zastosowanie:
- Podgląd zmian przed zapisem pliku (Preview).
- Tworzenie diffa z treści istniejącego pliku vs. nowa zawartość.

API (skrót):
- unified_diff(a_text, b_text, fromfile="a", tofile="b", context=3) -> str
- file_unified_diff(path: Path, new_text: str, context=3) -> str
- has_changes(path: Path, new_text: str) -> bool
"""
from __future__ import annotations

import difflib
from pathlib import Path
from typing import Iterable, List


def _normalize_text(s: str) -> str:
    """
    Normalizuje treść do LF i zapewnia końcowy newline (POSIX).
    """
    if s is None:
        s = ""
    # CRLF/LF→LF
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    # zapewnij newline na końcu (diff jest czytelniejszy i stabilny)
    if not s.endswith("\n"):
        s += "\n"
    return s


def _to_lines_keepends(s: str) -> List[str]:
    return _normalize_text(s).splitlines(keepends=True)


def unified_diff(
    a_text: str,
    b_text: str,
    *,
    fromfile: str = "a",
    tofile: str = "b",
    context: int = 3,
) -> str:
    """
    Zwraca unified diff między dwiema TREŚCIAMI (string).
    """
    a_lines = _to_lines_keepends(a_text)
    b_lines = _to_lines_keepends(b_text)
    diff_iter: Iterable[str] = difflib.unified_diff(
        a_lines, b_lines, fromfile=fromfile, tofile=tofile, n=context
    )
    return "".join(diff_iter)


def file_unified_diff(
    path: Path,
    new_text: str,
    *,
    context: int = 3,
) -> str:
    """
    Unified diff dla ISTNIEJĄCEGO pliku vs. NOWA treść.
    Jeśli plik nie istnieje — diff prezentuje utworzenie pliku (porównanie z pustą treścią).
    """
    path = Path(path)
    if path.exists():
        try:
            old = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            # Jeśli nie-UTF8, czytaj binarnie i spróbuj latin-1 (stabilny mapping bajtów)
            old = path.read_bytes().decode("latin-1")
        fromfile = str(path)
    else:
        old = ""
        # Konwencja: pokazujemy "nowy plik"
        fromfile = "/dev/null"

    tofile = str(path)
    return unified_diff(old, new_text, fromfile=fromfile, tofile=tofile, context=context)


def has_changes(path: Path, new_text: str) -> bool:
    """
    Szybki test: czy zapis NEW_TEXT zmieniłby plik PATH?
    """
    path = Path(path)
    new_norm = _normalize_text(new_text)
    if not path.exists():
        return new_norm != _normalize_text("")
    try:
        cur = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        cur = path.read_bytes().decode("latin-1")
    return _normalize_text(cur) != new_norm
