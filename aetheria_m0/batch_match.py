"""Local-only nearest neighbours. A score cannot resolve an actor or invert a preference."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3

from . import plan_calendar, typed_memory
from .identity import Identity, Rejected
from .memory import Memory


def match_file(path, scope, permission, now, proposals, encoder, received):
    # Do not keep a read transaction open during inference. Core verifies
    # the ledger revision and candidate states again in the write transaction.
    with closing(sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        snapshot = ledger(Memory(db, Identity(db)), scope, permission, now)
    return compare(proposals, snapshot, encoder, received)


def ledger(memory, scope, permission, now):
    rows = memory.db.execute(
        """
        SELECT i.id,v.version,i.memory_type,v.content,NULLIF(m.stance,'unknown')
        FROM memory_items i JOIN memory_versions v ON v.memory_id=i.id
        LEFT JOIN memory_version_policy m USING(memory_id,version)
        WHERE (i.owner_id,i.character_id,i.subject_actor_id)=(?,?,?)
          AND (i.topic GLOB 'm2.event.*' OR i.topic GLOB 'm2.relation.*' OR i.memory_type='fact')
          AND v.status='active' AND v.permission_version=? AND v.sensitivity='ordinary'
          AND v.valid_from<=? AND (v.valid_until IS NULL OR v.valid_until>?)
          AND NOT EXISTS (SELECT 1 FROM memory_tombstones t WHERE t.memory_id=i.id)
          AND NOT EXISTS (SELECT 1 FROM memory_invalidations z WHERE z.memory_id=i.id AND z.version=v.version)
        ORDER BY i.id""",
        (*scope, memory.owner_actor(), permission, now, now),
    )
    entries = []
    for mid, version, kind, content, stance in rows:
        key = mid, version
        try:
            if kind == "fact":
                memory.usable_ids(scope, permission, memory=mid, version=version)
                data = dict(content=content, actor="owner")
            else:
                detail = typed_memory.closure(memory, scope, permission, *key, at=now)[key]
                data = dict(detail["payload"], _people=detail["people"])
            entries.append((key, None, data, stance))
        except Rejected:
            continue
    for cid, payload, stance in memory.db.execute(
        """
            SELECT c.id,d.payload,b.stance FROM memory_candidates c
            JOIN memory_candidate_details d ON d.candidate_id=c.id AND d.candidate_version=c.version
            JOIN memory_batch_items b ON b.candidate_id=c.id AND b.decision<>'duplicate'
            WHERE (c.owner_id,c.character_id,c.permission_version)=(?,?,?) AND c.status='pending'
              AND d.base_memory_id IS NULL ORDER BY c.id""",
        (*scope, permission),
    ):
        try:
            row = memory.candidate(scope, cid)
            typed_memory.detail(memory, scope, permission, row, candidate=True)
            entries.append((None, cid, json.loads(payload), stance))
        except Rejected:
            continue
    return entries


def same_activity(data, old, move, similarity):
    """A shared label or corroborated paraphrase, only for a dated move."""
    from .natural_recall import pairs

    previous, destination = (word for word, _ in move)
    before = old.get("object", "").removeprefix(previous).strip()
    after = data["object"].removeprefix(destination).strip()
    # A paraphrase can alter BOTH object labels. Ground their shared terms
    # in both summaries and both sources, excluding calendar evidence.
    terms = (pairs(before) & pairs(after)) - pairs(previous) - pairs(destination)
    evidence = (old.get("quote", ""), data["quote"], old["content"], data["content"])
    for text in evidence:
        terms &= pairs(text)
        if not terms:
            return False
    return (len(terms) >= 2 or any(all(label in text for text in evidence) for label in (before, after))
            or similarity(before, after) >= 0.80)


def relation_key(data):
    if data.get("kind") != "relation" or data.get("state") != "confirmed" or data.get("condition"):
        return None
    ends = [data["from"], data["to"]]
    if "owner" not in ends or not any(isinstance(r, dict) for r in ends):
        return None
    names = tuple(r["mention"] if isinstance(r, dict) else None for r in ends)
    if data["direction"] == "mutual" and names[0] is None:
        names = names[::-1]
    return names, data["relation"], data["direction"]


def duplicate_relation(data, rows):
    """Suppress an exact role restatement. Never mint or bind a person by name."""
    key = relation_key(data)
    if key is None:
        return None
    name = next(n for n in key[0] if n)
    identities, matches = set(), []
    for target, sibling, old, _ in rows:
        for ref in old.values():
            if isinstance(ref, dict) and ref.get("mention") == name:
                person = old.get("_people", {}).get(ref["external_id"])
                if person:
                    identities.add(person)
        if relation_key(old) == key:
            matches.append(("duplicate", target, sibling))
    if matches and len(identities) <= 1:
        return matches[0]
    return None


def compare(proposals, snapshot, encoder, received=None):
    cache = {}

    def similarity(a, b):
        if encoder is None:
            return float(a == b)
        for text in (a, b):
            if text not in cache:
                cache[text] = encoder.embed(text)
        return float(cache[a] @ cache[b])

    results, rows = [], list(snapshot)
    for pos, source, data, stance, replaces in proposals:
        if stance == "relation":
            duplicate = duplicate_relation(data, rows)
            results.append(duplicate or ("candidate", None, None))
            if not duplicate:
                rows.append((None, pos, data, stance))
            continue
        matches = []
        moving = plan_calendar.rescheduled(data) or (stance == "event" and bool(replaces))
        move = plan_calendar.move_days(data, received[source - 1]) if moving and received else None
        previous_day = int(move[0][1].timestamp() * 1000) if move else None
        updating = moving or data.get("phase") == "cancelled" or bool(replaces)
        if data.get("actor") == "owner":
            for target, sibling, old, prior in rows:
                if old.get("actor") != "owner":
                    continue
                score = similarity(data["content"], old["content"])
                obj = old.get("object")
                affinity = similarity(replaces or data["object"], obj) if obj else 0.0
                if moving and obj:
                    affinity = max(affinity, similarity(data["object"], obj))
                matches.append((max(score, affinity), score, affinity, target, sibling, old, prior))
        # A tie beyond the nearest eight must still prevent a one-click update.
        top = matches if updating else sorted(matches, key=lambda row: -row[0])[:8]
        decision = ("candidate", None, None)
        conflicts = []
        for best, score, affinity, target, sibling, old, prior in top:
            cancellation = data["phase"] == "cancelled" and old.get("phase") in ("planned", "changed")
            if (moving or data["phase"] == "cancelled") and old.get("phase") not in ("planned", "changed"):
                continue
            if (not cancellation and not moving and old.get("time_quote") != data.get("time_quote")) or any(
                old.get(k) != data.get(k)
                for k in ("condition", "recipient", "object_person", "quantity", "location")
            ):
                continue
            dated_move = previous_day is not None and old.get("precision") == "day"
            if dated_move and old.get("valid_at") != previous_day:
                continue
            # A ticket and the performance can have different object labels.
            # Require both semantic signals, a shared activity and the exact
            # previous day. Only propose a review for a unique live match.
            supported_move = (dated_move and min(score, affinity) >= 0.70
                              and same_activity(data, old, move, similarity))
            if best < 0.78 and not supported_move:
                continue
            if prior is None:
                if data["content"] == old["content"]:
                    decision = ("duplicate", target, None)
                    break
                if score >= 0.86:
                    decision = ("ambiguous", target, None)
                continue
            same_object = supported_move or affinity >= 0.94 or affinity >= 0.87 and score >= 0.78
            # A cancellation often names the whole itinerary instead of a
            # destination. Require both semantic signals and a unique live
            # plan. This can only propose a review, never apply the change.
            if (cancellation or moving) and score >= 0.80 and affinity >= 0.70:
                same_object = True
            if not same_object and not ((cancellation or replaces) and affinity >= 0.80):
                continue
            if (
                moving
                or replaces and prior in ("like", "habit", "dislike")
                or {prior, stance} in ({"like", "dislike"}, {"habit", "dislike"})
                or old["phase"] in ("planned", "changed")
                and data["phase"] == "cancelled"
            ):
                if target and old["phase"] not in ("cancelled", "completed"):
                    conflicts.append(target)
                else:
                    decision = ("ambiguous", None, None)
            elif (
                (prior == stance or {prior, stance} == {"habit", "like"})
                and old["phase"] == data["phase"]
                and score >= 0.78
                # Preference vs habitual choice often changes both the verb
                # and the label. Require support from both object and summary.
                and (stance != "event" or old["action"] == data["action"])
                and (stance != "event" or (data["content"] == old["content"] and not data.get("time_quote")))
            ):
                decision = ("duplicate", target, sibling)
                break
        if conflicts and decision[0] not in ("duplicate", "ambiguous"):
            decision = ("conflict", conflicts[0], None) if len(conflicts) == 1 else ("ambiguous", None, None)
        if decision[0] == "candidate" and updating:
            decision = ("ambiguous", None, None)
        results.append(decision)
        if decision[0] == "candidate":
            rows.append((None, pos, data, stance))
    return results


def merge_reschedules(messages, proposals, matches):
    """One review for a move and its same-day restatement, in either order."""
    groups = {}
    for index, ((pos, n, data, stance, _), (decision, target, _)) in enumerate(
        zip(proposals, matches, strict=True)
    ):
        if (decision != "conflict" or stance != "event" or data["phase"] != "planned"
                or data["actor"] != "owner" or "condition" in data):
            continue
        literal = data.get("time_quote")
        received = messages[n - 1]["received_at"]
        result = plan_calendar.resolve(literal, received) if literal else None
        # Never collapse distinct time slots or infer a date from a suffix.
        if not result or result[0] != literal or not plan_calendar.mentions_day(data["quote"], literal):
            continue
        key = n, target, data["object"], result[1]
        direct = plan_calendar.rescheduled(dict(data, quote=""))
        anchored = plan_calendar.event_day(data, received) == result
        groups.setdefault(key, []).append((direct and anchored, index, pos))
    merged = list(matches)
    for entries in groups.values():
        primary = [pos for direct, _, pos in entries if direct]
        if len(primary) == 1:
            for direct, index, _ in entries:
                if not direct:
                    merged[index] = ("duplicate", matches[index][1], primary[0])
    return merged
