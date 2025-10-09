import os, yaml
from .paths import etc_dir

DEFAULTS = {
  "features": {"llm": True, "expert_mode": True},
}

def load_config():
    cfg = DEFAULTS.copy()
    p = etc_dir() / "policies.yaml"
    if p.exists():
        try:
            with open(p, "r", encoding="utf-8") as f:
                cfg.update(yaml.safe_load(f) or {})
        except Exception:
            pass
    return cfg
