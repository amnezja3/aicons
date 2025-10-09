# ai_console/planner/tools/registry.py
from importlib import import_module

_TOOLS = {
    "pkg.apt":    ("ai_console.planner.tools.pkg_apt",    "AptTool"),
    "svc.systemd":("ai_console.planner.tools.svc_systemd", "SystemdTool"),
    "fs.edit":    ("ai_console.planner.tools.fs_edit",     "FsEditTool"),
    "sh":         ("ai_console.planner.tools.sh",          "ShTool"),
}

def get(tool_name: str):
    mod_name, cls_name = _TOOLS[tool_name]
    return getattr(import_module(mod_name), cls_name)

def list_tools() -> list[str]:
    return list(_TOOLS.keys())
