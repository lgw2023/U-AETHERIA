"""Mac Core authority for immutable Persona versions and reviewed evolution."""
import json

from . import evolution_ledger as growth, persona_entries as entries
from .evolution import LocalChineseReflection, ReflectionInput, admitted_proposal
from .identity import Rejected, new_id, now_ms, version_check
from .memory import VISIBILITY, digest, time_bound
from .memory_extractor import Source, admitted_claim

SCOPE = "(owner_id,character_id)=(?,?)"


LIVE_FIELDS = ("values", "core_trait", "self_definition", "boundaries", "interest", "habit",
               "expression_style", "interaction_preference")


def value_json(value):
    if (not isinstance(value, dict) or value.keys() != {"value", "scene"}
            or any(not isinstance(text, str) or not text.strip() or any(ord(ch) < 32 for ch in text)
                   for text in value.values())):
        raise Rejected("invalid_request")
    normalized = json.dumps({key: text.strip() for key, text in value.items()}, sort_keys=True, ensure_ascii=True)
    if len(value["scene"]) > 64 or len(value["value"]) > 320:
        raise Rejected("invalid_request")
    return normalized


class Persona:
    def __init__(self, db, identity, projection, *, adapter=None, test_policies=None):
        self.db = db
        self.identity = identity
        self.memory_projection = projection
        # Core's deployed entry point installs no automatic policies.
        self.test_policies = test_policies or {}
        self.adapter = adapter if adapter is not None else LocalChineseReflection()

    def access(self, character):
        profile = self.identity.get(character)
        if profile["state"] != "active":
            raise Rejected("archived")
        return (profile["owner_id"], character), profile["permission_version"]

    def current(self, scope):
        return self.db.execute(f"SELECT max(version) FROM persona_versions WHERE {SCOPE}", scope).fetchone()[0]

    def version(self, scope, version):
        row = self.db.execute(f"SELECT * FROM persona_versions WHERE {SCOPE} AND version=?",
                              (*scope, time_bound(version))).fetchone()
        if not row:
            raise Rejected("not_found")
        return dict(row)

    def fields(self, scope):
        rows = self.db.execute(f"""
            SELECT f.*,coalesce(l.locked,0) AS locked FROM persona_fields f
            LEFT JOIN (SELECT * FROM persona_locks WHERE {SCOPE}) l ON l.field_id=f.id ORDER BY f.id
        """, scope)
        return [{**dict(row), "mutability": self.test_policies.get(row["id"], row["mutability"])} for row in rows]

    def writable(self, scope, field_id):
        field = next((field for field in self.fields(scope) if field["id"] == field_id), None)
        if not field or field["field_group"] not in ("core", "trait") or field["mutability"] in ("immutable", "dynamic"):
            raise Rejected("field_read_only")
        return field

    def paused(self, scope):
        return bool(self.db.execute(f"SELECT paused FROM personas WHERE {SCOPE}", scope).fetchone()[0])

    def values(self, scope, permission, version):
        result = {}
        for row in self.db.execute(f"""
            SELECT f.field_id,f.value,f.origin_version,v.candidate_id FROM persona_field_values f
            JOIN persona_versions v ON (v.owner_id,v.character_id,v.version)=(f.owner_id,f.character_id,f.origin_version)
            WHERE (f.owner_id,f.character_id,f.version)=(?,?,?) ORDER BY f.field_id
        """, (*scope, version)).fetchall():
            if row["candidate_id"] and self.candidate(scope, row["candidate_id"])["extractor"] == growth.SCHEMA:
                continue  # v30 reads approved growth only from its versioned entry.
            if row["candidate_id"] is None or self.evidence_valid(scope, permission, row["candidate_id"]):
                result[row["field_id"]] = (row["value"], row["origin_version"])
        return result

    def candidate(self, scope, candidate_id):
        row = self.db.execute("""
            SELECT c.*,d.field_id,d.suggested_value,d.edited_value FROM evolution_candidates c
            JOIN evolution_candidate_changes d ON d.candidate_id=c.id
            WHERE (c.owner_id,c.character_id,c.id)=(?,?,?)
        """, (*scope, candidate_id)).fetchone()
        if not row:
            raise Rejected("not_found")
        return dict(row)

    def evidence(self, scope, candidate_id):
        row = self.candidate(scope, candidate_id)
        if row["extractor"] == growth.SCHEMA:
            return growth.evidence(self.db, row)
        return [dict(row) for row in self.db.execute(f"""
            SELECT r.memory_id,r.memory_version,r.evidence_id,r.source_event_id,r.authorized_by,
                   x.conversation_id,x.turn_id,x.actor_id,x.occurred_at,x.received_at
            FROM (SELECT * FROM evolution_evidence WHERE {SCOPE} AND candidate_id=?) r
            JOIN experience_sources x ON x.source_event_id=r.source_event_id
            ORDER BY x.history_seq
        """, (*scope, candidate_id))]

    def evidence_valid(self, scope, permission, candidate_id):
        candidate = self.candidate(scope, candidate_id)
        if candidate["permission_version"] != permission:
            return False
        if candidate["extractor"] == growth.SCHEMA:
            return growth.valid(self, scope, candidate)
        refs = self.evidence(scope, candidate_id)
        if not refs:
            return False
        if candidate["extractor"] == "persona_reflection" and self.db.execute("""
                SELECT 1 FROM evolution_evidence r JOIN experience_sources x USING(source_event_id)
                JOIN conversations c ON c.id=x.conversation_id JOIN conversation_turns q ON q.operation=x.operation
                JOIN turns t ON t.operation=x.operation WHERE r.candidate_id=? AND
                (c.state<>'active' OR q.withdrawn_at IS NOT NULL OR t.state<>'completed') LIMIT 1
            """, (candidate_id,)).fetchone():
            return False
        try:
            for memory_id, version in {(ref["memory_id"], ref["memory_version"]) for ref in refs}:
                self.memory_projection.approved(scope, permission, candidate["subject_actor_id"], memory_id, version)
        except Rejected:
            return False
        return True

    def inspect(self, character, candidate_id):
        scope, permission = self.access(character)
        row = self.candidate(scope, candidate_id)
        available = self.evidence_valid(scope, permission, candidate_id)
        status = row["status"]
        if status == "pending" and not available:
            status = "invalid"
        field_id = row["field_id"]
        before = self.values(scope, permission, row["base_persona_version"]).get(field_id)
        field = next(field for field in self.fields(scope) if field["id"] == field_id)
        refs = self.evidence(scope, candidate_id) if available else []
        if row["extractor"] == "persona_reflection":
            for ref in refs:
                observation = self.db.execute("""SELECT o.quote,v.content,n.preview_number,n.model_cited
                      FROM reflection_evidence_review n JOIN role_observations o USING(evidence_id)
                      JOIN memory_source_links l USING(evidence_id) JOIN memory_versions v
                      ON (v.memory_id,v.version)=(l.memory_id,l.version)
                      WHERE (n.candidate_id,l.evidence_id,l.memory_id,l.version)=(?,?,?,?)""",
                      (candidate_id,ref["evidence_id"],ref["memory_id"],ref["memory_version"])).fetchone()
                if observation:
                    ref.update(dict(observation))
        return {key: row[key] for key in (
            "id", "owner_id", "character_id", "subject_actor_id", "base_persona_version",
            "permission_version", "visibility_scope", "confidence", "extractor", "model", "rules_version",
            "created_at", "version", "field_id"
        )} | {"status": status, "evidence_state": "valid" if available else "invalid",
              "reason": growth.explanation(row) if available else None,
              "before": json.loads(before[0]) if before else None,
              "after": json.loads(row["edited_value"] or row["suggested_value"]) if available else None,
              "edited": row["edited_value"] is not None, "locked": bool(field["locked"]),
              "evidence_refs": refs}

    def evaluate(self, character, memory_id, memory_version, expected, permission_version):
        if getattr(self, "natural_chat", False):
            return {"candidate_id": None, "status": "no_signal"}
        scope, permission = self.access(character)
        version_check(expected, self.current(scope))
        time_bound(memory_version)
        if type(permission_version) is not int or permission != permission_version:
            raise Rejected("evidence_unavailable")
        subject = self.identity.get(character)["actor_id"]
        memory = self.memory_projection.approved(scope, permission, subject, memory_id, memory_version)
        refs = self.independent_sources(scope, memory)
        request = ReflectionInput(memory["memory_type"], memory["topic"], memory["content"], subject, expected,
                                  tuple((field, val[0]) for field, val in self.values(scope, permission, expected).items()),
                                  tuple((ref["evidence_id"], ref["source_event_id"]) for ref in refs))
        proposal = self.adapter.reflect(request)
        if proposal is None:
            return {"candidate_id": None, "status": "no_signal"}
        if proposal != admitted_proposal(request):
            raise Rejected("proposal_unverified")
        # The callback boundary can later be asynchronous. Re-check the captured versions
        # in the same transaction as the insert, even on a retry.
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            scope, live = self.access(character)
            version_check(expected, self.current(scope))
            if live != permission:
                raise Rejected("evidence_unavailable")
            self.memory_projection.approved(scope, live, subject, memory_id, memory_version)
            field = self.writable(scope, proposal.signal.field_id)
            return self.save_candidate(scope, permission, expected, memory, proposal, field, refs)

    def independent_sources(self, scope, memory):
        # Exact projection references can be more numerous than the displayed audit page.
        # Verify that each counted Owner statement actually supports the approved assertion.
        ledger = self.memory_projection.retrieval.memory
        refs = ledger.evidence(scope, memory=memory["id"], version=memory["version"], limit=-1)
        result = {}
        for ref in refs:
            raw = ledger.collect_source(scope, ref["source_event_id"])
            claim = admitted_claim(Source(raw["kind"], raw["actor_kind"], raw["content"] or "", raw["state"]))
            if (raw["actor_kind"] == "owner" and claim and claim.subject_kind == "character"
                    and (claim.memory_type, claim.topic, claim.content) ==
                    (memory["memory_type"], memory["topic"], memory["content"])):
                result.setdefault(ref["turn_id"], ref)
        return list(result.values())

    def save_candidate(self, scope, permission, expected, memory, proposal, field, refs):
        signal = proposal.signal
        field_id = field["id"]
        # Retrying the same immutable MemoryVersion may return its earlier candidate.
        signature = digest([field_id, memory["id"], memory["version"]])
        prior = self.db.execute(f"SELECT id FROM evolution_candidates WHERE {SCOPE} AND signature=?",
                                (*scope, signature)).fetchone()
        if prior:
            inspection = self.inspect(scope[1], prior["id"])
            return {"candidate_id": prior["id"], "status": inspection["status"]}
        minimum = field["evidence_requirements"]
        if len(refs) < minimum:
            return {"candidate_id": None, "status": "insufficient_evidence"}
        consumed = {row["source_event_id"] for row in self.db.execute(f"""
            SELECT source_event_id FROM evolution_evidence WHERE {SCOPE} AND field_id=?
        """, (*scope, field_id))}
        selected = [ref for ref in refs if ref["source_event_id"] not in consumed][:minimum]
        if len(selected) < minimum:
            return {"candidate_id": None, "status": "evidence_consumed"}
        suggestion = value_json({"value": signal.value, "scene": signal.scene})
        before = self.values(scope, permission, expected).get(field_id)
        if before and before[0] == suggestion:
            return {"candidate_id": None, "status": "unchanged"}
        candidate = new_id()
        self.db.execute("""
            INSERT INTO evolution_candidates(id,owner_id,character_id,subject_actor_id,base_persona_version,
                permission_version,visibility_scope,confidence,extractor,model,rules_version,reason,signature,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (candidate, *scope, proposal.subject_actor_id, expected, permission, VISIBILITY, proposal.confidence,
              self.adapter.name, self.adapter.model, self.adapter.rules_version, signal.reason, signature, now_ms()))
        self.db.execute("INSERT INTO evolution_candidate_changes VALUES (?,?,?,?,?,NULL)",
                        (*scope, candidate, field_id, suggestion))
        actor = self.identity.owner()["actor_id"]
        self.db.executemany("INSERT INTO evolution_evidence VALUES (?,?,?,?,?,?,?,?,?)",
                            [(*scope, candidate, field_id, memory["id"], memory["version"],
                              ref["evidence_id"], ref["source_event_id"], actor) for ref in selected])
        return {"candidate_id": candidate, "status": "pending"}

    def get(self, character, version=None):
        scope, permission = self.access(character)
        version = self.current(scope) if version is None else version
        row = self.version(scope, version)
        active = self.values(scope, permission, version)
        before = self.values(scope, permission, row["parent_version"])
        origins = {origin for _, origin in active.values()} | ({version} if row["candidate_id"] else set())
        refs = self.version_refs(scope, permission, origins)
        return {**row, "permission_version": permission, "paused": self.paused(scope),
                "evidence_refs": refs, "source_event_ids": sorted({ref["source_event_id"] for ref in refs}),
                "reason": (growth.explanation(self.candidate(scope, row["candidate_id"]))
                           if row["candidate_id"] and self.evidence_valid(scope, permission, row["candidate_id"])
                           else None),
                "field_origins": {key: origin for key, (_, origin) in active.items()},
                "fields": {key: json.loads(value) for key, (value, _) in active.items()},
                "field_changes": [
                    {"field_id": field, "before": json.loads(before[field][0]) if field in before else None,
                     "after": json.loads(active[field][0]) if field in active else None}
                    for (field,) in self.db.execute(f"""
                        SELECT field_id FROM persona_change_history WHERE {SCOPE} AND version=? ORDER BY field_id
                    """, (*scope, version))
                ]}

    def version_refs(self, scope, permission, origins):
        refs = {}
        for origin in sorted(origins):
            candidate = self.version(scope, origin)["candidate_id"]
            if candidate and self.evidence_valid(scope, permission, candidate):
                refs.update({ref["evidence_id"]: ref for ref in self.evidence(scope, candidate)})
        return list(refs.values())

    def projection(self, scope, permission, *, version=None):
        # The caller supplies its Conversation identity, but the Persona is shared across it.
        actual, current_permission = self.access(scope.character_id)
        if actual != scope[:2] or current_permission != permission:
            raise Rejected("evidence_unavailable")
        version = self.current(actual) if version is None else version
        return {"version": version, "fields": {
            key: json.loads(value) for key, (value, origin) in self.values(actual, permission, version).items()
            if not self.is_reflected_origin(actual, origin)
        }}

    def is_reflected_origin(self, scope, origin):
        return self.db.execute("""SELECT 1 FROM persona_versions v JOIN evolution_candidates c ON c.id=v.candidate_id
            WHERE (v.owner_id,v.character_id,v.version)=(?,?,?) AND c.extractor IN ('persona_reflection','companionship_v1')""",
            (*scope,origin)).fetchone() is not None

    def live_fields(self, scope, permission, version, *, fields=LIVE_FIELDS, excluded=None, recipient=None):
        """Project human-authored origins at this version under current evidence permissions."""
        actual, current_permission = self.access(scope.character_id)
        if actual != scope[:2] or permission != current_permission:
            raise Rejected("evidence_unavailable")
        subject = self.identity.get(scope.character_id)["actor_id"]
        rows = self.db.execute("""
            SELECT f.field_id,f.value,f.origin_version,v.action,v.candidate_id
            FROM persona_field_values f JOIN persona_versions v
              ON (v.owner_id,v.character_id,v.version)=(f.owner_id,f.character_id,f.origin_version)
            WHERE (f.owner_id,f.character_id,f.version)=(?,?,?)
        """, (*actual, version))
        values = {row["field_id"]: row for row in rows}
        result = {}
        for field in LIVE_FIELDS:
            if field not in values or field not in fields:
                continue
            row = values[field]
            if excluded is not None:
                excluded[field] = "origin_unapproved"
            candidate = row["candidate_id"]
            receipt = None
            evidence, expiry = [], None
            if candidate and row["action"] == "accept":
                reviewed = self.candidate(actual, candidate)
                if (reviewed["subject_actor_id"] != subject or reviewed["field_id"] != field
                        or reviewed["status"] != "accepted" or reviewed["permission_version"] != permission):
                    continue
                if reviewed["extractor"] == "persona_reflection" and not self.evidence_valid(actual, permission, candidate):
                    continue
                try:
                    evidence, expiry = self.live_evidence(actual, permission, subject, candidate)
                except Rejected:
                    if excluded is not None:
                        excluded[field] = "evidence_invalid"
                    continue
                if reviewed["extractor"] == "persona_reflection":
                    gate = getattr(self, "reflection_use", None)
                    receipt = gate(scope, field, row["origin_version"], row["value"], evidence, recipient) if gate and recipient else None
                    if not receipt:
                        continue
            elif candidate or row["action"] != "edit":
                continue
            try:
                value = json.loads(value_json(json.loads(row["value"])))
            except (Rejected, ValueError, TypeError):
                if excluded is not None:
                    excluded[field] = "invalid_value"
                continue
            reference = {"field_id": field, "version": version, "origin_version": row["origin_version"],
                         "origin": "growth" if candidate else "manual", "subject_actor_id": subject,
                         "evidence": evidence, "valid_until": expiry}
            if receipt:
                reference["reflection_receipt"] = receipt
            result[field] = {"field": field, **value}, reference
            if excluded is not None:
                del excluded[field]
        return result

    def live_evidence(self, scope, permission, subject, candidate):
        sources = self.evidence(scope, candidate)
        if not sources:
            raise Rejected("evidence_unavailable")
        # evolution_evidence binds the exact MemoryVersion/evidence/source tuples by composite
        # foreign keys. approved() checks every linked source's permission and suppression.
        expires = []
        for memory, version in {(r["memory_id"], r["memory_version"]) for r in sources}:
            item = self.memory_projection.approved(scope, permission, subject, memory, version)
            if item["valid_until"] is not None:
                expires.append(item["valid_until"])
        deps = [{k: row[k] for k in ("memory_id", "memory_version", "evidence_id", "source_event_id")}
                for row in sources]
        return deps, min(expires, default=None)

    def matches_snapshot(self, scope, context):
        if "persona_hash" not in context:
            return True
        try:
            effective = self.projection(scope, context["scope"]["permission_version"],
                                        version=context["persona_version"])
        except Rejected:
            return False
        return context["persona_hash"] == digest(effective)

    def author(self, scope, action):
        if action != "auto":
            return self.identity.owner()["actor_id"]
        return self.db.execute("""
            SELECT id FROM actors WHERE (owner_id,character_id,kind)=(?,?,'agent')
        """, scope).fetchone()[0]

    def write_version(self, scope, parent, after, action, *, restored=None, candidate=None):
        version = parent + 1
        actor = self.author(scope, action)
        raw_before = {row["field_id"]: (row["value"], row["origin_version"]) for row in self.db.execute(f"""
            SELECT field_id,value,origin_version FROM persona_field_values WHERE {SCOPE} AND version=?
        """, (*scope, parent))}
        self.db.execute("INSERT INTO persona_versions VALUES (?,?,?,?,?,?,?,?,?)",
                        (*scope, version, parent, restored, candidate, action, actor, now_ms()))
        self.db.executemany("""
            INSERT INTO persona_field_values(owner_id,character_id,version,field_id,field_version,value,origin_version)
            SELECT ?,?,?,id,version,?,? FROM persona_fields WHERE id=?
        """, [(*scope, version, value, origin, field) for field, (value, origin) in after.items()])
        self.db.executemany("INSERT INTO persona_change_history VALUES (?,?,?,?)",
                            [(*scope, version, field) for field in sorted(raw_before.keys() | after.keys())
                             if raw_before.get(field) != after.get(field)])
        self.db.execute(f"""
            UPDATE evolution_candidates SET status='stale',version=version+1
            WHERE {SCOPE} AND status='pending' AND (? IS NULL OR id<>?)
            AND NOT (extractor='companionship_v1' AND json_extract(
                CASE WHEN json_valid(reason) THEN reason ELSE '{{}}' END,'$.entry') IS NOT NULL)
        """, (*scope, candidate, candidate))
        return version

    def control(self, character, request_key, change):
        if (not isinstance(request_key, str) or not 1 <= len(request_key) <= 64
                or not isinstance(change, dict) or not isinstance(change.get("action"), str)):
            raise Rejected("invalid_request")
        signature = digest(change)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            scope, permission = self.access(character)
            return self._control_locked(scope, permission, request_key, change, signature)

    def _control_locked(self, scope, permission, request_key, change, signature):
        """Reuse the existing domain write and receipt under the caller transaction."""
        existing = self.db.execute(f"""
            SELECT request_hash,result FROM persona_reviews WHERE {SCOPE} AND request_key=?
        """, (*scope, request_key)).fetchone()
        if existing:
            if existing["request_hash"] != signature:
                raise Rejected("id_conflict")
            return json.loads(existing["result"])
        candidate = change.get("candidate_id")
        result = self.apply_control(scope, permission, change)
        self.db.execute("""
            INSERT INTO persona_reviews(owner_id,character_id,request_key,request_hash,candidate_id,action,
                                        result,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?)
        """, (*scope, request_key, signature, candidate, change["action"], json.dumps(result),
              self.author(scope, change["action"]), now_ms()))
        return result

    def apply_control(self, scope, permission, change):
        action = change["action"]
        expected = change.get("expected_persona_version")
        current = self.current(scope)
        if "entry_id" in change:
            version_check(expected, current)
            return entries.control(self, scope, permission, change, current, self.values(scope, permission, current))
        # Preserve an explicit user's field change if an automatic commit won the
        # lock first. An intervening human version still requires a refreshed edit.
        if action != "edit" or not self.automatic_only_since(scope, expected, current):
            version_check(expected, current)
        before = self.values(scope, permission, current)
        if action == "edit" and change.keys() == {"action", "expected_persona_version", "field_id", "value"}:
            field = self.writable(scope, change["field_id"])
            after = dict(before)
            if change["value"] is None:
                after.pop(field["id"], None)
            else:
                after[field["id"]] = (value_json(change["value"]), current + 1)
            return {"version": self.write_version(scope, current, after, action)}
        if action == "lock" and change.keys() == {"action", "expected_persona_version", "field_id", "locked"}:
            field = self.writable(scope, change["field_id"])
            if type(change["locked"]) is not bool:
                raise Rejected("invalid_request")
            self.db.execute("""
                INSERT INTO persona_locks VALUES (?,?,?,?,?,?)
                ON CONFLICT(owner_id,character_id,field_id) DO UPDATE SET
                  locked=excluded.locked,updated_by=excluded.updated_by,updated_at=excluded.updated_at
            """, (*scope, field["id"], change["locked"], self.identity.owner()["actor_id"], now_ms()))
            return {"field_id": field["id"], "locked": change["locked"], "version": current}
        if action == "pause" and change.keys() == {"action", "expected_persona_version", "paused"}:
            if type(change["paused"]) is not bool:
                raise Rejected("invalid_request")
            self.db.execute(f"UPDATE personas SET paused=? WHERE {SCOPE}", (change["paused"], *scope))
            return {"paused": change["paused"], "version": current}
        if action == "rollback" and change.keys() == {"action", "expected_persona_version", "target_version"}:
            target = self.version(scope, change["target_version"])["version"]
            after = self.values(scope, permission, target)
            for field in self.fields(scope):
                key = field["id"]
                if field["locked"] and before.get(key) != after.get(key):
                    raise Rejected("field_locked")
                if before.get(key) and after.get(key) and before[key] != after[key]:
                    previous = growth.origin(self, scope, after[key][1])
                    if previous and previous["extractor"] == growth.SCHEMA and not growth.origin(self, scope, before[key][1]):
                        raise Rejected("field_locked")
            version = self.write_version(scope, current, after, action, restored=target)
            entries.restore(self, scope, permission, current, target, version)
            return {"version": version}
        if action in ("accept", "auto", "edit_candidate", "reject"):
            return self.review_candidate(scope, permission, current, before, change)
        raise Rejected("invalid_request")

    def automatic_only_since(self, scope, expected, current):
        return (type(expected) is int and 1 <= expected < current and self.db.execute(f"""
            SELECT count(*) FROM persona_versions WHERE {SCOPE} AND version>? AND action='auto'
        """, (*scope, expected)).fetchone()[0] == current - expected)

    def review_candidate(self, scope, permission, current, before, change):
        action = change["action"]
        allowed = {"action", "expected_persona_version", "candidate_id", "expected_candidate_version"}
        if action == "edit_candidate":
            allowed.add("value")
        if change.keys() != allowed or not isinstance(change["candidate_id"], str):
            raise Rejected("invalid_request")
        candidate = self.candidate(scope, change["candidate_id"])
        candidate_id = candidate["id"]
        status = candidate["status"]
        if status == "stale":
            raise Rejected("version_conflict")
        if status != "pending":
            raise Rejected("review_closed")
        version_check(change["expected_candidate_version"], candidate["version"])
        entry = candidate["extractor"] == growth.SCHEMA and json.loads(candidate["reason"]).get("entry")
        if not entry:
            version_check(candidate["base_persona_version"], current)
        elif entry in entries.revisions(self, scope, current) and action != "reject":
            raise Rejected("version_conflict")
        if candidate["extractor"] == growth.SCHEMA and action != "reject":
            if self.paused(scope) or action == "auto" or candidate["field_id"] in before:
                raise Rejected("automatic_unavailable")
        if action != "reject":
            if not self.evidence_valid(scope, permission, candidate_id):
                raise Rejected("evidence_unavailable")
            field = self.writable(scope, candidate["field_id"])
            if field["locked"]:
                raise Rejected("field_locked")
            if action == "auto" and (candidate["extractor"] == "persona_reflection" or field["mutability"] != "auto_with_evidence" or self.paused(scope)
                                     or candidate["edited_value"] is not None):
                raise Rejected("automatic_unavailable")
        if action == "edit_candidate":
            self.db.execute("UPDATE evolution_candidate_changes SET edited_value=? WHERE candidate_id=?",
                            ((entries.pair if entry else value_json)(change["value"]), candidate_id))
        elif candidate["extractor"] == growth.SCHEMA and action == "accept":
            current = entries.accept(self, scope, current, before, candidate, False)
            status = "accepted"
        elif action in ("accept", "auto"):
            next_fields = {**before, field["id"]: (candidate["edited_value"] or candidate["suggested_value"], current + 1)}
            current = self.write_version(scope, current, next_fields, action, candidate=candidate_id)
            status = "accepted"
        else:
            status = "rejected"
        self.db.execute("UPDATE evolution_candidates SET status=?,version=version+1 WHERE id=?", (status, candidate_id))
        return {"candidate_id": candidate_id, "status": status, "version": current,
                "candidate_version": candidate["version"] + 1}

    def versions_page(self, character, after, limit):
        scope, _ = self.access(character)
        rows = self.db.execute(f"""
            SELECT * FROM persona_versions WHERE {SCOPE} AND version>? ORDER BY version LIMIT ?
        """, (*scope, time_bound(after), limit + 1)).fetchall()
        return {"items": [dict(row) for row in rows[:limit]],
                "next_cursor": rows[limit - 1]["version"] if len(rows) > limit else None}

    def audit(self, character, after, limit):
        scope, _ = self.access(character)
        rows = self.db.execute(f"""
            SELECT seq,action,candidate_id,result,created_by,created_at FROM persona_reviews
            WHERE {SCOPE} AND seq>? ORDER BY seq LIMIT ?
        """, (*scope, time_bound(after), limit + 1)).fetchall()
        return {"items": [{**dict(row), "result": json.loads(row["result"])} for row in rows[:limit]],
                "next_cursor": rows[limit - 1]["seq"] if len(rows) > limit else None}

    def candidates_page(self, character, after, limit, *, pending_only=True):
        scope, _ = self.access(character)
        rows = self.db.execute(f"""
            SELECT id FROM evolution_candidates WHERE {SCOPE} AND extractor NOT IN ('experience_v1','chapters_v1','chapters_v2') AND id>? AND (?=0 OR status='pending')
            ORDER BY id LIMIT ?
        """, (*scope, after or "", pending_only, limit + 1)).fetchall()
        items = []
        for row in rows[:limit]:
            inspected = self.inspect(character, row["id"])
            if not pending_only or inspected["status"] == "pending":
                items.append(inspected)
        return {"items": items, "next_cursor": rows[limit - 1]["id"] if len(rows) > limit else None}
