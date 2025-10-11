# -*- coding: utf-8 -*-
"""
LLM adapter — jednolite API dla modułów korzystających z modelu językowego.

Założenia:
- Ten plik definiuje interfejs oraz bezpieczne „no-op” fallbacki.
- Konkretna implementacja (np. Ollama) znajduje się w: ai_console/llm/local_ollama.py
- Jeśli implementacja nie jest dostępna albo LLM jest wyłączony w konfiguracji,
  używany jest NoLLMAdapter (z deterministycznymi odpowiedziami).

API wysokiego poziomu:
- chat(messages: list[Message], **opts) -> str
- plan(prompt: str, **opts) -> dict {"intent":..., "summary":..., "steps":[...]}
- explain(text: str, **opts) -> str

Użycie:
    from .llm.adapter import get_llm_adapter, Message
    llm = get_llm_adapter()
    out = llm.chat([Message(role="user", content="Hello!")])

Bezpieczeństwo i telemetria:
- Redakcja danych (utils.redaction) na wejściu/wyjściu.
- Proste metryki czasu i błędów (jeśli moduł telemetry.metrics jest dostępny).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional, Protocol

# --- Opcjonalne zależności wewnętrzne --------------------------------------

try:
    from ..config import load_config
except Exception:  # pragma: no cover
    def load_config() -> Dict[str, Any]:
        return {"llm": {"enabled": False}}

# redakcja
try:
    from ..utils.redaction import redact_obj, mask_line, clamp_text
except Exception:  # pragma: no cover
    def redact_obj(x):  # type: ignore
        return x
    def mask_line(x):  # type: ignore
        return x
    def clamp_text(x, *, kb: int):  # type: ignore
        return x

# metryki
try:
    from ..telemetry.metrics import metrics
    _LLM_LAT = metrics.histogram("aicons_llm_latency_ms", "Latencja wywołań LLM [ms]",
                                 buckets=[50, 100, 250, 500, 1000, 2000, 5000])
    _LLM_ERR = metrics.counter("aicons_llm_errors_total", "Błędy wywołań LLM")
except Exception:  # pragma: no cover
    class _Dummy:
        def observe(self, *a, **k): pass
        def inc(self, *a, **k): pass
    _LLM_LAT = _Dummy()
    _LLM_ERR = _Dummy()


# --- Typy pomocnicze --------------------------------------------------------

@dataclass
class Message:
    role: str  # "system" | "user" | "assistant" | "tool"
    content: str


# --- Interfejs adaptera -----------------------------------------------------

class LLMAdapter(Protocol):
    """Kontrakt implementowany przez konkretne adaptery (np. Ollama)."""

    def chat(self, messages: List[Message], **opts: Any) -> str:
        """Zwraca treść odpowiedzi modelu jako plain text."""
        ...

    def plan(self, prompt: str, **opts: Any) -> Dict[str, Any]:
        """
        Zamienia opis problemu na minimalny plan.
        Konwencja zwrotna:
            {
              "intent": "…",
              "summary": "…",
              "steps": [
                {"title": "...", "tool": "...", "args": {...}, "risk": "low|medium|high", "requires_root": bool}
              ]
            }
        """
        ...

    def explain(self, text: str, **opts: Any) -> str:
        """Wyjaśnienie/przepisanie treści dla użytkownika (bezpieczne)."""
        ...


# --- Fallback: brak LLM / wyłączony LLM ------------------------------------

class NoLLMAdapter:
    """Deterministyczny adapter bez połączenia z modelem — bezpieczny fallback."""

    def chat(self, messages: List[Message], **opts: Any) -> str:
        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        safe = clamp_text(mask_line(last_user), kb=8)
        return f"[LLM disabled] ECHO: {safe}"

    def plan(self, prompt: str, **opts: Any) -> Dict[str, Any]:
        safe = clamp_text(mask_line(prompt or ""), kb=8)
        # Minimalny, zgodny ze stubem plan — pozwala E2E przetestować planner
        return {
            "intent": "noop",
            "summary": f"[LLM disabled] Plan for: {safe}",
            "steps": [],
        }

    def explain(self, text: str, **opts: Any) -> str:
        safe = clamp_text(mask_line(text or ""), kb=16)
        return f"[LLM disabled] {safe}"


# --- Fabryka adapterów ------------------------------------------------------

def get_llm_adapter() -> LLMAdapter:
    """
    Zwraca właściwy adapter na podstawie konfiguracji.
    Jeśli LLM jest wyłączony albo brak implementacji — zwraca NoLLMAdapter.
    """
    cfg = load_config()
    llm_cfg = cfg.get("llm", {}) if isinstance(cfg, dict) else {}
    if not llm_cfg or not llm_cfg.get("enabled", True):
        return NoLLMAdapter()

    # Spróbuj wczytać adapter Ollama, jeśli dostępny
    try:
        from .local_ollama import OllamaAdapter  # import lokalny, by uniknąć zależności cyklicznych
        model = llm_cfg.get("model", "llama3:instruct")
        url = llm_cfg.get("url", "http://127.0.0.1:11434")
        timeout_s = int(llm_cfg.get("timeout_s", 30))
        return OllamaAdapter(model=model, url=url, timeout_s=timeout_s)
    except Exception:
        # brak/niepowodzenie — wróć do NoLLM
        return NoLLMAdapter()


# --- Wrappery z telemetrią (opcjonalnie używane przez konsumentów) ----------

def llm_chat(messages: List[Message], **opts: Any) -> str:
    """Wygodny wrapper: wybiera adapter i mierzy latencję."""
    start = time.monotonic()
    try:
        out = get_llm_adapter().chat(messages, **opts)
        return out
    except Exception:
        _LLM_ERR.inc()
        raise
    finally:
        dur_ms = int((time.monotonic() - start) * 1000)
        _LLM_LAT.observe(dur_ms)

def llm_plan(prompt: str, **opts: Any) -> Dict[str, Any]:
    start = time.monotonic()
    try:
        out = get_llm_adapter().plan(prompt, **opts)
        # redakcja wyjścia na wszelki wypadek
        return redact_obj(out)
    except Exception:
        _LLM_ERR.inc()
        raise
    finally:
        dur_ms = int((time.monotonic() - start) * 1000)
        _LLM_LAT.observe(dur_ms)

def llm_explain(text: str, **opts: Any) -> str:
    start = time.monotonic()
    try:
        out = get_llm_adapter().explain(text, **opts)
        return clamp_text(mask_line(out), kb=64)
    except Exception:
        _LLM_ERR.inc()
        raise
    finally:
        dur_ms = int((time.monotonic() - start) * 1000)
        _LLM_LAT.observe(dur_ms)


__all__ = [
    "Message",
    "LLMAdapter",
    "NoLLMAdapter",
    "get_llm_adapter",
    "llm_chat",
    "llm_plan",
    "llm_explain",
]
