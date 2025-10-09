from typing import Tuple, Dict, Any

class Tool:
    name = "base"
    CAP = {"simulate": True, "rollback": False, "requires_tty": False}

    def simulate(self, args: Dict[str, Any]) -> Tuple[str, int]:
        return ("", 0)

    def execute(self, args: Dict[str, Any]) -> Tuple[str, int]:
        return ("", 0)

    def snapshot(self, args: Dict[str, Any]) -> Dict[str, Any]:
        return {}

    def rollback(self, snap: Dict[str, Any], args: Dict[str, Any]) -> Tuple[str, int]:
        return ("", 0)
