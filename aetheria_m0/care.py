"""Purpose-scoped, at-most-once care. Receipts contain no message or schedule text."""
import json
from datetime import date

from . import care_contract as contract, typed_memory
from .evolution_contract import SCHEMA, MODEL, safe
from .identity import Rejected
from .memory import digest
from .typed_memory import check

REASON = "schedule_care"
ACTIONS = ("care_later", "care_stop", "care_pause")


def key(scope, name):
    # '/' is outside the client request-key alphabet.
    return "m4/" + scope[1] + "/" + name


def read(db, scope, name):
    row = db.execute("SELECT result FROM proactive_receipts WHERE owner_id=? AND request_key=?",
                     (scope[0], key(scope, name))).fetchone()
    return json.loads(row[0]) if row else {}


def write(db, scope, name, **data):
    db.execute("""INSERT INTO proactive_receipts VALUES(?,?,?,?,?,?)
                  ON CONFLICT(owner_id,request_key) DO UPDATE SET
                  conversation_id=excluded.conversation_id,digest=excluded.digest,result=excluded.result""",
               (*scope, key(scope, name), digest(data), json.dumps(data)))


def binding(db, scope, now):
    row = db.execute("""SELECT g.*,s.permission_version FROM continuous_grants g
        JOIN cognition_scopes s ON g.scope_id=s.id
        JOIN conversations c ON (c.id,c.version,c.context_generation)=
          (s.conversation_id,s.conversation_version,s.context_generation)
        JOIN characters a ON a.id=s.character_id AND a.permission_version=s.permission_version
        WHERE (s.owner_id,s.character_id,s.conversation_id)=(?,?,?)
        AND g.enabled=1 AND s.mode='local' AND c.state='active' AND c.context_generation=1
        AND a.state='active' AND g.starts_at<=? AND (g.expires_at=0 OR g.expires_at>?)""",
        (*scope, now, now)).fetchone()
    if row:
        b = json.loads(row["binding"])
        if (b.get("evolution") == SCHEMA and b.get("evolution_model") == MODEL
                and b.get("policy", {}).get("plan", {}).get("chat") and digest(b) == row["binding_hash"]):
            return row, b


def review(db, scope, now):
    result = binding(db, scope, now)
    if result:
        grant, b = result
        return digest([scope[:2], grant["permission_version"], grant["binding_hash"],
                       contract.controls(), contract.WINDOW, MODEL, b["batch_limit"]])


def status(db, scope, now):
    current = read(db, scope, "grant")
    approval = review(db, scope, now)
    return dict(enabled=bool(approval and current.get("review") == approval), review=approval,
                window=list(contract.WINDOW), model=MODEL, paused=bool(current.get("paused")))


def configure(db, scope, settings, change, now):
    before = read(db, scope, "grant")
    enabled = change.get("care")
    check(type(enabled) is bool, "invalid_request")
    if enabled:
        check(change.keys() == {"care", "review"} and change["review"]
              and change["review"] == review(db, scope, now), "authorization_changed")
        if not settings["enabled"]:
            settings.update(enabled=True, next_due=None)
        write(db, scope, "grant", review=change["review"], paused=False,
              since=before.get("since", now), authorized=now)
    else:
        check(change.keys() == {"care"}, "invalid_request")
        write(db, scope, "grant", paused=True)
        if settings["next_due"] is None:
            settings.update(enabled=False)


def active(db, scope, now):
    approval = read(db, scope, "grant")
    if not approval.get("review") or approval["paused"] or now < approval["authorized"]:
        return
    if approval["review"] == review(db, scope, now):
        return approval


def plans(store, scope, now):
    """Require one current, consented owner fact, its original evidence and no unresolved edit."""
    db = store.db
    permission, bound = binding(db, scope, now) or (None, None)
    if not bound:
        return
    rows = db.execute("""
        SELECT e.memory_id,e.version,e.valid_at,e.time_zone,x.history_seq,x.source_event_id,r.receipt,x.received_at
        FROM memory_events e JOIN memory_versions v USING(owner_id,character_id,memory_id,version)
        JOIN memory_evidence l ON l.id=e.source_evidence_id JOIN experience_sources x USING(source_event_id)
        JOIN memory_version_policy p ON (p.memory_id,p.version)=(e.memory_id,e.version)
        JOIN eligible_assisted_recall r ON (r.memory_id,r.version,r.receipt)=(e.memory_id,e.version,p.chat_receipt)
        WHERE (e.owner_id,e.character_id,e.actor_id)=(?,?,?) AND p.denied=0 AND p.category='plan'
          AND (r.recipient,r.binding_hash,r.permission_version)=(?,?,?)
          AND e.phase IN ('planned','changed') AND e.time_precision='day' AND e.valid_at>?
          AND v.status='active' AND v.sensitivity='ordinary'
          AND NOT EXISTS (SELECT 1 FROM memory_candidates k JOIN memory_items i ON i.id=e.memory_id
            WHERE (k.owner_id,k.character_id,k.topic)=(e.owner_id,e.character_id,i.topic) AND k.status='pending')
          AND NOT EXISTS (SELECT 1 FROM memory_batch_items i JOIN memory_candidates c ON i.candidate_id=c.id
            WHERE i.memory_id=e.memory_id AND i.decision='conflict' AND c.status='pending')
        ORDER BY e.valid_at,e.memory_id LIMIT 64
    """, (*scope[:2], store.memory.owner_actor(), bound["chat_recipient"], bound["chat_binding"],
          permission["permission_version"], now - 2 * 86400000)).fetchall()
    from .projection_gate import denied
    blocked = denied(db, scope)
    for mid, ver, midnight, zone, seq, source, receipt, received in rows:
        if source in blocked:
            continue
        try:
            group = typed_memory.closure(store.memory, scope[:2], permission["permission_version"], mid, ver, at=now)
            item = group[mid, ver]
            data = item["payload"]
            day = item.get("plan_day")
            if (not day or len(group) != 1 or data.get("actor") != "owner"
                    or data.keys() & {"condition", "recipient", "object_person"}
                    or not zone or not safe(data["content"], 160) or not safe(data["quote"], 1200)):
                continue
            yield dict(mid=mid, version=ver, seq=seq, source=source, receipt=receipt,
                       proof=item["stamp"], day=day, event_date=day,
                       spoken_date=item.get("spoken_date") or date.fromtimestamp(received/1000).isoformat(), zone=zone, midnight=midnight,
                       original=data["quote"], plan=data["content"])
        except (Rejected, ValueError):
            continue


def latest(db, scope):
    return db.execute("""SELECT coalesce(max(h.seq),0) FROM conversation_history h
        JOIN conversation_turns q USING(operation) JOIN turns t USING(operation)
        WHERE (q.owner_id,q.character_id)=(?,?) AND h.kind='user' AND t.state='completed'
          AND t.session IS NOT 'local-control'""", scope[:2]).fetchone()[0]


def decision(db, scope, plan):
    return read(db, scope, "plan/" + plan["proof"])


def materialize(db, scope, plan, cutoff):
    row = decision(db, scope, plan)
    if row.get("state") != "open" or row["through"] < cutoff:
        return
    topic = plan["original"][row["start"]:row["start"]+row["length"]]
    start = row.get("purpose_start", 0)
    purpose = plan["original"][start:start+row.get("purpose_length", 0)]
    venue = plan["original"][row["venue_start"]:row["venue_start"]+row["venue_length"]] if "venue_start" in row else ""
    return dict(plan, venue=venue, topic=topic, purpose=purpose, time=row["time"], remind=row["remind"])


def identity(plan):
    # Keep suppression across new receipts and cosmetic version changes.
    return digest([plan["mid"], plan["day"]])


def choose(policy, scope, now, opening=False, reserved=None):
    db = policy.db
    grant = active(db, scope, now)
    settings = policy.settings(scope)
    local = policy.calendar(now)
    if (not grant or not settings["enabled"] or (settings["paused_until"] or 0) > now
            or policy.quiet(settings, local) or policy.context.gate(scope)):
        return
    last = read(db, scope, "last")
    interval = policy.frequencies[settings["frequency"]]
    if not reserved and (now < last.get("at", 0) + interval or db.execute("""
        SELECT 1 FROM proactive_events WHERE (owner_id,character_id)=(?,?) AND displayed_at>?
    """, (*scope[:2], now-interval)).fetchone()):
        return
    cutoff = latest(db, scope)
    choices = []
    for source in plans(policy.store, scope, now):
        plan = materialize(db, scope, source, cutoff)
        if not plan:
            continue
        phase = contract.phase(plan, now, local, opening)
        if not phase:
            continue
        token = identity(plan)
        record = read(db, scope, "offer/" + token)
        if read(db, scope, "stop/" + plan["mid"]):
            continue
        if reserved:
            if record.get("event") != reserved:
                continue
        elif record and (not record.get("later") or now < record["later"] or phase == "elapsed"):
            continue
        due = plan["time"]
        payload = dict(phase=phase, day=plan["day"], topic=plan["topic"],
                       time=policy.calendar(due).strftime("%H:%M") if due else None)
        if "spoken_date" in plan:
            payload.update(event_date=plan["day"], spoken_date=plan["spoken_date"])
            if not opening:
                # phase() already checked this local day and time zone. Give
                # both independent calls the same civil clock, including rechecks.
                ago = (local.date() - date.fromisoformat(plan["spoken_date"])).days
                payload.update(local_date=local.date().isoformat(),
                               event_relation="昨天的计划" if phase == "followup" else "今天尚未开始",
                               spoken_days_ago=ago, spoken_relation={0: "今天", 1: "昨天", 2: "前天"}.get(ago))
        if plan.get("venue"):
            payload["venue"] = plan["venue"]
        if phase == "today" and not opening and plan["remind"] and plan.get("purpose"):
            payload.update(purpose=plan["purpose"], requested=policy.calendar(plan["remind"]).strftime("%H:%M"))
        proof = dict(token=token, mid=plan["mid"], version=plan["version"], source=plan["source"],
                     receipt=plan["receipt"], signature=plan["proof"], phase=phase, zone=plan["zone"],
                     cutoff=cutoff, settings=settings["version"], grant=digest(grant))
        priority = (not (phase == "today" and plan["remind"]), phase != "today",
                    abs(now - (due or plan["midnight"])), token)
        choices.append((priority, payload, proof))
    if choices:
        _, payload, proof = min(choices, key=lambda item: item[0])
        return payload, proof


def reserve(policy, scope, now, proof, event):
    db = policy.db
    name = "offer/" + proof["token"]
    previous = read(db, scope, name)
    write(db, scope, name, event=event, phase=proof["phase"], deferred=bool(previous))
    write(db, scope, "last", at=now)
    write(db, scope, "event/" + event, **proof)
    db.execute("""UPDATE proactive_settings SET next_due=max(next_due,?)
                  WHERE (owner_id,character_id)=(?,?) AND next_due IS NOT NULL""",
               (now + policy.frequencies[policy.settings(scope)["frequency"]], *scope[:2]))


def settle(policy, scope, event, action, now):
    db = policy.db
    proof = read(db, scope, "event/" + event["event_id"])
    name = "offer/" + proof["token"]
    offer = read(db, scope, name)
    check(offer["event"] == event["event_id"])
    if action == "care_pause":
        grant = read(db, scope, "grant")
        write(db, scope, "grant", **dict(grant, paused=True))
    elif action == "care_stop":
        write(db, scope, "stop/" + proof["mid"], at=now)
    elif action == "care_later" and not offer["deferred"] and proof["phase"] == "today":
        write(db, scope, name, **dict(offer, later=now + policy.frequencies[policy.settings(scope)["frequency"]]))
    policy.end(event, now, "closed", action)
    return dict(status="closed", event_id=event["event_id"], outcome=action)


def opening(store, request, decision, now):
    worker = getattr(store, "care", None)
    if (not worker or not active(store.db, request.scope, now) or decision.action != "none" or decision.recall or decision.recall_topic
            or worker.policy.open_event() or len(request.user_input) > 100):
        return
    pending = store.next_input()
    if not pending or pending[0] != request.scope or pending[2] != request.user_input:
        return
    scope, op, _ = pending
    event = "chat-" + digest(op)
    previous = read(store.db, scope, "event/" + event)
    choice = choose(worker.policy, scope, now, True)
    if choice and (not previous or previous == choice[1]):
        payload, proof = choice
        return payload, dict(proof, event=event)


def commit(store, scope, manifest, now):
    for ref in manifest.get("included_refs", {}).get("care", []):
        proof = dict(ref)
        event = proof.pop("event")
        if not read(store.db, scope, "event/" + event):
            # This is a dispatch witness only. No cooldown or offer until
            # the completed turn is independently checked for a mention.
            write(store.db, scope, "event/" + event, **proof)
            write(store.db, scope, "check/" + proof["token"], event=event)


def live(store, scope, receipt, now):
    worker = getattr(store, "care", None)
    if not worker:
        return False
    expected = dict(receipt)
    event = expected.pop("event")
    if read(store.db, scope, "event/" + event) != expected:
        return False
    if latest(store.db, scope) == expected["cutoff"]:
        current = choose(worker.policy, scope, now, True)
        return bool(current and current[1] == expected)
    approval = active(store.db, scope, now)
    return bool(worker.policy.settings(scope)["version"] == expected["settings"] and approval and digest(approval) == expected["grant"]
                and not read(store.db, scope, "stop/" + expected["mid"])
                and any(p["proof"] == expected["signature"] and p["receipt"] == expected["receipt"]
                        and decision(store.db, scope, p).get("state") == "open"
                        for p in plans(store, scope, now)))
