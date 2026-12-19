"""Optional, explicitly reviewed daily rules. Never infer confidence from a model score."""
from dataclasses import asdict
import json
import re

from .identity import Rejected
from .memory import digest
from .memory_review_authority import review_payload
from .plan_calendar import schedule

POLICY = "daily_owner_v1"
# Only simple, affirmative, entire utterances about a small set of neutral activities.
_PREFIX = r"(?:(?:请|帮我)?记住[，,]?)?我"
_FOOD = re.compile(_PREFIX + r"(?:一直|平时)?(?:喜欢|爱)吃(?:豆浆油条|面条|米饭|意面|早餐|苹果|面包)[。！!]?")
_DRINK = re.compile(_PREFIX + r"(?:一直|平时)?(?:喜欢|爱)喝(?:豆浆|绿茶|红茶|牛奶|咖啡|白开水)[。！!]?")
_PLAN = re.compile(_PREFIX + r"(明天|后天|下周[一二三四五六日天])(?:打算|计划)?(去旅游|散步|看书|画画|练琴|跑步)[。！!]?")


def rule(text, item, output):
    if (item["blocks"] or item["conflicts"] or item["base_version"] or item["version"] != 1
            or item["status"] != "pending" or item["sensitivity"] != "ordinary"
            or item["subject_kind"] != "owner" or item["created_by"] != "memory_extraction"
            or item["content"] != text or len(item["evidence_refs"]) != 1):
        return None
    if item["memory_type"] == "fact":
        cue = {"preference.food": _FOOD, "preference.drink": _DRINK}.get(item["topic"])
        fact = output.get("fact")
        if (cue and cue.fullmatch(text) and isinstance(fact, dict)
                and fact["negated"] is False and fact["condition"] is None
                and fact["topic"] == item["topic"] and fact["source_quote"] == text):
            return {}
        return None
    match = _PLAN.fullmatch(text)
    detail = item.get("typed")
    if not match or not detail or detail["confirm_distinct"] or detail["previous"]:
        return None
    data = detail["payload"]
    if (data["kind"] != "event" or data["actor"] != "owner" or data["phase"] != "planned"
            or data["modality"] != "planned" or data.get("time_quote") != match[1]
            or data["action"] != match[2] or data["quote"] != text
            or data.keys() & {"recipient", "object_person", "location", "condition", "quantity", "invalid_at"}
            or ("object" in data and data["object"] not in match[2])
            or not schedule(data, item["received_at"])):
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
