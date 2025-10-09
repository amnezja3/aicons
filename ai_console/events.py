from dataclasses import dataclass, field
from typing import Dict, Any

@dataclass
class Event:
    ts: str
    name: str
    src: str
    sev: str = "info"
    facts: Dict[str, Any] = field(default_factory=dict)
    event_id: str = ""
