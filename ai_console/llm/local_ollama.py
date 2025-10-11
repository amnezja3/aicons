# -*- coding: utf-8 -*-
"""
ai_console.llm.local_ollama — adapter HTTP dla Ollama `/api/chat`.

MVP:
    llm = OllamaAdapter(model="llama3:instruct", url="http://127.0.0.1:11434")
    llm.chat([Message(role="user", content="hej!")])

v1.0 (obsługiwane tutaj):
- Konfiguracja przez konstruktor oraz (opcjonalnie) config.llm.*
- Temperature, max_tokens (num_predict), system_prompt.
- Tolerancyjny parsing JSON planu (wycina fragment { ... } z odpowiedzi).
- Redakcja wejścia/wyjścia (maskowanie) na wszelki wypadek.

Uwaga:
- Brak strumieniowania (stream=False) — proste i przewidywalne.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Mapping, Optional, Sequence, Union

import requests

from .adapter import LLMAdapter, Message  # typy/protokół
from ..config import load_config
from ..utils.redaction import mask_line, clamp_text, redact_obj


def _coerce_messages(messages: Sequence[Union[Message, Mapping[str, Any]]]) -> List[Dict[str, str]]:
    """Akceptuj zarówno Message, jak i dicty w formacie {'role','content'}."""
    out: List[Dict[str, str]] = []
    for m in messages:
        if isinstance(m, Message):
            out.append({"role": m.role, "content": m.content})
        else:
            role = str(m.get("role", "user"))
            content = str(m.get("content", ""))
            out.append({"role": role, "content": content})
    return out


def _extract_json(obj_like_text: str) -> Dict[str, Any]:
    """
    Spróbuj sparsować JSON z odpowiedzi modelu.
    - Jeśli odpowiedź zaczyna się od '{' — parsuj bezpośrednio.
    - W przeciwnym razie — wytnij fragment od pierwszej '{' do ostatniej '}'.
    """
    s = obj_like_text.strip()
    try:
        if s.startswith("{"):
            return json.loads(s)
        start = s.find("{")
        end = s.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(s[start : end + 1])
    except Exception:
        pass
    return {}


class OllamaAdapter(LLMAdapter):
    """
    Minimalny adapter do endpointu Ollama `/api/chat`.

    Parametry:
    - model: nazwa modelu (np. "llama3:instruct")
    - url:   bazowy URL do /api/chat
    - timeout_s: limit czasu requestu
    - temperature, max_tokens: podstawowe opcje generacji
    - system_prompt: opcjonalna wiadomość 'system' wstawiana na początek
    """

    def __init__(
        self,
        *,
        model: Optional[str] = None,
        url: Optional[str] = None,
        timeout_s: int = 30,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,  # w Ollama = num_predict
        system_prompt: Optional[str] = None,
    ) -> None:
        cfg = load_config()
        llm_cfg = (cfg.get("llm") or {}) if isinstance(cfg, dict) else {}

        # kolejność priorytetów: argumenty konstruktora → ENV → config → domyślne
        self.url = (
            url
            or os.getenv("OLLAMA_URL")
            or llm_cfg.get("url")
            or "http://127.0.0.1:11434/api/chat"
        )
        self.model = (
            model
            or os.getenv("OLLAMA_MODEL")
            or llm_cfg.get("model")
            or "llama3:instruct"
        )
        self.timeout_s = int(os.getenv("OLLAMA_TIMEOUT_S", timeout_s))
        self.temperature = float(os.getenv("OLLAMA_TEMPERATURE", temperature if temperature is not None else llm_cfg.get("temperature", 0.2)))
        self.max_tokens = int(os.getenv("OLLAMA_MAX_TOKENS", max_tokens if max_tokens is not None else llm_cfg.get("max_tokens", 512)))
        self.system_prompt = (
            system_prompt
            or os.getenv("OLLAMA_SYSTEM_PROMPT")
            or llm_cfg.get("system_prompt")
            or None
        )

        # dopasuj flagi do opcji /api/chat
        self._base_options: Dict[str, Any] = {
            "temperature": self.temperature,
            "num_predict": self.max_tokens,  # Ollama uses num_predict
        }

    # --- Niskopoziomowe wywołanie ------------------------------------------

    def _post_chat(self, messages: List[Dict[str, str]], *, options: Optional[Dict[str, Any]] = None) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {**self._base_options, **(options or {})},
        }

        # Minimalna redakcja w logice klienta (opcjonalnie do logowania przez wyższe warstwy)
        _ = mask_line(str(payload))  # nic nie robimy z wynikiem, ale gdyby było logowanie — jest bezpieczniejsze

        r = requests.post(self.url, json=payload, timeout=self.timeout_s)
        r.raise_for_status()
        data = r.json()
        # Odpowiedź Ollama: {"message":{"role":"assistant","content":"..."}, ...}
        content = (data.get("message") or {}).get("content", "")
        if not isinstance(content, str):
            content = str(content)
        return content.strip()

    # --- Implementacja interfejsu -------------------------------------------

    def chat(self, messages: List[Message], **opts: Any) -> str:
        msgs = _coerce_messages(messages)
        if self.system_prompt:
            msgs = [{"role": "system", "content": self.system_prompt}] + msgs
        content = self._post_chat(msgs, options=opts.get("options"))
        # Ogranicz rozmiar i zredaguj
        return clamp_text(mask_line(content), kb=64)

    def plan(self, prompt: str, **opts: Any) -> Dict[str, Any]:
        system = (
            "Zwracaj WYŁĄCZNIE JSON planu akcji w formacie:\n"
            '{ "intent": "...", "summary": "...", "steps": [\n'
            '  {"title":"...", "tool":"...", "args":{}, "risk":"low|medium|high", "requires_root":false}\n'
            "]}"
        )

        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": str(prompt or "")},
        ]
        raw = self._post_chat(messages, options=opts.get("options"))
        obj = _extract_json(raw)

        # Fallback, jeśli model zwrócił coś nie-JSON
        if not obj:
            return {"intent": "qa", "summary": "Brak akcji – fallback", "steps": []}

        # Redakcja na wyjściu
        return redact_obj(obj)

    def explain(self, text: str, **opts: Any) -> str:
        system = "Przepisz zwięźle i po polsku; nie dodawaj żadnych poleceń, tylko wyjaśnij treść użytkownikowi."
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": str(text or "")},
        ]
        raw = self._post_chat(messages, options=opts.get("options"))
        return clamp_text(mask_line(raw), kb=64)


__all__ = ["OllamaAdapter"]
