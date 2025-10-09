from pathlib import Path
import yaml

def lint_rules(path: str) -> list[str]:
    p = Path(path)
    errs = []
    if not p.exists():
        errs.append(f"{path}: not found")
        return errs
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            errs.append("rules: expected list at top level")
    except Exception as e:
        errs.append(f"yaml error: {e}")
    return errs
