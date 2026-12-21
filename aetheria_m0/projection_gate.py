"""Shared revocations in addition to each channel's own positive grant."""
from pathlib import Path

SQL = Path(__file__).with_suffix(".sql").read_text()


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
