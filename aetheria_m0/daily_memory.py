"""Optional, explicitly reviewed daily rules. Never infer confidence from a model score."""
from dataclasses import asdict
import json

from .identity import Rejected
from .memory import digest
from .memory_review_authority import review_payload
from .plan_calendar import schedule

from .memory_policy import clean, explicit

POLICY = "daily_owner_v2"


def rule(text, item, output):
    if (item["blocks"] or item["conflicts"] or item["base_version"] or item["version"] != 1
            or item["status"] != "pending" or item["sensitivity"] != "ordinary"
            or item["subject_kind"] != "owner" or item["created_by"] != "memory_extraction"
            or item["content"] != text or len(item["evidence_refs"]) != 1):
        return None
    if not clean(text):
        return None
    if item["memory_type"] == "fact":
        fact = output.get("fact")
        if (isinstance(fact, dict) and item["topic"].startswith("preference.")
                and fact.get("subject") == "owner" and fact.get("speaker") == "owner"
                and fact.get("phase") == "standing" and fact.get("reported") is False
                and fact.get("negated") is False and fact.get("condition") is None
                and fact.get("topic") == item["topic"] and fact.get("source_quote") == text
                and fact.get("object") and fact["object"] in text
                and not any(separator in text for separator in "，,；;、\n")
                and explicit(dict(kind="event", actor="owner", phase="in_progress",
                                  modality="asserted", quote=text, content=text), "explicit")):
            return {}
        return None
    detail = item.get("typed")
    if not detail or detail["confirm_distinct"] or detail["previous"]:
        return None
    data = detail["payload"]
    if (not explicit(data, "explicit") or data["phase"] != "planned" or data["modality"] != "planned"
            or data["quote"] != text or not schedule(data, item["received_at"])):
        return None
    return dict(typed=dict(stamp=detail["stamp"], payload=data, people={}, parents=[]))


def consider(driver, scope, row, plan, output):
    """Join the extraction transaction. An unavailable grant leaves a pending candidate."""
    db = driver.db
    assert db.in_transaction
    receipt = db.execute("SELECT candidate_id,evidence_id FROM continuous_results WHERE attempt_id=?",
                         (row["attempt_id"],)).fetchone()
    if not receipt or not receipt[0]:
        return
    cid, evidence = receipt
    db.execute("SAVEPOINT daily")
    try:
        memory = driver.memory
        item = memory.inspect(scope.character_id, cid)
        extra = rule(plan["text"], item, json.loads(output))
        if extra is None or item["evidence_refs"][0]["evidence_id"] != evidence:
            return
        # Typed event topic keys are unique even when plans collide. Do not assume
        # a fresh topic means a distinct plan. Leave competing events for review.
        if extra and (db.execute("""SELECT 1 FROM memory_candidates
                WHERE (owner_id,character_id)=(?,?) AND topic GLOB 'm2.event.*'
                AND id<>? AND status='pending' LIMIT 1""", (*scope[:2], cid)).fetchone()
                or db.execute("""SELECT 1 FROM memory_events e JOIN memory_versions v USING(memory_id,version)
                WHERE (e.owner_id,e.character_id)=(?,?) AND v.status='active'
                AND e.phase IN ('intended','planned','changed','in_progress') LIMIT 1""", scope[:2]).fetchone()):
            return
        binding = plan["binding"]
        if (binding.get("daily_policy") != POLICY or not driver.core.natural_chat
                or not driver.core.live.memory_enabled
                or driver.api_binding()[1] != binding
                or driver.core.assisted.binding(scope, recall=True)[0] != binding["daily_recall"]
                or digest(asdict(driver.core.effective_recipient)) != binding["daily_recipient"]):
            raise Rejected("authorization_changed")
        change = dict(action="accept", expected_version=1, **extra)
        result = memory._review_locked(scope[:2], item["permission_version"], cid,
            "daily_" + row["attempt_id"], change, review_payload(cid, change, digest))
        ref = dict(memory_id=result["memory_id"], memory_version=result["memory_version"])
        assisted = driver.core.assisted
        review = assisted.recall(scope, "assisted_recall_review", ref)
        assisted.recall(scope, "assisted_recall_set", dict(**ref, allow=True, review=review["review"]), join=True)
    except Rejected:
        db.execute("ROLLBACK TO daily")
    finally:
        db.execute("RELEASE daily")
