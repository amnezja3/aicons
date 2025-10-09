from .base import Tool

class AptTool(Tool):
    name = "pkg.apt"

    def execute(self, args):
        # placeholder: real impl would call apt-get
        return ("apt-get (stub) " + str(args), 0)
