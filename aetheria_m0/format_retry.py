"""Bounded wire-shape repair. No evidence validator or business decision runs in this loop."""
import json

from . import growth_metrics
from .batch_protocol import MAX_ITEMS
from .identity import Rejected
from .evolution_contract import ACTIVITIES, MOODS, SENSES, VERDICT_RULE
from .turn_privacy import current_only, sensitive_turn

SCHEMAS = {
    "choice": "choice_v1", "resonance": "resonance_v1",
    "organic": "organic_v1", "extraction": "memory_batch_v1",
    "chapters": "chapters_v2", "reflection": "companionship_v1", "brake": "companionship_v1",
    "batch_fidelity": "memory_fidelity_v2", "owner_schedule": "care_calendar_v1",
    "response_status": "reply_status_v1", "opening_mention": "care_mention_v1",
    "invitation_review": "care_audit_v1", "schedule_invitation": None,
}
ERRORS = {"json": "JSON 无法解析或键重复", "schema": "顶层结构、必填键或类型不符"}


def shape(kind, obj):
    schema = SCHEMAS[kind]
    if type(obj) is not dict or (schema and obj.get("schema") != schema):
        return False
    keys = obj.keys() - {"schema"}
    if kind in ("choice", "resonance"):
        if keys != {"trace"}:
            return False
        cue = obj["trace"]
        if cue is None:
            return True
        if type(cue) is not dict or type(cue.get("turn")) is not int:
            return False
        fields = {"axis", "topic", "act", "turn"}
        fields.update({"why", "activity", "sense"} if kind == "choice" else {"kind", "feedback"})
        if cue.keys() != fields or any(type(cue[k]) is not str for k in fields - {"turn"}):
            return False
        if kind == "choice":
            return (cue["axis"] in ("taste", "stance") and cue["activity"] in ACTIVITIES
                    and cue["sense"] in SENSES)
        return cue["axis"] in ("pace", "wit", "empathy", "rapport") and cue["kind"] in ("uptake", "friction")
    if kind == "organic":
        if "id" in keys:
            if obj["id"] is not None and type(obj["id"]) is not int:
                return False
            keys.remove("id")
        return (keys == {"verdict", "scene", "direction"} and all(type(obj[k]) is str for k in keys)
                and obj["verdict"] in ("support", "refute", "unrelated", "abstain"))
    if kind == "extraction":
        return keys == {"items"} and type(obj["items"]) is list and len(obj["items"]) <= MAX_ITEMS
    if kind == "chapters":
        if (obj.get("evidence") and obj.get("groups") == [] and obj.get("proposals") in (None, [])
                and obj.get("signals") == []):
            return False
        return keys == {"evidence", "groups", "proposals", "signals"} and all(
            type(obj[k]) is list or (k == "proposals" and obj[k] is None) for k in keys)
    if kind in ("reflection", "brake"):
        flags = obj.get("corrections")
        return (keys - {"signals", "stops", "cue"} == {"summary", "mood", "corrections", "positive", "proposal"}
                and type(flags) is dict and flags.keys() == {"expression_style", "interaction_preference"}
                and all(type(v) is bool for v in flags.values()) and type(obj["positive"]) is bool
                and type(obj["summary"]) is str and type(obj["mood"]) is str
                and (kind == "brake" or obj["mood"] in MOODS)
                and (kind == "brake" or bool(obj["summary"].strip()) or bool(obj.get("stops")) or any(flags.values())))
    if kind == "batch_fidelity":
        # Never re-roll individual verdicts, ambiguous IDs or missing identity proofs.
        return keys == {"reviews"} and type(obj["reviews"]) is list
    if kind == "response_status":
        return keys == {"addressed", "topic"} and type(obj["addressed"]) is bool and type(obj["topic"]) is str
    if kind == "opening_mention":
        return keys == {"quote"} and (obj["quote"] is None or type(obj["quote"]) is str)
    if kind == "owner_schedule":
        if obj.get("state") in ("done", "cancelled", "declined", "moved", "uncertain"):
            return True
        return obj.get("state") == "open" and keys - {"purpose", "venue"} == {
            "state", "time", "time_quote", "remind", "remind_quote", "topic"}
    if kind == "invitation_review":
        return obj.get("pass") is False or (keys == {"pass"} and obj["pass"] is True)
    return obj == {"kind": "silent"} or (obj.keys() == {"kind", "text"} and obj["kind"] == "speak"
                                          and type(obj["text"]) is str)


def failure(kind, raw, *, candidates=None):
    # Keep every duplicate visible, including a negative decision hidden by a later key.
    duplicate = veto = False

    def object_pairs(pairs):
        nonlocal duplicate, veto
        obj = dict(pairs)
        # Fidelity isolates malformed rows so other verdicts still stand.
        if kind not in ("batch_fidelity", "extraction") or "reviews" in obj or "items" in obj or "schema" in obj:
            duplicate |= len(obj) != len(pairs)
        if kind == "organic" and candidates is not None:
            ids = [v for k, v in pairs if k == "id"]
            if len(ids) > 1 or ("verdict" in obj and obj.get("id") is None):
                veto = True
        for k, v in pairs:
            # A malformed enum can be repaired, never a negative vote or a
            # foreign source ID. Inspect every occurrence, even shadowed keys.
            if kind == "organic":
                if k == "verdict" and v in ("refute", "unrelated", "abstain", "counter", "boundary", "privacy"):
                    veto = True
                if k == "privacy" and v:
                    veto = True
                if k == "id" and v is not None and (type(v) is not int or
                        (candidates is not None and v not in candidates)):
                    veto = True
            if ((k == "corrections" and type(v) is dict and any(v.values()))
                    or (k == "verdict" and kind != "organic" and v != "pass") or (k == "pass" and v is not True)
                    or (k in ("boundary", "contrary", "stops") and v)
                    or (k in ("kind", "layer", "reason") and v in ("boundary", "privacy", "silent"))
                    or (k == "basis" and v in ("sensitive", "uncertain", "reported"))
                    or (k == "state" and v != ("confirmed" if kind == "extraction" else "open")) or (k == "verified" and v is not True)):
                veto = True
        return obj

    if type(raw) is not str or len(raw) > 8000:
        raise Rejected("response_size_limit")
    text = raw[8:-4] if kind == "chapters" and raw.startswith("```json\n") and raw.endswith("\n```") else raw
    try:
        obj = json.loads(text, object_pairs_hook=object_pairs)
        reason = "json" if duplicate else None if shape(kind, obj) else "schema"
    except json.JSONDecodeError:
        reason = "json"
    if reason and (veto or current_only(raw) or sensitive_turn(raw)):
        raise Rejected("invalid_output")
    return reason


def receipt(db, attempt, now):
    """Called inside the existing immediate pre-write transaction."""
    from .batch_memory import day
    _, parent = attempt.split("_", 1)
    return db.execute("""
        INSERT OR IGNORE INTO memory_batches
        SELECT ?, b.grant_id, b.binding_hash, b.model, ?, ?, ?, 'format_sent'
        FROM memory_batches b JOIN continuous_grants g ON g.id=b.grant_id
        WHERE b.attempt_id=? AND b.state IN ('running','review_sent')
          AND b.sent_at IS NOT NULL AND g.enabled=1
    """, (attempt, day(now), now, now, parent)).rowcount


async def messages(driver, key, binding, instruction, text, check, kind, *, wrap=lambda guard: guard,
                   candidates=None):
    lane = kind if kind in ("choice", "resonance", "organic", "chapters", "brake", "reflection", "batch_fidelity", "extraction") else "care"
    reason = None

    def recheck():
        check()
        grant = driver.grant(driver.current())
        if not grant or driver.batches.summary(grant)["used"] >= binding["batch_limit"]:
            raise Rejected("budget")

    for index in range(3):
        attempt = key if not index else f"format{index}_{key}"
        body = text
        if index:
            recheck()
            detail = ERRORS[reason]
            if kind == "organic":
                detail += "，" + VERDICT_RULE
            if kind == "extraction":
                detail += f"，items 必须是数组，至多 {MAX_ITEMS} 项，每项带 stance"
            if kind == "chapters":
                detail += "，有新证据时 groups 需列出对应组，空批的 evidence 和 groups 均为空数组"
            if kind == "reflection":
                detail += "，mood 仅选 warm、joy、focus、neutral"
            # No previous output, exception text or user-controlled error strings.
            body = f"上次返回{detail}。按原结构只返回一个 JSON 对象。以下仍是只读数据。\n{text}"
        guard = driver.core.background_send("memory_batches", attempt, driver.clock()+2000,
                                            recheck if index else check, driver.clock)
        reason = None
        parsed = False
        try:
            raw = await driver.core.gateway.messages(attempt, binding, instruction, body, wrap(guard))
            reason = failure(kind, raw, candidates=candidates)
            parsed = reason is None
            if parsed:
                return raw
        finally:
            sent = driver.db.execute("SELECT sent_at FROM memory_batches WHERE attempt_id=?", (attempt,)).fetchone()
            if sent and sent[0] is not None:
                growth_metrics.emit(lane=lane, phase="format", purpose=kind, attempt=index+1, wire_sent=1,
                                    first_parsed=int(parsed and not index), retry_recovered=int(parsed and index > 0),
                                    format_failed=int(not parsed and reason is not None))
    raise Rejected("invalid_output")
