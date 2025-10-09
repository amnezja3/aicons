import subprocess, shlex
from .base import Tool

class ShTool(Tool):
    name = "sh"
    CAP = {"simulate": False, "rollback": False, "requires_tty": False}

    def execute(self, args):
        cmd = args["cmd"]
        argv = cmd if isinstance(cmd, list) else shlex.split(cmd)
        p = subprocess.run(argv, capture_output=True, text=True)
        return (p.stdout + p.stderr, p.returncode)
