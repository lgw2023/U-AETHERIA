"""Versioned owner schedules. The source clock orders decisions, never the queue."""
from datetime import date
import json

from . import plan_calendar, growth_metrics


def current_day(day, now):
    return day >= date.fromtimestamp(now / 1000)


def watermark(db, mid):
    # A receipt correction restates old evidence at a new decision time.
    return db.execute("""SELECT max(CASE WHEN change_reason='user_correction' THEN created_at
        ELSE occurred_at END) FROM memory_versions WHERE memory_id=?""", (mid,)).fetchone()[0]


def newer(db, mid, spoken):
    return spoken > watermark(db, mid)


def timeline(db, mid, version, spoken, data, day):
    """Effective interval is [v.valid_from,v.valid_until), maintained by supersede.
    A cancellation has an affected day but never gets a schedulable plan_day.
    """
    op = "create" if version == 1 else "move"
    if data["phase"] == "cancelled":
        op = "cancel"
        affected = plan_calendar.cancellation_day(data, spoken)
        day = affected[1].date().isoformat() if affected else None
    elif data.get("transition") == "restore":
        op = "restore"
    if version > 1:
        previous = db.execute("""SELECT qualifiers FROM memory_events
            WHERE memory_id=? AND version=?""", (mid, version-1)).fetchone()
        if previous and not day:
            day = json.loads(previous[0]).get("plan_day")
    return dict(occurred_at=spoken, event_day=day, slot=data.get("slot"),
                operation=op, previous=version-1 or None)


def admissible(db, scope, cid, data, now):
    """An unresolved move must not reappear on a fresh topic."""
    spoken = db.execute("SELECT occurred_at FROM memory_candidates WHERE id=?", (cid,)).fetchone()[0]
    when = plan_calendar.event_day(data, spoken)
    if (data.get("transition") or plan_calendar.rescheduled(data)
            or when and not current_day(when[1].date(), now)
            or not when and plan_calendar.has_calendar_hint(data.get("time_quote", ""))):
        growth_metrics.event("plan_abstain")
        return False
    rows = db.execute("""SELECT e.memory_id,e.phase,e.valid_at FROM memory_events e
        JOIN memory_versions v USING(owner_id,character_id,memory_id,version)
        WHERE (e.owner_id,e.character_id)=(?,?) AND e.phase IN ('planned','changed','cancelled')
        AND e.actor_id=e.source_speaker_id AND v.status='active'
        AND json_extract(e.qualifiers,'$.payload.object')=?
        AND NOT EXISTS (SELECT 1 FROM memory_tombstones WHERE memory_id=e.memory_id)""",
        (*scope, data["object"]))
    for mid, phase, day in rows:
        if not newer(db, mid, spoken):
            growth_metrics.event("older_plan")
            return False
        if phase == "cancelled" or when and day == int(when[1].timestamp()*1000):
            growth_metrics.event("plan_abstain")
            return False
    return True


def corresponds(old, new, choices):
    """Independent local corroboration after a unique semantic review.
    A changed noun still needs shared non-calendar material on both sides.
    """
    from .natural_recall import pairs
    anchor = old.get("object")
    if not anchor:
        return False
    if (sum(anchor in summary for _, _, summary in choices) == 1
            and (anchor in new["quote"] or new["object"] in old["content"])):
        return True
    common = pairs(old["content"]) & pairs(new["content"]) & pairs(old["quote"]) & pairs(new["quote"])
    for item in (old, new):
        for key in ("time_quote", "slot"):
            common -= pairs(item.get(key, ""))
    shared = common & (pairs(anchor) | pairs(new["object"]))
    return bool(shared and sum(bool(shared & pairs(text)) for _, _, text in choices) == 1)


def approved(driver, scope, mid, permission, policy, blocked, before):
    """Reauthorize every historical candidate before reading the claim.
    Supersession retires projection, not source authority. Never cross an
    intervening denial or relax a terminal cancellation on missing data.
    """
    from . import typed_memory
    from .identity import Rejected
    from .memory_policy import clean
    rows = driver.db.execute("""SELECT v.*,e.qualifiers,e.source_evidence_id,x.source_event_id,
          (v.permission_version=? AND v.sensitivity='ordinary'
          AND p.policy_id=? AND p.category='plan' AND NOT p.denied AND p.chat_receipt IS NOT NULL
          AND e.actor_id=? AND e.phase IN ('planned','changed','cancelled')
          AND NOT EXISTS (SELECT 1 FROM memory_dependencies b WHERE b.memory_id=v.memory_id AND b.version=v.version)
          AND NOT EXISTS (SELECT 1 FROM memory_invalidations i WHERE i.memory_id=v.memory_id
                          AND i.version=v.version AND i.reason<>'superseded')) AS authorized
        FROM memory_versions v JOIN memory_events e USING(owner_id,character_id,memory_id,version)
        LEFT JOIN memory_version_policy p USING(memory_id,version)
        JOIN memory_evidence x ON x.id=e.source_evidence_id
        WHERE (v.owner_id,v.character_id,v.memory_id)=(?,?,?) AND v.version<=?
        ORDER BY v.version DESC""", (permission, policy, driver.memory.owner_actor(), *scope, mid, before))
    for row in rows:
        if row["source_event_id"] in blocked:
            continue
        if not row["authorized"]:
            return
        try:
            raw, _ = typed_memory.source(driver.memory, scope, permission, row["source_evidence_id"])
        except Rejected:
            return
        stored = json.loads(row["qualifiers"])
        data = stored["payload"]
        if (stored["people"] or data["actor"] != "owner" or data["quote"] != raw["content"]
                or data["content"] != row["content"] or not clean(data["content"]) or not clean(data["quote"])):
            return
        if data["phase"] != "cancelled":
            day = stored.get("plan_day")
            # A restoration must stand on its own after an intermediate
            # withdrawal. Neither a timeline label nor a cancelled date grants it.
            slot = data.get("slot")
            if data.get("transition") == "restore" and slot and (
                    slot not in raw["content"] or slot not in data["content"]):
                return
            if (not day or plan_calendar.schedule(data, raw["occurred_at"]) != day
                    or not current_day(date.fromisoformat(day), driver.clock())):
                return  # Expiry is terminal. Never fall through to an even older itinerary.
        return row


def withdraw(driver, scope, op, cid, token):
    """A previously issued receipt identifies exactly one immutable source,
    even after a later version or a window switch. Never mutate historical rows.
    """
    from . import batch_moves, care, projection_gate, typed_memory
    from .memory import digest
    from .typed_memory import check
    db = driver.db
    row = db.execute("""SELECT v.memory_id,v.version,d.payload,x.source_event_id,e.source_evidence_id
        FROM memory_reviews r JOIN memory_versions v ON v.review_id=r.id
        JOIN memory_version_policy p ON (p.memory_id,p.version)=(v.memory_id,v.version)
        JOIN memory_candidate_details d ON d.candidate_id=r.candidate_id AND d.candidate_version=1
        JOIN memory_events e ON (e.memory_id,e.version)=(v.memory_id,v.version)
        JOIN memory_evidence l ON l.id=e.source_evidence_id JOIN experience_sources x USING(source_event_id)
        WHERE (v.owner_id,v.character_id,r.candidate_id,x.operation)=(?,?,?,?)
          AND p.category='plan' AND p.automatic AND NOT p.denied AND r.action IN ('accept','update')""",
        (*scope[:2], cid, op)).fetchone()
    check(row and token == digest([op, cid, *row[:3]]), "version_conflict")
    mid, _, _, source, evidence = row
    current = driver.memory.current_item(scope[:2], mid)
    permission = current["permission_version"]
    typed_memory.source(driver.memory, scope[:2], permission, evidence)
    blocked = projection_gate.denied(db, scope)
    check(source not in blocked and not current["forgotten"], "version_conflict")
    removed = sorted(projection_gate.lineage(db, scope, [source]))
    # The caller owns one BEGIN IMMEDIATE transaction including the new
    # receipt, version, invalidations and care retirement.
    result = batch_moves.restore(driver, scope, dict(memory_id=mid, memory_version=current["version"],
        candidate_id=cid), remove=removed)
    care.write(db, scope, "withdraw/"+digest(removed), blocked_sources=removed)
    growth_metrics.event("plan_withdraw")
    return result
