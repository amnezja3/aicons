from .tools.registry import get
from ..logging import setup
log = setup()

def preview(plan):
    log.info("Preview (stub): listing steps...")
    for s in plan.steps:
        log.info(f"- {s.title} [{s.tool}] {s.args}")

def run(plan):
    log.info("Run (stub): executing steps sequentially...")
    for s in plan.steps:
        tool = get(s.tool)()
        out, rc = tool.execute(s.args)
        log.info(f"{s.tool} rc={rc}\n{out[:500]}")
        if rc != 0:
            log.error("Aborting on first error.")
            break
