# -*- coding: utf-8 -*-
"""
planner.plan — struktury danych planu (MVP → v1.0-ready)

Definicje:
- Step: pojedynczy krok wykonania (narzędzie + argumenty + meta)
- Plan: zamiar (intent), podsumowanie (summary) i lista kroków

Dodatki:
- Walidacja pól i poziomu ryzyka
- Szacowanie łącznego ryzyka (estimated_risk_score)
- Serializacja do/ze słowników oraz JSON (to_dict / from_dict / to_json)
- Zwięzłe explain() dla TUI/logów

Uwaga:
- Pole `when` w Step jest opcjonalne: w gotowym Planie zwykle mamy już odfiltrowane
  kroki przez rules.engine, ale zostawiamy je dla ewentualnych późniejszych filtrów.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Mapping, Optional

_RISK_LEVELS = {"low": 1, "medium": 3, "high": 7}  # prosta skala do sumowania


@dataclass
class Step:
    title: str
    tool: str
    args: Dict[str, Any] = field(default_factory=dict)
    requires_root: bool = False
    can_simulate: bool = True
    risk: str = "low"
    when: Optional[str] = None  # opcjonalne, zostaje po etapie rules

    def validate(self) -> None:
        if not isinstance(self.title, str) or not self.title.strip():
            raise ValueError("Step.title musi być niepustym stringiem")
        if not isinstance(self.tool, str) or not self.tool.strip():
            raise ValueError("Step.tool musi być niepustym stringiem")
        if not isinstance(self.args, dict):
            raise ValueError("Step.args musi być dict")
        if self.risk not in _RISK_LEVELS:
            raise ValueError(f"Step.risk musi być w {_RISK_LEVELS.keys()}")

    def risk_score(self) -> int:
        """Liczbowy odpowiednik ryzyka kroku."""
        return _RISK_LEVELS.get(self.risk, 1)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        # nie zapisujemy when jeśli jest None (czyściej)
        if d.get("when") is None:
            d.pop("when", None)
        return d

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Step":
        s = cls(
            title=str(data.get("title", "")),
            tool=str(data.get("tool", "")),
            args=dict(data.get("args") or {}),
            requires_root=bool(data.get("requires_root", False)),
            can_simulate=bool(data.get("can_simulate", True)),
            risk=str(data.get("risk", "low")),
            when=data.get("when"),
        )
        s.validate()
        return s


@dataclass
class Plan:
    intent: str
    summary: str
    steps: List[Step] = field(default_factory=list)
    rule_id: Optional[str] = None  # opcjonalnie: z jakiej reguły pochodzi plan

    # --- Walidacja/metryki --------------------------------------------------

    def validate(self) -> None:
        if not isinstance(self.intent, str) or not self.intent.strip():
            raise ValueError("Plan.intent musi być niepustym stringiem")
        if not isinstance(self.summary, str) or not self.summary.strip():
            raise ValueError("Plan.summary musi być niepustym stringiem")
        if not isinstance(self.steps, list) or not all(isinstance(s, Step) for s in self.steps):
            raise ValueError("Plan.steps musi być listą Step")
        for s in self.steps:
            s.validate()

    def estimated_risk_score(self) -> int:
        """
        Prosty agregat ryzyka planu:
        - suma punktów ryzyka kroków + premia za wymaganie roota
        """
        score = 0
        for s in self.steps:
            score += s.risk_score()
            if s.requires_root:
                score += 1
        return score

    # --- Serializacja -------------------------------------------------------

    def to_dict(self) -> Dict[str, Any]:
        self.validate()
        return {
            "intent": self.intent,
            "summary": self.summary,
            "steps": [s.to_dict() for s in self.steps],
            **({"rule_id": self.rule_id} if self.rule_id else {}),
        }

    def to_json(self, *, indent: Optional[int] = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Plan":
        steps = [Step.from_dict(x) for x in (data.get("steps") or [])]
        p = cls(
            intent=str(data.get("intent", "auto")),
            summary=str(data.get("summary", "")),
            steps=steps,
            rule_id=str(data.get("rule_id")) if data.get("rule_id") else None,
        )
        p.validate()
        return p

    # --- UX -----------------------------------------------------------------

    def explain(self) -> str:
        """
        Zwięzłe objaśnienie planu do podglądu w TUI/logach.
        """
        lines = [f"Intent: {self.intent}", f"Summary: {self.summary}", "Steps:"]
        for i, s in enumerate(self.steps, 1):
            root = " (root)" if s.requires_root else ""
            lines.append(f"  {i}. {s.title}{root}  [tool={s.tool}, risk={s.risk}]")
        lines.append(f"Estimated risk score: {self.estimated_risk_score()}")
        if self.rule_id:
            lines.append(f"Rule: {self.rule_id}")
        return "\n".join(lines)
