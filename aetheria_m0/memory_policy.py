"""Category and stance belong to the immutable version, even after a correction."""

import json


def category(payload, stance):
    if payload["kind"] == "relation" or payload.get("actor") != "owner" or payload.keys() & {"object_person", "recipient"}:
        return "people"
    if stance in ("like", "dislike", "habit"):
        return "preference"
    return "plan" if payload.get("phase") in ("planned", "intended", "changed", "cancelled") else "other"


def published(memory, mid, version, candidate):
    db = memory.db
    previous = db.execute(
        "SELECT * FROM memory_version_policy WHERE memory_id=? AND version=?", (mid, version - 1)
    ).fetchone()
    batch = db.execute(
        """SELECT i.stance,g.binding FROM memory_batch_items i JOIN memory_batches b ON b.attempt_id=i.batch_id
           JOIN continuous_grants g ON g.id=b.grant_id WHERE i.candidate_id=? AND i.decision<>'duplicate'""",
        (candidate,),
    ).fetchone()
    stance = batch["stance"] if batch else previous["stance"] if previous else "unknown"
    kind = previous["category"] if previous else "other"
    event = db.execute("SELECT qualifiers FROM memory_events WHERE memory_id=? AND version=?", (mid, version)).fetchone()
    if event:
        kind = category(json.loads(event[0])["payload"], stance)
    elif db.execute("SELECT 1 FROM memory_relations WHERE memory_id=? AND version=?", (mid, version)).fetchone():
        kind = "people"
    db.execute(
        """INSERT INTO memory_version_policy(memory_id,version,category,stance,denied)
           VALUES (?,?,?,?,?)""",
        (mid, version, kind, stance, previous["denied"] if previous else 0),
    )
