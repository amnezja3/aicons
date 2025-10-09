from pathlib import Path
import os, platform

def etc_dir() -> Path:
    return Path("/etc/aicons") if platform.system() != "Windows" else Path.home() / ".aicons" / "etc"

def state_dir() -> Path:
    base = Path(os.getenv("LOCALAPPDATA", Path.home() / ".local")) if platform.system() == "Windows" else Path.home() / ".local"
    return base / "state" / "aicons"

def log_file() -> Path:
    return Path("C:/aicons/ai-console.log") if platform.system() == "Windows" else Path("/var/log/ai-console.log")
