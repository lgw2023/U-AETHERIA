"""Category and stance belong to the immutable version, even after a correction."""

import json
import re
from . import full_message_claim
from .identity import Rejected, new_id
from .memory import digest
from .memory_review_authority import review_payload
from .turn_privacy import compact, sensitive_turn

CATEGORIES = {"preference", "plan", "people"}


def validate(policy, limit):
    if type(limit) is not int or not 1 <= limit <= 600 or type(policy) is not dict or policy.keys() != CATEGORIES:
        raise Rejected("invalid_request")
    for name, row in policy.items():
        if (type(row) is not dict or row.keys() != {"auto", "chat"}
                or any(type(flag) is not bool for flag in row.values())):
            raise Rejected("invalid_request")


def narrow(db, scope, policy):
    """Retire only derived receipts. A wider policy never replays old decisions."""
    db.execute("""
        UPDATE assisted_recall SET enabled=0 WHERE enabled=1 AND receipt IN (
          SELECT p.chat_receipt FROM memory_version_policy p JOIN memory_versions v USING(memory_id,version)
          WHERE (v.owner_id,v.character_id)=(?,?) AND p.chat_receipt IS NOT NULL
            AND coalesce(json_extract(?, '$.' || p.category || '.chat'),0)=0)
    """, (*scope, json.dumps(policy)))


# Project decisions into the existing indexed receipt ledger in the same write.
# Foreground recall keeps using the batched gates (including source, dependency,
# time, recipient, grant and epoch checks), with no per-entry policy callbacks.
def decisions(db, batch):
    return {r["candidate_id"]: r for r in db.execute("""
        WITH proposed AS (
          SELECT i.*,json_extract(g.binding,'$.policy_id') AS policy_id,
            CASE WHEN i.stance='relation' OR json_extract(d.payload,'$.actor')<>'owner' THEN 'people'
                 WHEN i.stance IN ('like','dislike','habit') THEN 'preference'
                 WHEN json_extract(d.payload,'$.phase') IN ('planned','cancelled','changed') THEN 'plan'
                 ELSE 'other' END AS category,
            live.binding AS policy, c.sensitivity,
            EXISTS(SELECT 1 FROM memory_tombstones t WHERE t.memory_id=i.memory_id) AS gone,
            coalesce(p.denied,0) AS denied
          FROM memory_batch_items i JOIN memory_batches b ON b.attempt_id=i.batch_id
          JOIN continuous_grants g ON g.id=b.grant_id
          JOIN memory_candidates c ON c.id=i.candidate_id
          JOIN memory_candidate_details d ON d.candidate_id=c.id AND d.candidate_version=1
          JOIN cognition_scopes s ON (s.owner_id,s.character_id,s.permission_version)=
            (c.owner_id,c.character_id,c.permission_version) AND s.mode='local'
          JOIN continuous_grants live ON live.scope_id=s.id AND live.enabled=1 AND live.binding_hash=b.binding_hash
          JOIN memory_inbox n USING(batch_id,source_no)
          JOIN experience_sources x ON x.source_event_id=n.source_event_id
          JOIN conversations cv ON cv.id=x.conversation_id JOIN conversation_turns q ON q.operation=x.operation
          LEFT JOIN memory_version_policy p ON (p.memory_id,p.version)=(i.memory_id,i.version)
          WHERE i.batch_id=? AND i.decision<>'duplicate' AND b.state='done' AND n.state='done'
            AND cv.state='active' AND q.context_generation=cv.context_generation AND q.withdrawn_at IS NULL
            AND NOT EXISTS(SELECT 1 FROM memory_suppressed_turns WHERE operation=x.operation)
        )
        SELECT *, CASE WHEN gone OR denied OR sensitivity<>'ordinary' THEN 0
                  WHEN decision='candidate' THEN json_extract(policy,'$.policy.'||category||'.auto') ELSE 0 END AS auto,
                  CASE WHEN gone OR denied OR sensitivity<>'ordinary' THEN 0
                  ELSE json_extract(policy,'$.policy.'||category||'.chat') END AS chat
        FROM proposed WHERE policy_id IS NOT NULL
    """, (batch,))}


def clean(text):
    normalized = compact(text).casefold()
    return (full_message_claim.structured_source(text) and not sensitive_turn(text)
            and not any(word in normalized for word in ("傻逼", "操你", "他妈的", "狗屎", "妈的", "fuck", "shit",
                "操他", "草泥马", "傻叉", "混蛋")))


_UNCERTAIN = ("如果", "假如", "也许", "可能会", "说不定", "要是", "不一定", "或许", "未必", "假使")
_EXCEPTION = ("破例", "就这一次", "临时起意", "心血来潮", "一时冲动")


def questionable_basis(payload):
    """A summary can omit a qualification. Use source context only to veto,
    never to grant permission or modify evidence, content or conversation."""
    from .natural_recall import pairs

    text = compact(payload["quote"])
    obj = pairs(compact(payload.get("object", "")))
    summary = pairs(compact(payload["content"]))
    # Use disagreement only where the specific object or the most relevant
    # part of the source is implicated. No offsets or exact summary required.
    clauses = re.findall(r"[^,。!?;、]+[?]?", text)
    matches = []
    for clause in clauses:
        grams = pairs(clause)
        overlap = (len(grams & obj), len(grams & summary))
        if overlap != (0, 0):
            matches.append((overlap, clause))
    best = max((score for score, _ in matches), default=None)
    for score, clause in matches:
        if score != best:
            continue
        if any(marker in clause for marker in _UNCERTAIN):
            return True
        if payload["phase"] == "in_progress" and (
                clause.endswith("?") or any(marker in clause for marker in _EXCEPTION)):
            return True
    return False


def explicit(payload, basis):
    # An owner plan may mention a companion. It still needs its own time
    # evidence and independent review; a person claim cannot take this path.
    planned = payload.get("phase") == "planned" and payload.get("modality") == "planned"
    if ((basis != "explicit" and not (planned and basis == "third_party"))
            or payload.get("actor") != "owner" or payload["kind"] != "event"
            or payload["modality"] not in ("asserted", "planned")
            or payload["phase"] not in ("planned", "in_progress")
            or payload.keys() & {"recipient", "object_person", "invalid_at"}
            or not all(clean(t) for t in (payload["quote"], payload["content"]))):
        return False
    # A placeholder for a missing object cannot establish a standalone
    # memory. Allow paraphrases if the object has a shared lexical anchor.
    from .natural_recall import pairs
    obj = compact(payload.get("object", ""))
    if obj:
        quote, summary = compact(payload["quote"]), compact(payload["content"])
        if not (obj in quote and obj in summary or pairs(obj) & pairs(quote) & pairs(summary)):
            return False
    if payload["phase"] == "planned":
        # Immediate errands and incidental choices can be labelled planned
        # by both models. Require a shared time reference for auto-save.
        from .plan_calendar import shared_time
        if not planned or not shared_time(payload):
            return False
    # An ordinary recurring occasion is not the conditional modality.
    if any(full_message_claim.FRAMED.search(t) or any(marker in compact(t) for marker in _UNCERTAIN)
           for t in (payload["content"], payload.get("condition", ""))):
        return False
    return not questionable_basis(payload)


def change(item):
    detail = item["typed"]
    return dict(action="update" if item["base_version"] else "accept", expected_version=item["version"],
                typed=dict(stamp=detail["stamp"], payload=detail["payload"], parents=[], people={}))


def person_fact(payload, stance):
    if stance in ("relation", "habit", "like", "dislike"):
        return True
    # A name-only declaration is encoded as an event, never a new person.
    # The unique live parent is required both before review and on publication.
    alias = payload.get("alias")
    return bool(stance == "event" and alias and payload.get("object") == alias
                and payload.get("phase") == "in_progress" and payload.get("modality") == "asserted"
                and isinstance(payload.get("actor"), dict) and payload["actor"].get("mention") != alias
                and not payload.keys() & {"condition", "time_quote", "recipient", "object_person"})


def consider(driver, batch, scope, permission, proposals, bases, passed):
    memory, db = driver.memory, driver.db
    eligible = decisions(db, batch)
    for pos, _, payload, stance, replaces in sorted(proposals, key=lambda r: r[3] != "relation"):
        person = category(payload, stance) == "people"
        if pos not in passed or replaces or (not person and not explicit(payload, bases[pos])):
            continue
        if person and (bases[pos] != "third_party" or not person_fact(payload, stance)):
            continue
        row = next((r for r in eligible.values() if r["item_no"] == pos), None)
        if not row or not row["auto"] or (person and (row["category"] != "people" or not row["chat"])):
            continue
        cid = row["candidate_id"]
        if row["category"] == "plan":
            from . import plan_history
            if not plan_history.admissible(db, scope, cid, payload, driver.clock()):
                continue
        db.execute("SAVEPOINT automatic")
        try:
            item = memory.inspect(scope[1], cid)
            if (item["blocks"] or item["conflicts"] or item["base_version"] or item["status"] != "pending"
                    or item["subject_kind"] != "owner" or item["version"] != 1
                    or item["typed"]["confirm_distinct"] or item["typed"]["previous"]):
                continue
            command = change(item)
            if person:
                from .batch_people import bind
                bind(memory, scope, permission, command, driver.clock())
            result = memory._review_locked(scope, permission, cid, "batch_" + cid, command,
                                           review_payload(cid, command, digest))
            if person and not db.execute("SELECT 1 FROM eligible_assisted_recall WHERE memory_id=? AND version=?",
                                         (result["memory_id"], result["memory_version"])).fetchone():
                raise Rejected("subject_unresolved")
            db.execute("UPDATE memory_version_policy SET automatic=1 WHERE memory_id=? AND version=?",
                       (result["memory_id"], result["memory_version"]))
            if row["category"] == "plan":
                from . import growth_metrics
                growth_metrics.event("plan_create")
        except Rejected:
            db.execute("ROLLBACK TO automatic")
        finally:
            db.execute("RELEASE automatic")



def category(payload, stance):
    if payload["kind"] == "relation" or payload.get("actor") != "owner" or payload.keys() & {"object_person", "recipient"}:
        return "people"
    if stance in ("like", "dislike", "habit"):
        return "preference"
    return "plan" if payload.get("phase") in ("planned", "intended", "changed", "cancelled") else "other"


def correction_grant(db, scope, mid):
    """Same character, current category and route, still-live policy receipt only."""
    return db.execute("""
        SELECT p.category, g.binding AS policy, json_extract(g.binding,'$.policy_id') AS policy_id,
               1 AS chat
        FROM eligible_assisted_recall r JOIN memory_version_policy p USING(memory_id,version)
        JOIN cognition_scopes s ON (s.owner_id,s.character_id,s.permission_version)=(?,?,r.permission_version)
        JOIN continuous_grants g ON g.scope_id=s.id AND g.enabled=1
        WHERE r.memory_id=? AND s.mode='local' AND p.denied=0 AND p.chat_receipt=r.receipt
          AND json_extract(g.binding,'$.policy.'||p.category||'.chat')=1
          AND json_extract(g.binding,'$.chat_recipient')=r.recipient
          AND json_extract(g.binding,'$.chat_binding')=r.binding_hash
          AND json_extract(g.binding,'$.policy_id') IS NOT NULL
    """, (*scope, mid)).fetchone()


def approved_identity_links(db, group, key, row, bound):
    """Reusing a reviewed person must never grant or revive their source records."""
    if any(edge["role"] != "identity" for node in group.values() for edge in node["parents"]):
        return False
    parents = group.keys() - {key}
    values = ",".join("(?,?)" for _ in parents)
    count = db.execute(f"""
        SELECT count(*) FROM eligible_assisted_recall
        WHERE (memory_id,version) IN (VALUES {values})
          AND (recipient,binding_hash,permission_version)=(?,?,?)
    """, (*[x for pair in parents for x in pair], bound["chat_recipient"],
          bound["chat_binding"], row["permission_version"])).fetchone()[0]
    return count == len(parents)


def published(memory, mid, version, candidate, inherited=None):
    db = memory.db
    previous = db.execute(
        "SELECT * FROM memory_version_policy WHERE memory_id=? AND version=?", (mid, version - 1)
    ).fetchone()
    batch = db.execute(
        """SELECT i.stance,i.batch_id FROM memory_batch_items i JOIN memory_batches b ON b.attempt_id=i.batch_id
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
    if previous and previous["denied"]:
        return
    decision = decisions(db, batch["batch_id"]).get(candidate) if batch else inherited
    if not decision or decision["category"] != kind:
        return
    db.execute("UPDATE memory_version_policy SET policy_id=? WHERE memory_id=? AND version=?",
               (decision["policy_id"], mid, version))
    if not decision["chat"]:
        return
    # Only the fresh, reviewed version may receive a derived permission.
    bound = json.loads(decision["policy"])
    from .typed_memory import closure
    from .identity import now_ms
    try:
        row = db.execute("SELECT * FROM memory_versions WHERE memory_id=? AND version=?", (mid, version)).fetchone()
        group = closure(memory, (row["owner_id"], row["character_id"]), row["permission_version"], mid, version, at=now_ms())
        if not all(clean(group[mid, version]["payload"][k]) for k in ("quote", "content")):
            return
        if len(group) > 1 and not approved_identity_links(db, group, (mid, version), row, bound):
            return
    except Rejected:
        return
    receipt = new_id()
    db.execute("INSERT INTO assisted_recall VALUES (?,?,?,?,?,?,1)",
               (mid, version, receipt, bound["chat_recipient"], bound["chat_binding"], row["permission_version"]))
    db.execute("UPDATE memory_version_policy SET chat_receipt=? WHERE memory_id=? AND version=?",
               (receipt, mid, version))


def restricted(store, row):
    """Record a redacted, non-publishable review marker. Never route the original to extraction."""
    from .memory_extractor import Claim
    from .memory import VISIBILITY
    from .identity import now_ms
    memory, db = store.memory, store.db
    scope, permission = memory.access(row["character_id"])
    event = row["source_event_id"]
    if db.execute("SELECT 1 FROM memory_evidence WHERE source_event_id=?", (event,)).fetchone():
        return
    raw = memory.collect_source(scope, event)
    eid, at = new_id(), now_ms()
    db.execute("INSERT INTO memory_evidence VALUES (?,?,?,?,?,?,?,?)",
               (eid, *scope, event, permission, VISIBILITY, memory.owner_actor(), at))
    claim = Claim("fact", "unknown", "restricted", "受限内容已省略", "restricted")
    cid = memory.propose(scope, permission, raw, claim, creator="local_privacy")
    db.execute("INSERT INTO memory_extractions VALUES (?,?,?,?,?,?,?,?,?)",
               (*scope, eid, cid, "local_privacy", "none", "privacy_v1", 0, at))
