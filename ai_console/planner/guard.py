def validate_plan(plan) -> list[str]:
    # very light stub validator
    errs = []
    if not plan.steps:
        errs.append("empty plan")
    return errs
