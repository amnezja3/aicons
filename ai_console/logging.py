# -*- coding: utf-8 -*-
"""
Wspólny setup loggera dla aicons.
- Domyślnie loguje do STDOUT (INFO) oraz – jeśli możliwe – do /var/log/ai-console.log.
- Poziom można nadpisać przez ENV: AICONS_LOG_LEVEL={DEBUG|INFO|WARNING|ERROR}.
- Prosta redakcja wrażliwych danych (maskowanie) jeśli dostępny moduł utils.redaction.
"""
from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

# Spróbuj załadować opcjonalny filtr maskujący
_MASK_PATTERNS = None
try:
    from .utils.redaction import mask_line  # type: ignore
except Exception:  # pragma: no cover
    mask_line = None  # fallback: brak maskowania


class _MaskingFilter(logging.Filter):
    """Filtruje/anonimizuje wrażliwe dane w komunikatach logów, jeśli mask_line jest dostępne."""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: D401
        if mask_line and isinstance(record.msg, str):
            try:
                record.msg = mask_line(record.msg)
            except Exception:
                # nie psuj logowania, jeśli maskowanie zawiedzie
                pass
        return True


def _level_from_env() -> int:
    level = os.environ.get("AICONS_LOG_LEVEL", "INFO").upper()
    return {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "WARN": logging.WARNING,
        "ERROR": logging.ERROR,
        "CRITICAL": logging.CRITICAL,
    }.get(level, logging.INFO)


def _add_stdout_handler(logger: logging.Logger) -> None:
    if any(isinstance(h, logging.StreamHandler) for h in logger.handlers):
        return
    sh = logging.StreamHandler(sys.stdout)
    sh.setLevel(_level_from_env())
    sh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    sh.addFilter(_MaskingFilter())
    logger.addHandler(sh)


def _add_file_handler(logger: logging.Logger, path: Path) -> None:
    if any(isinstance(h, RotatingFileHandler) for h in logger.handlers):
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(path, maxBytes=2_000_000, backupCount=7, encoding="utf-8")
        fh.setLevel(_level_from_env())
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        fh.addFilter(_MaskingFilter())
        logger.addHandler(fh)
    except PermissionError:
        # Brak uprawnień do /var/log – kontynuujemy tylko ze stdout
        logger.debug("Brak uprawnień do zapisu logu plikowego; używam tylko STDOUT.")
    except Exception as e:  # pragma: no cover
        logger.debug(f"Nie udało się skonfigurować logu plikowego: {e!r}")


def setup(name: str = "aicons", *, to_file: bool = True, file_path: Optional[str] = None) -> logging.Logger:
    """
    Skonfiguruj i zwróć logger.
    - name: nazwa loggera (domyślnie 'aicons')
    - to_file: próbuj dodać handler plikowy (rotujący)
    - file_path: niestandardowa ścieżka logu; domyślnie /var/log/ai-console.log
    """
    logger = logging.getLogger(name)

    if not logger.handlers:
        logger.setLevel(_level_from_env())
        _add_stdout_handler(logger)

        if to_file:
            default_path = Path(file_path or "/var/log/ai-console.log")
            _add_file_handler(logger, default_path)

        logger.debug("Logger skonfigurowany.")

    return logger
