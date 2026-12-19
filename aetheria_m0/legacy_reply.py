"""Pre-natural text routes. Import closed-set reviewers only on actual use."""


# Historical topic names survive in stored rows even after parser retirement.
PROGRESS_TOPIC = "interaction.progress"


def plan_review(text, archive):
    from .fact_review import plan_review as build
    return build(text, archive)


def disputed(text):
    from .wording_review import disputed as check
    return check(text)


def guidance(text, archive, review):
    from .progress_event import MOTIVE
    from .turn_sources import coordinates

    hints = review.guidance() if review else {}
    hints["coordinates"] = coordinates(text, archive)
    # A first wish is a prompt hint only, never a memory grant.
    if not archive.get("turns") and not archive.get("memory") and MOTIVE.fullmatch(text):
        hints["intentOnly"] = True
    return hints
