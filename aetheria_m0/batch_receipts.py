"""Compact, local chat actions. Rebuild the proposed update from the ledger on click."""

import json

from .plan_calendar import schedule
from .identity import Rejected, new_id
from .memory import digest
from .memory_policy import change, clean
from .memory_review_authority import review_payload


def receipts(db, scope, operations):
    if not operations:
        return {}
    rows = db.execute("""
        SELECT x.operation,i.decision,i.memory_id,i.version,c.id,c.status,c.content,c.version,
               v.memory_id,v.version,v.content,ar.enabled,e.qualifiers,p.automatic,
               json_extract(d.payload,'$.actor') AS actor, d.payload,x.occurred_at
        FROM json_each(?) wanted JOIN experience_sources x ON x.operation=wanted.value
        JOIN memory_inbox n USING(source_event_id)
        JOIN memory_batch_items i USING(batch_id,source_no)
        JOIN memory_candidates c ON c.id=i.candidate_id
        JOIN characters ch ON ch.id=x.character_id AND ch.permission_version=c.permission_version
        JOIN memory_candidate_details d ON d.candidate_id=c.id AND d.candidate_version=1
        LEFT JOIN memory_reviews r ON r.candidate_id=c.id AND r.action IN ('accept','update')
        LEFT JOIN memory_versions v ON v.review_id=r.id AND v.status='active'
        LEFT JOIN memory_version_policy p ON (p.memory_id,p.version)=(v.memory_id,v.version)
        LEFT JOIN assisted_recall ar ON (ar.memory_id,ar.version)=(v.memory_id,v.version)
        LEFT JOIN memory_events e ON (e.memory_id,e.version)=(v.memory_id,v.version)
        WHERE (x.owner_id,x.character_id,x.conversation_id)=(?,?,?) AND n.state='done'
          AND i.decision IN ('candidate','conflict') AND c.sensitivity='ordinary'
          AND NOT EXISTS(SELECT 1 FROM memory_tombstones t WHERE t.memory_id=coalesce(i.memory_id,v.memory_id))
          AND (p.automatic=1 OR (i.decision='conflict' AND c.status='pending' AND c.version=1
            AND NOT EXISTS(SELECT 1 FROM memory_candidates alt
                WHERE (alt.owner_id,alt.character_id,alt.subject_actor_id,alt.memory_type,alt.topic)=
                      (c.owner_id,c.character_id,c.subject_actor_id,c.memory_type,c.topic)
                  AND alt.status='pending' AND alt.content<>c.content)
            AND EXISTS(SELECT 1 FROM memory_versions old WHERE (old.memory_id,old.version)=(i.memory_id,i.version)
                       AND old.status='active' AND old.permission_version=ch.permission_version)))
        ORDER BY (i.decision='conflict' AND p.automatic=1) DESC,i.decision DESC,i.item_no
    """, (json.dumps(operations), *scope))
    result = {}
    for op, decision, base, revision, cid, status, text, number, mid, ver, summary, enabled, meta, auto, actor, raw, received_at in rows:
        if auto:
            entry = dict(status="auto_saved", memory_id=mid, memory_version=ver, summary=summary,
                         chat_revoked=enabled == 0, local_only=enabled is None)
            if decision == "conflict" and mid == base and ver == revision+1:
                entry.update(status="plan_updated", candidate_id=cid, token=digest([op, cid, mid, ver, raw]))
            elif meta and json.loads(meta).get("timeline"):
                entry.update(candidate_id=cid, token=digest([op, cid, mid, ver, raw]))
            day = json.loads(meta).get("plan_day") if meta else None
            if day:
                entry["plan_day"] = day
        elif actor == "owner" and clean(text) and clean(json.loads(raw)["quote"]):
            entry = dict(status="conflict", candidate_id=cid, summary=text,
                         token=digest([op, cid, number, base, revision, raw]))
            if day := schedule(json.loads(raw), received_at):
                entry["plan_day"] = day
        else:
            continue
        group = result.setdefault(op, [])
        if len(group) < 3:
            group.append(entry)
    return result


def resolve(driver, scope, req, valid_id):
    op, cid = req["operation"], req["candidate_id"]
    if not valid_id(op) or not valid_id(cid) or req["choice"] not in ("update", "ignore", "restore", "withdraw"):
        raise Rejected("invalid_request")
    if req["choice"] == "withdraw":
        from .plan_history import withdraw
        return withdraw(driver, scope, op, cid, req["token"])
    rows = receipts(driver.db, scope, [op]).get(op, [])
    entry = next((r for r in rows if r.get("candidate_id") == cid and r.get("token") == req["token"]), None)
    if not entry or (entry["status"] == "plan_updated") != (req["choice"] == "restore"):
        raise Rejected("version_conflict")
    if req["choice"] == "restore":
        from .batch_moves import restore
        return restore(driver, scope, entry)
    memory = driver.memory
    item = memory.inspect(scope.character_id, cid)
    if item["blocks"] or not item.get("typed") or not item["typed"]["previous"]:
        raise Rejected("evidence_unavailable")
    if req["choice"] == "ignore":
        command = dict(action="reject", expected_version=1)
    else:
        if any(c["kind"] != "different_value" for c in item["conflicts"]):
            raise Rejected("memory_conflict")
        command = change(item)
    return memory._review_locked(scope[:2], item["permission_version"], cid, new_id(), command,
                                 review_payload(cid, command, digest))
