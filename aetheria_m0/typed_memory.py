"""v26 owner review. All mutations run inside the caller's single writer transaction."""
from datetime import date
from hashlib import sha256
import json

from . import memory_extraction_v3 as protocol, plan_calendar
from .identity import Rejected, new_id, now_ms, valid_id
from .memory import VISIBILITY, digest
from .memory_extractor import Claim

TABLE = {"event": "memory_events", "relation": "memory_relations", "open_loop": "memory_open_loops"}
EDGE = {"event": "related", "relation": "basis", "open_loop": "closure"}


def check(ok, code="evidence_unavailable"):
    if not ok:
        raise Rejected(code)


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


# Join by exact evidence key. Scope and source hash come from the same
# admitted attempt. Never union or materialize the full extraction ledgers.
PROVENANCE = """
LEFT JOIN assisted_results r ON r.evidence_id=e.id
LEFT JOIN extraction_attempts a ON (a.attempt_id,a.source_event_id)=(r.attempt_id,e.source_event_id)
LEFT JOIN continuous_results cr ON cr.evidence_id=e.id
LEFT JOIN continuous_attempts ca ON (ca.attempt_id,ca.source_event_id)=(cr.attempt_id,e.source_event_id)
LEFT JOIN cognition_opportunities co ON (co.source_event_id,co.grant_id)=(ca.source_event_id,ca.grant_id)
LEFT JOIN cognition_scopes cs ON cs.id=co.scope_id
"""
VALID_SOURCE = """
((cr.attempt_id IS NULL AND r.rules_version='memory_extraction_v3' AND a.status='candidate'
  AND a.sent_at IS NOT NULL AND a.permission_version=e.permission_version
  AND (a.owner_id,a.character_id,a.conversation_id)=(x.owner_id,x.character_id,c.id)
  AND a.conversation_version=c.version AND a.context_generation=c.context_generation)
 OR (r.attempt_id IS NULL AND cr.rules_version='memory_extraction_v3' AND ca.status='candidate'
  AND ca.sent_at IS NOT NULL AND co.rules=cr.rules_version AND co.status='candidate'
  AND cs.permission_version=e.permission_version
  AND (cs.owner_id,cs.character_id,cs.conversation_id)=(x.owner_id,x.character_id,c.id)
  AND cs.conversation_version=c.version AND cs.context_generation=c.context_generation))
"""


def provenance(batch):
    if not batch:
        return PROVENANCE, VALID_SOURCE, "coalesce(a.source_hash,co.source_hash)"
    joins = PROVENANCE + """
    LEFT JOIN memory_inbox bi ON bi.source_event_id=e.source_event_id
    LEFT JOIN memory_batches bb ON bb.attempt_id=bi.batch_id
    LEFT JOIN cognition_scopes bs ON bs.id=bi.scope_id
    """
    valid = f"""({VALID_SOURCE} OR (
        bi.state='done' AND bb.state='done' AND bb.sent_at IS NOT NULL
        AND (bs.owner_id,bs.character_id,bs.conversation_id)=(x.owner_id,x.character_id,c.id)
        AND bs.permission_version=e.permission_version AND bs.conversation_version=c.version
        AND bs.context_generation=c.context_generation AND EXISTS (
            SELECT 1 FROM memory_batch_items bm WHERE bm.evidence_id=e.id
              AND bm.batch_id=bi.batch_id AND bm.source_no=bi.source_no AND bm.decision<>'duplicate')))"""
    return joins, valid, "coalesce(a.source_hash,co.source_hash,bi.source_hash)"


def source(memory, scope, permission, eid, candidate=None):
    joins, valid, source_hash = provenance(memory.batch)
    row = memory.db.execute(f"""
        SELECT x.source_event_id,{source_hash} AS source_hash,
               coalesce(r.candidate_id,cr.candidate_id) AS candidate_id FROM memory_evidence e
        JOIN experience_sources x USING(owner_id,character_id,source_event_id)
        JOIN conversations c ON c.id=x.conversation_id JOIN conversation_turns q USING(operation)
        JOIN turns t ON t.operation=x.operation
        {joins}
        WHERE (e.owner_id,e.character_id,e.id,e.permission_version)=(?,?,?,?)
          AND {valid} AND q.context_generation=c.context_generation
          AND c.state='active' AND q.withdrawn_at IS NULL AND t.state='completed'
          AND NOT EXISTS (SELECT 1 FROM memory_suppressed_turns WHERE operation=x.operation)
    """, (*scope, eid, permission)).fetchone()
    check(row)
    raw = memory.collect_source(scope, row["source_event_id"])
    check(raw["kind"] == "user" and raw["actor_id"] == memory.owner_actor()
          and sha256(raw["content"].encode()).hexdigest() == row["source_hash"])
    if candidate and memory.batch and memory.db.execute("""
            SELECT 1 FROM memory_batch_items WHERE evidence_id=? AND candidate_id=? AND decision<>'duplicate'
            """, (eid, candidate)).fetchone():
        return raw, candidate
    return raw, row["candidate_id"]


def manifest(scope, permission, raw, eid):
    return digest([*scope, permission, raw["conversation_id"], raw["source_event_id"], eid,
                   raw["actor_id"], raw["content"]])


def version_kind(memory, scope, mid, version):
    if not memory.typed:
        return None
    for kind, table in TABLE.items():
        if memory.db.execute(f"""SELECT 1 FROM {table}
                WHERE (owner_id,character_id,memory_id,version)=(?,?,?,?)""",
                             (*scope, mid, version)).fetchone():
            return kind
    return None


def base(memory, scope, permission, mid, version):
    check(valid_id(mid) and type(version) is int and 0 < version < 2**63, "invalid_request")
    row = memory.current_item(scope, mid)
    check(row["version"] == version, "version_conflict")
    check(not row["forgotten"] and row["permission_version"] == permission
          and version_kind(memory, scope, mid, version))
    check(not memory.db.execute("SELECT 1 FROM memory_invalidations WHERE memory_id=? AND version=?",
                                (mid, version)).fetchone())
    return row


def propose(memory, scope, permission, raw, eid, data, target):
    check(data["quote"] == raw["content"], "invalid_output")
    data = plan_calendar.anchor(data, raw["occurred_at"])
    current = base(memory, scope, permission, *target) if target else None
    prefix = "m2." + data["kind"] + "."
    topic = current["topic"] if current else prefix + new_id()
    check(topic.startswith(prefix), "memory_conflict")
    claim = Claim("summary", "owner", topic, data["content"])
    cid = memory.propose(scope, permission, raw, claim, creator="memory_extraction", typed_source=eid)
    check(cid)
    memory.db.execute("INSERT INTO memory_candidate_details VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (*scope, cid, 1, data["kind"], protocol.SCHEMA, encode(data),
                       *(target or (None, 0)), manifest(scope, permission, raw, eid), now_ms()))
    return cid


def unblocked(memory, scope, data, eid):
    # v28 consumes a source exactly once. Its siblings and future messages
    # have independent topic chains. Legacy tombstones retain their old gate.
    if memory.batch and memory.db.execute(
            "SELECT 1 FROM memory_batch_items WHERE evidence_id=?", (eid,)).fetchone():
        return
    # Equality here protects a tombstone from being re-keyed with a fresh UUID.
    # Never infer that two people or two topics coincide from their labels.
    check(not memory.db.execute("""
        SELECT 1 FROM memory_tombstones t JOIN memory_items i ON i.id=t.memory_id
        JOIN memory_versions v ON v.memory_id=i.id
        JOIN memory_source_links l ON (l.memory_id,l.version)=(v.memory_id,v.version)
        JOIN model_memory_results r USING(evidence_id)
        WHERE (t.owner_id,t.character_id)=(?,?) AND i.topic GLOB 'm2.*'
          AND (v.content=? OR r.quote=?)
    """, (*scope, data["content"], data["quote"])).fetchone())


def detail(memory, scope, permission, row, *, candidate):
    key = (*scope, row["id"], row["version"])
    check(permission == row["permission_version"])
    plan_day = None
    if candidate:
        snapshot = memory.db.execute("""SELECT * FROM memory_candidate_details
            WHERE (owner_id,character_id,candidate_id,candidate_version)=(?,?,?,?)""", key).fetchone()
        check(snapshot)
        ids = memory.usable_ids(scope, permission, candidate=row["id"])
        check(len(ids) == 1)
        eid = ids[0]
        data = json.loads(snapshot["payload"])
        mid, version = snapshot["base_memory_id"], snapshot["base_version"]
        people, parents = {}, []
    else:
        mid, version = key[2:]
        base(memory, scope, permission, mid, version)
        table = TABLE[version_kind(memory, scope, mid, version)]
        typed = memory.db.execute(f"""SELECT source_evidence_id,qualifiers FROM {table}
            WHERE (owner_id,character_id,memory_id,version)=(?,?,?,?)""", key).fetchone()
        check(typed)
        eid = typed["source_evidence_id"]
        stored = json.loads(typed["qualifiers"])
        check("payload" in stored and "people" in stored)
        data, people = stored["payload"], stored["people"]
        plan_day = stored.get("plan_day")
        check(stored.get("span") == dict(evidence_id=eid, start=0, end=len(data["quote"]),
                                        sha256=sha256(data["quote"].encode()).hexdigest()))
        parents = [dict(p) for p in memory.db.execute("""SELECT parent_memory_id AS id,parent_version AS version,role
            FROM memory_dependencies WHERE (owner_id,character_id,memory_id,version)=(?,?,?,?)
            ORDER BY parent_memory_id,parent_version,role""", key)]
    raw, cid = source(memory, scope, permission, eid, row["id"] if candidate else None)
    proof = manifest(scope, permission, raw, eid)
    if candidate:
        check(cid == row["id"] and proof == snapshot["source_manifest_hash"])
    check(data["quote"] == raw["content"] and data["content"] == row["content"])
    previous = None
    if candidate and mid:
        previous = closure(memory, scope, permission, mid, version)[mid, version]
    epoch = 0
    if candidate:
        unblocked(memory, scope, data, eid)
        if not mid and not (memory.batch and memory.db.execute(
                "SELECT 1 FROM memory_batch_items WHERE evidence_id=?", (eid,)).fetchone()):
            epoch = memory.suppression_epoch(scope)
    return dict(**({"plan_day": plan_day} if plan_day else {}),
                **({k: stored[k] for k in ("spoken_date", "event_date", "timeline") if k in stored} if not candidate else {}),
                stamp=digest([protocol.SCHEMA, key, proof, data, mid, version, people, parents, epoch]),
                confirm_distinct=bool(epoch),
                payload=data, people=people, parents=parents, previous=previous, evidence=eid)


def closure(memory, scope, permission, mid, version, *, at=None, receipt=None):
    """Re-read every dependency. A local owner review grants no automatic use."""
    check(memory.access(scope[1]) == (scope, permission))
    found, heights = {}, {}

    def visit(item, revision, depth):
        check(depth <= 8)
        check(valid_id(item) and type(revision) is int, "invalid_request")
        key = (item, revision)
        if key in found:
            check(key in heights and depth + heights[key] - 1 <= 8)
            return heights[key]
        check(len(found) < 32)
        row = base(memory, scope, permission, *key)
        if receipt:
            recipient, binding = receipt
            grant = memory.db.execute("""SELECT receipt FROM eligible_assisted_recall
                WHERE (memory_id,version,recipient,binding_hash,permission_version)=(?,?,?,?,?)""",
                                      (*key, recipient, binding, permission)).fetchone()
            check(grant)
        d = detail(memory, scope, permission, row, candidate=False)
        data = d["payload"]
        if at is not None:
            check(row["valid_from"] <= at and (row["valid_until"] is None or at < row["valid_until"]))
            check((d.get("plan_day") or data.get("valid_at", 0) <= at) and at < data.get("invalid_at", 2**63))
            if data["kind"] == "open_loop":
                check(data["state"] in ("open", "deferred") and at < data.get("due_until", 2**63))
            check(data["modality"] not in ("denied", "conditional", "reported"))
        found[key] = grant["receipt"] if receipt else d
        height = 1
        for parent in d["parents"]:
            height = max(height, 1 + visit(parent["id"], parent["version"], depth + 1))
        heights[key] = height
        return height
    visit(mid, version, 1)
    return found


def revoke(db, scope, mid, version):
    # A new receipt for an ancestor cannot reactivate an old child grant.
    db.execute("""
        WITH RECURSIVE affected(mid,rev) AS (
            VALUES (?,?)
            UNION
            SELECT d.memory_id,d.version FROM memory_dependencies d JOIN affected a
              ON (d.parent_memory_id,d.parent_version)=(a.mid,a.rev)
            WHERE (d.owner_id,d.character_id)=(?,?)
        )
        UPDATE assisted_recall SET enabled=0 WHERE (memory_id,version) IN (SELECT * FROM affected)
    """, (mid, version, *scope))


def resolve(memory, scope, aliases, choices, allowed):
    check(type(choices) is dict and aliases.keys() == choices.keys(), "subject_unresolved")
    people = {}
    for alias in aliases:
        value = choices[alias]
        if value == "new":
            value = new_id()
            memory.db.execute("INSERT INTO memory_subjects VALUES (?,?,?,'external',NULL,?,?)",
                              (*scope, value, value, now_ms()))
        else:
            check(valid_id(value) and value in allowed, "subject_unresolved")
            memory.ensure_subject(scope, value, "external")
        check(value not in people.values(), "subject_unresolved")
        people[alias] = value
    return people


def write_payload(memory, scope, mid, version, eid, data, people, edges, plan_day=None, *, correction=None):
    kind = data["kind"]
    span = dict(evidence_id=eid, start=0, end=len(data["quote"]),
                sha256=sha256(data["quote"].encode()).hexdigest())
    qualifiers = dict(payload=data, people=people, span=span)
    if kind == "event":
        received = memory.db.execute("""SELECT x.occurred_at FROM memory_evidence e
            JOIN experience_sources x USING(source_event_id) WHERE e.id=?""", (eid,)).fetchone()[0]
        if data["actor"] == "owner" and data["phase"] in ("planned", "changed", "cancelled"):
            from .plan_history import timeline
            qualifiers["timeline"] = timeline(memory.db, mid, version, received, data, plan_day)
            if correction:
                qualifiers["timeline"]["operation"] = correction
        qualifiers.update(spoken_date=date.fromtimestamp(received/1000).isoformat(), event_date=plan_day)
    if plan_day:
        qualifiers["plan_day"] = plan_day
    stored = encode(qualifiers)
    check(len(stored) <= 4096, "invalid_request")
    cols = dict(owner_id=scope[0], character_id=scope[1], memory_id=mid, version=version,
                supersedes_version=version-1 or None, valid_at=data.get("valid_at"), invalid_at=data.get("invalid_at"),
                time_precision=data.get("precision", "relative" if "time_quote" in data else "unknown"),
                time_zone=data.get("time_zone"), time_quote_ref="time_quote" if "time_quote" in data else None, modality=data["modality"],
                source_speaker_id=memory.owner_actor(), source_evidence_id=eid, qualifiers=stored)

    def person(field):
        ref = data.get(field)
        if ref is None:
            return None
        return people[ref["external_id"]] if isinstance(ref, dict) else memory.subject(scope, ref)

    if kind == "event":
        if plan_day:
            cols["time_quote_ref"] = "plan_day"
        cols.update(phase=data["phase"], actor_id=person("actor"), action_ref="action",
                    recipient_id=person("recipient"), object_id=person("object_person"))
        for name in ("object", "location", "quantity"):
            if name in data:
                cols[name+"_ref"] = name
    elif kind == "relation":
        cols.update(from_subject_id=person("from"), to_subject_id=person("to"), relation_ref="relation",
                    direction=data["direction"], state=data["state"])
    else:
        cols.update(kind=data["loop_kind"], owner_subject_id=person("holder"), counterparty_id=person("counterparty"),
                    commitment_ref="commitment", due_from=data.get("due_from"), due_until=data.get("due_until"),
                    state=data["state"])
    for parent, revision, role in edges:
        if role == EDGE[kind]:
            cols[role+"_event_id"], cols[role+"_event_version"] = parent, revision
    memory.db.execute(f"INSERT INTO {TABLE[kind]} ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
                      tuple(cols.values()))
    memory.db.executemany("INSERT INTO memory_dependencies VALUES (?,?,?,?,?,?,?)",
                          [(*scope, mid, version, *edge) for edge in edges])


def publish(memory, scope, permission, row, change, review, actor, timestamp):
    action = change["action"]
    candidate = action != "correct"
    check(change.keys() == {"typed", "action", "expected_version"}, "invalid_request")
    d = detail(memory, scope, permission, row, candidate=candidate)
    request = change["typed"]
    fields = {"stamp", "payload", "people", "parents"}
    # Separate owner opt-in within the guarded candidate review envelope.
    # The two stamps bind the new source and the exact version it replaces.
    correction = action == "update" and type(request) is dict and "corrects" in request
    if correction:
        fields.add("corrects")
        prior = d["previous"]
        check(prior and request["corrects"] == prior["stamp"], "version_conflict")
        check(prior["payload"]["kind"] == "event" and prior["payload"]["phase"] in ("completed", "cancelled")
              and d["payload"].get("phase") == prior["payload"]["phase"]
              and d["payload"]["modality"] == "corrected" and request.get("payload") == d["payload"]
              and d["evidence"] != prior["evidence"], "memory_conflict")
        old, _ = source(memory, scope, permission, prior["evidence"])
        new, _ = source(memory, scope, permission, d["evidence"])
        check(old["operation"] != new["operation"], "memory_conflict")
    if d["confirm_distinct"]:
        fields.add("distinct")
        check(type(request) is dict and request.get("distinct") is True, "memory_conflict")
    check(type(request) is dict and request.keys() == fields, "invalid_request")
    check(request["stamp"] == d["stamp"], "version_conflict")
    data, parents = request["payload"], request["parents"]
    try:
        message_level = memory.batch and memory.db.execute(
            "SELECT 1 FROM memory_batch_items WHERE evidence_id=? LIMIT 1", (d["evidence"],)
        ).fetchone() is not None
        # An immutable batch discriminator is not a free-form editable claim.
        metadata = {"anchors", "transition", "slot"}
        check(all(data.get(k) == d["payload"].get(k) for k in metadata), "invalid_request")
        semantic = {k: v for k, v in data.items() if k not in metadata}
        aliases = protocol.validate(semantic, d["payload"]["quote"], message_level=message_level)
    except (KeyError, TypeError, ValueError, RecursionError):
        raise Rejected("invalid_request") from None
    check(data["kind"] == d["payload"]["kind"], "memory_conflict")
    unblocked(memory, scope, data, d["evidence"])
    current = memory.current_for(scope, actor, "summary", row["topic"])
    if candidate:
        check(action == ("update" if current else "accept"), "memory_conflict")
    else:
        check(current is not None, "memory_conflict")
    check(not candidate or (current["version"] if current else 0) == row["base_version"], "version_conflict")
    mid, version = (current["id"], current["version"]+1) if current else (new_id(), 1)
    previous = d["previous"] if candidate else d
    if candidate and previous:
        prior = previous["payload"]
        if prior["kind"] == "event" and not correction:
            if prior["phase"] == "cancelled":
                check(message_level and data == d["payload"] and data.get("transition") == "restore"
                      and data.get("actor") == prior["actor"] == "owner" and data.get("precision") == "day"
                      and data["phase"] == "planned", "memory_conflict")
            else:
                check(prior["phase"] != "completed" and not data.get("transition") == "restore", "memory_conflict")
            if message_level and prior["phase"] in ("planned", "changed", "cancelled"):
                from .plan_history import newer
                check(newer(memory.db, mid, row["occurred_at"]), "version_conflict")
        if prior["kind"] == "open_loop":
            check(prior["state"] not in ("completed", "withdrawn", "expired"), "memory_conflict")
    allowed = set(previous["people"].values()) if previous else set()
    if message_level:
        check(data.get("alias") == d["payload"].get("alias"), "subject_unresolved")
    alias = data.get("alias")
    if alias:
        check(data["actor"] == d["payload"]["actor"], "subject_unresolved")
    anchors = set()
    edges, ancestors = [], set()
    check(type(parents) is list and len(parents) <= 8, "invalid_request")
    # A correction cannot silently discard its provenance.
    if not candidate or correction or previous and previous["parents"]:
        check(parents == previous["parents"], "version_conflict")
    for p in parents:
        check(type(p) is dict and p.keys() == {"id", "version", "role"}, "invalid_request")
        parent, revision, role = p["id"], p["version"], p["role"]
        check(valid_id(parent) and type(revision) is int and parent != mid and role in ("context", "identity", EDGE[data["kind"]]), "invalid_request")
        group = closure(memory, scope, permission, parent, revision)
        ancestor = group[parent, revision]
        if role not in ("context", "identity"):
            check(ancestor["payload"]["kind"] == "event" and all(e[2] != role for e in edges))
            if role == "closure":
                check(data["state"] == "completed" and ancestor["payload"]["phase"] == "completed")
        check(not any(e[0] == parent for e in edges), "invalid_request")
        if alias and role == "identity":
            for label, pid in labels(ancestor["payload"], ancestor["people"]):
                if label == data["actor"]["mention"]:
                    anchors.add(pid)
        allowed.update(ancestor["people"].values())
        edges.append((parent, revision, role))
        ancestors.update(group)
    check(len(ancestors) < 32)
    if alias:
        # The user must choose the exact reviewed parent, even for a unique
        # name. A stale, unrelated or newly minted identity cannot bind.
        check(type(request["people"]) is dict and len(anchors) == 1
              and request["people"].get(data["actor"]["external_id"]) in anchors,
              "subject_unresolved")
    people = resolve(memory, scope, aliases, request["people"], allowed)
    if current:
        check(timestamp >= current["valid_from"], "version_conflict")
        revoke(memory.db, scope, mid, current["version"])
        memory.supersede(scope, mid, current, timestamp, timestamp)
    else:
        memory.db.execute("INSERT INTO memory_items VALUES (?,?,?,?,?,?,?)",
                          (mid, *scope, actor, "summary", row["topic"], VISIBILITY))
    # The final review FK is deferred. No intermediate commit or nested transaction.
    reason = {"accept": "accepted", "correct": "user_correction", "update": "temporal_update"}[action]
    memory.write_version(scope, mid, version, {**dict(row), "content": data["content"]}, permission,
                         timestamp, None, actor, timestamp, review, reason, [d["evidence"]])
    plan_day = None
    # Only a summary edit may retain the prior exception to valid_at.
    # Reproduce it from the original source clock, never the correction clock.
    summary_only = (not candidate and d.get("plan_day") and people == d["people"]
                    and data == dict(d["payload"], content=data["content"]))
    if (candidate and data == d["payload"] or summary_only) and data.get("precision") == "day":
        raw, _ = source(memory, scope, permission, d["evidence"])
        day = plan_calendar.schedule(data, raw["occurred_at"])
        if candidate or day == d["plan_day"]:
            plan_day = day
    write_payload(memory, scope, mid, version, d["evidence"], data, people, edges, plan_day)
    closure(memory, scope, permission, mid, version)
    if not candidate:
        return dict(memory_id=mid, version=version, status="active")
    memory.db.execute("UPDATE memory_candidates SET status='accepted',version=version+1,memory_id=? WHERE id=?",
                      (mid, row["id"]))
    return dict(candidate_id=row["id"], version=row["version"]+1, status="accepted",
                memory_id=mid, memory_version=version)


def person_impact(memory, scope, permission, mid, version, person):
    """Return only version keys, including historical identity links and their consumers."""
    check(valid_id(person), "invalid_request")
    current = closure(memory, scope, permission, mid, version)[mid, version]
    check(person in current["people"].values(), "subject_unresolved")
    memory.ensure_subject(scope, person, "external")
    rows = memory.db.execute("""
        WITH RECURSIVE roots(mid) AS (
            SELECT memory_id FROM memory_events WHERE (owner_id,character_id)=(?1,?2)
              AND ?3 IN (actor_id,object_id,recipient_id)
            UNION SELECT memory_id FROM memory_relations WHERE (owner_id,character_id)=(?1,?2)
              AND ?3 IN (from_subject_id,to_subject_id)
            UNION SELECT memory_id FROM memory_open_loops WHERE (owner_id,character_id)=(?1,?2)
              AND ?3 IN (owner_subject_id,counterparty_id)
        ), affected(mid) AS (
            SELECT mid FROM roots
            UNION SELECT d.memory_id FROM memory_dependencies d JOIN affected a ON a.mid=d.parent_memory_id
              WHERE (d.owner_id,d.character_id)=(?1,?2)
        )
        SELECT v.memory_id,v.version FROM affected a JOIN memory_versions v ON v.memory_id=a.mid
        WHERE (v.owner_id,v.character_id,v.status)=(?1,?2,'active')
          AND NOT EXISTS (SELECT 1 FROM memory_tombstones t WHERE t.memory_id=a.mid)
        ORDER BY v.memory_id
    """, (*scope, person)).fetchall()
    items = [dict(r) for r in rows]
    check(items and all(memory.current_item(scope, i["memory_id"])["permission_version"] == permission
                        for i in items))
    return dict(person=person, items=items, stamp=digest([scope, permission, current["stamp"], person, items]))


def forget_related(memory, scope, permission, row, impact):
    check(type(impact) is dict, "invalid_request")
    actual = person_impact(memory, scope, permission, row["id"], row["version"], impact.get("person"))
    check(impact == actual, "version_conflict")
    for item in actual["items"]:
        if item["memory_id"] == row["id"]:
            continue
        change = dict(action="forget", expected_version=item["version"])
        memory._review_locked(scope, permission, item["memory_id"], new_id(), change,
                              digest(["typed-person-forget", actual["stamp"], item]))


def labels(payload, people):
    for ref in payload.values():
        if isinstance(ref, dict) and "mention" in ref:
            pid = people[ref["external_id"]]
            yield ref["mention"], pid
            if payload.get("alias") and ref == payload.get("actor"):
                yield payload["alias"], pid


def identity_options(memory, scope, permission):
    """Bounded local picker. Never infer matches or send labels to extraction."""
    options, seen = [], set()
    rows = memory.db.execute("""SELECT v.memory_id,v.version FROM memory_versions v
        JOIN memory_items i ON (i.owner_id,i.character_id,i.id)=(v.owner_id,v.character_id,v.memory_id)
        WHERE (v.owner_id,v.character_id,v.permission_version,v.status)=(?,?,?,'active')
          AND i.topic GLOB 'm2.*' ORDER BY v.created_at DESC,v.memory_id LIMIT 32""", (*scope, permission))
    for row in rows:
        key = tuple(row)
        try:
            d = closure(memory, scope, permission, *key)[key]
        except Rejected:
            continue
        for label, pid in labels(d["payload"], d["people"]):
            if (label, pid) not in seen:
                options.append(dict(person=pid, mention=label, content=d["payload"]["content"],
                                    parent=dict(id=key[0], version=key[1], role="identity")))
                seen.add((label, pid))
                if len(options) == 12:
                    return options
    return options
