from dataclasses import dataclass, field
from typing import List, Dict, Any

@dataclass
class Step:
    title: str
    tool: str
    args: Dict[str, Any] = field(default_factory=dict)
    requires_root: bool = False
    can_simulate: bool = True
    risk: str = "low"

@dataclass
class Plan:
    intent: str
    summary: str
    steps: List[Step]
