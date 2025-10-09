from .base import Tool

class SystemdTool(Tool):
    name = "svc.systemd"

    def execute(self, args):
        # placeholder: real impl would call systemctl
        return ("systemctl (stub) " + str(args), 0)
