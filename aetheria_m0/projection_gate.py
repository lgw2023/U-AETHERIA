"""Shared revocations in addition to each channel's own positive grant."""
from . import recall_timing
from pathlib import Path

SQL = Path(__file__).with_suffix(".sql").read_text()


@recall_timing.measured("invalidation")
def denied(db, scope):
    return frozenset(row[0] for row in db.execute(SQL, scope[:2]))


def permits(blocked, refs):
    return all(ref["source"] not in blocked for ref in refs)


def memory(blocked, ref):
    return all(e["source_event_id"] not in blocked
               for linked in (ref, *ref.get("progress_sources", ()))
               for e in linked.get("evidence", ()))


def live(blocked, manifest):
    included = manifest.get("included_refs", {})
    return (all(blocked.isdisjoint(r.get("experience_refs", ())) for r in included.get("conversation", ()))
            and all(memory(blocked, r) for r in included.get("memory", ()))
            and permits(blocked, manifest.get("episode_sources", ()))
            and permits(blocked, manifest.get("care_sources", ()))
            and all(permits(blocked, r["sources"]) for r in manifest.get("growth_sources", ())))


def withdraw(db, scope, correction, witnesses):
    """Only opaque source ids. A veto must outlive erasure of candidate metadata."""
    from . import care
    from .memory import digest
    sources = sorted({correction.source, *witnesses})
    care.write(db, (*scope[:2], correction.conversation), "withdraw/" + digest(sources),
               blocked_sources=sources)


def repeated(text, correction, lines):
    """Find verbatim snippets in two distinct, earlier sessions. These are
    provisional review targets only. No local match can authorize a veto.
    """
    prior = [r for r in lines if r.seq < correction.seq]
    if not text or text not in correction.text or len({r.conversation for r in prior}) < 2:
        return
    groups = {}
    for i in range(len(text)-3):
        token = text[i:i+4]
        if not token.isalnum():
            continue
        hits = [r for r in prior if token in r.text]
        if len({r.conversation for r in hits}) < 2:
            continue
        while i + len(token) < len(text) and len(token) < 32:
            extended = text[i:i+len(token)+1]
            if not extended.isalnum() or not all(extended in r.text for r in hits):
                break
            token = extended
        key = frozenset(r.source for r in hits)
        if len(token) > len(groups.get(key, "")):
            groups[key] = token
    for sources, token in groups.items():
        yield token, sources


def prior_witnesses(boundary, correction, lines):
    return {source for _, refs in repeated(boundary, correction, lines) for source in refs}
