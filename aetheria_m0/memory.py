"""Mac Core's transactional Memory authority."""
from hashlib import sha256
import json

from .social_signals import shared_topic
from .turn_privacy import private
from .identity import Rejected, new_id, now_ms, version_check
from .memory_extractor import LocalChineseExtractor, RULES_VERSION, Source, admitted_claim, allowed_edit

VISIBILITY = "character_private"


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def time_bound(value):
    if type(value) is not int or not 0 <= value < 2**63:
        raise Rejected("invalid_request")
    return value


class Memory:
    def __init__(self, db, identity, extractor=None):
        self.db = db
        version = db.execute("PRAGMA user_version").fetchone()[0]
        self.category_policy = version >= 29
        self.batch = version >= 28
        self.typed = version >= 26
        self.full_message = version >= 22
        self.result_table = "model_memory_results" if version >= 21 else "assisted_results"
        self.observations = version >= 20
        self.assisted = version >= 19
        self.identity = identity
        self.extractor = extractor if extractor is not None else LocalChineseExtractor()

    def access(self, character):
        profile = self.identity.get(character)
        if profile["state"] != "active":
            raise Rejected("archived")
        return (profile["owner_id"], character), profile["permission_version"]

    def owner_actor(self):
        return self.identity.owner()["actor_id"]

    def subject(self, scope, kind):
        column = "a.kind='owner'" if kind == "owner" else "a.kind='character' AND a.character_id=?"
        args = (*scope, now_ms(), scope[0], *(() if kind == "owner" else (scope[1],)))
        row = self.db.execute(f"""
            INSERT INTO memory_subjects(owner_id,character_id,id,kind,actor_id,created_at)
            SELECT ?,?,a.id,a.kind,a.id,? FROM actors a WHERE a.owner_id=? AND {column}
            ON CONFLICT DO NOTHING RETURNING id
        """, args).fetchone()
        if row:
            return row["id"]
        return self.db.execute(f"SELECT a.id FROM actors a WHERE a.owner_id=? AND {column}",
                               (scope[0], *(() if kind == "owner" else (scope[1],)))).fetchone()["id"]

    def ensure_subject(self, scope, subject, kind=None):
        row = self.db.execute("""
            SELECT kind FROM memory_subjects WHERE (owner_id,character_id,id)=(?,?,?)
        """, (*scope, subject)).fetchone()
        if row is None or (kind is not None and row["kind"] != kind):
            raise Rejected("subject_unresolved")

    def collect_source(self, scope, source_event_id):
        row = self.db.execute("""
            SELECT x.*,h.kind,h.content,h.state,a.kind AS actor_kind
            FROM experience_sources x JOIN conversation_history h ON h.seq=x.history_seq
            JOIN actors a ON a.id=x.actor_id AND a.owner_id=x.owner_id
            WHERE (x.owner_id,x.character_id,x.source_event_id)=(?,?,?)
        """, (*scope, source_event_id)).fetchone()
        if row is None:
            raise Rejected("not_found")
        # Both sides of a one-turn exchange are unavailable as evidence.
        original = self.db.execute("SELECT input FROM operations WHERE id=?", (row["operation"],)).fetchone()
        if original and private(original["input"]):
            raise Rejected("evidence_unavailable")
        # A source blocked for a forgotten memory stays out of the extractor,
        # including when it shares a turn with another linked source.
        if self.db.execute("""
            SELECT 1 FROM memory_suppressed_turns WHERE (owner_id,character_id,operation)=(?,?,?)
        """, (*scope, row["operation"])).fetchone():
            raise Rejected("evidence_unavailable")
        return row

    def extract(self, character, source_event_id):
        scope, permission = self.access(character)
        if self.batch and self.db.execute(
                "SELECT 1 FROM memory_inbox WHERE source_event_id=?", (source_event_id,)).fetchone():
            raise Rejected("source_already_reviewed")
        raw = self.collect_source(scope, source_event_id)
        with self.db:
            admitted = self.db.execute("""
                SELECT e.id,e.permission_version,x.candidate_id FROM memory_evidence e
                JOIN memory_extractions x ON (x.owner_id,x.character_id,x.evidence_id)=(e.owner_id,e.character_id,e.id)
                WHERE (e.owner_id,e.character_id,e.source_event_id)=(?,?,?)
            """, (*scope, source_event_id)).fetchone()
            if admitted:
                if admitted["permission_version"] != permission:
                    raise Rejected("evidence_unavailable")
                return {"candidate_id": admitted["candidate_id"]}
            evidence_id = None
            if self.assisted:
                other = self.db.execute(f"""
                    SELECT e.id,e.permission_version,r.candidate_id FROM {self.result_table} r
                    JOIN memory_evidence e ON e.id=r.evidence_id
                    WHERE (e.owner_id,e.character_id,e.source_event_id)=(?,?,?)
                """, (*scope, source_event_id)).fetchone()
                if other:
                    if other["permission_version"] != permission:
                        raise Rejected("evidence_unavailable")
                    if other["candidate_id"]:
                        return {"candidate_id": other["candidate_id"]}
                    evidence_id = other["id"]
            if getattr(self, "schema_pipeline", False):
                # Synchronous inspection can replay a recorded candidate only.
                return {"candidate_id": None}
            source = Source(raw["kind"], raw["actor_kind"], raw["content"] or "", raw["state"])
            proposed = self.extractor.extract(source)
            if proposed is not None and proposed != admitted_claim(source):
                raise Rejected("proposal_unverified")
            if evidence_id is None:
                evidence_id = new_id()
                self.db.execute("INSERT INTO memory_evidence VALUES (?,?,?,?,?,?,?,?)",
                                (evidence_id,*scope,source_event_id,permission,VISIBILITY,self.owner_actor(),now_ms()))
            candidate_id = self.propose(scope, permission, raw, proposed) if proposed else None
            self.db.execute("""
                INSERT INTO memory_extractions VALUES (?,?,?,?,?,?,?,?,?)
            """, (*scope, evidence_id, candidate_id, self.extractor.name, self.extractor.model, RULES_VERSION,
                  int(proposed.explicit_request) if proposed else 0, now_ms()))
            return {"candidate_id": candidate_id}

    def current_for(self, scope, subject, memory_type, topic):
        return self.db.execute("""
            SELECT i.id,i.subject_actor_id,i.memory_type,i.topic,v.*,
                   EXISTS (SELECT 1 FROM memory_tombstones t WHERE t.memory_id=i.id) AS forgotten
            FROM memory_items i JOIN memory_versions v ON v.memory_id=i.id
            WHERE (i.owner_id,i.character_id,i.subject_actor_id,i.memory_type,i.topic)=(?,?,?,?,?)
              AND v.status='active'
        """, (*scope, subject, memory_type, topic)).fetchone()

    def propose(self, scope, permission, raw, claim, *, creator=None, typed_source=None):
        subject = self.subject(scope, claim.subject_kind) if claim.subject_kind in {"owner", "character"} else None
        if claim.topic.startswith("relationship.external."):
            # This closed assertion explicitly names an already confirmed, role-local Actor ID.
            subject = claim.topic.rsplit(".", 1)[-1]
            self.ensure_subject(scope, subject, "external")
        current = self.current_for(scope, subject, claim.memory_type, claim.topic) if subject else None
        if self.topic_suppressed(scope, subject, claim.topic):
            return None
        base = current["version"] if current else 0
        signature = digest([subject or raw["source_event_id"], claim.memory_type, claim.topic,
                            claim.content, base, permission])
        # Every typed transition is a separate, explicitly selected source.
        if typed_source:
            signature = digest([signature, typed_source])
        prior = None if typed_source else self.db.execute("""
            SELECT id FROM memory_candidates WHERE (owner_id,character_id)=(?,?)
              AND (signature=? OR (subject_actor_id=? AND memory_type=? AND topic=? AND content=?
                    AND (status='rejected' OR (status='accepted' AND memory_id=? AND permission_version=?))))
            ORDER BY created_at,id LIMIT 1
        """, (*scope, signature, subject, claim.memory_type, claim.topic, claim.content,
              current["id"] if current and current["content"] == claim.content and not shared_topic(claim.topic) else None, permission)).fetchone()
        if prior:
            if claim.explicit_request:
                self.db.execute("UPDATE memory_candidates SET explicit_request=1 WHERE id=?", (prior["id"],))
            return prior["id"]
        candidate = new_id()
        self.db.execute("""
            INSERT INTO memory_candidates(id,owner_id,character_id,subject_actor_id,subject_kind,memory_type,
                topic,content,sensitivity,visibility_scope,permission_version,occurred_at,received_at,confidence,
                importance,explicit_request,signature,base_version,created_by,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (candidate, *scope, subject, claim.subject_kind, claim.memory_type, claim.topic, claim.content,
              claim.sensitivity, VISIBILITY, permission, raw["occurred_at"], raw["received_at"], 0.5, 0.5,
              int(claim.explicit_request), signature, base, creator or self.extractor.name, now_ms()))
        return candidate

    def candidate(self, scope, candidate_id):
        row = self.db.execute("""
            SELECT * FROM memory_candidates WHERE (owner_id,character_id,id)=(?,?,?)
        """, (*scope, candidate_id)).fetchone()
        if row is None:
            raise Rejected("not_found")
        return row

    def topic_suppressed(self, scope, subject, topic):
        return bool(self.db.execute("""
            SELECT 1 FROM memory_items i JOIN memory_tombstones t ON t.memory_id=i.id
            WHERE (i.owner_id,i.character_id,i.subject_actor_id,i.topic)=(?,?,?,?)
        """, (*scope, subject, topic)).fetchone())

    def evidence(self, scope, *, candidate=None, memory=None, version=None, limit=20, after=0):
        table = "candidate_sources" if self.assisted else "memory_extractions"
        if candidate:
            metadata = f"JOIN {table} q ON q.evidence_id=e.id"
            link = "WHERE q.candidate_id=?"
            keys = (candidate,)
        else:
            metadata = f"JOIN {table} q ON q.evidence_id=e.id"
            link = "JOIN memory_source_links r ON r.evidence_id=e.id WHERE r.memory_id=? AND r.version=?"
            keys = (memory, version)
        return [dict(row) for row in self.db.execute(f"""
            SELECT DISTINCT e.id AS evidence_id,e.source_event_id,x.history_seq,x.message_id,x.conversation_id,x.turn_id,
                   x.actor_id,x.subject_actor_id AS source_subject_actor_id,x.occurred_at,x.received_at,
                   e.permission_version,e.visibility_scope,h.kind AS source_kind,
                   q.extractor,q.model,q.rules_version,q.explicit_request,
                   EXISTS (SELECT 1 FROM memory_suppressed_turns s
                           WHERE (s.owner_id,s.character_id,s.operation)=(x.owner_id,x.character_id,x.operation)) AS suppressed
            FROM memory_evidence e JOIN experience_sources x ON x.source_event_id=e.source_event_id
            JOIN conversation_history h ON h.seq=x.history_seq
            {metadata}
            {link} AND (e.owner_id,e.character_id)=(?,?) AND x.history_seq>?
            ORDER BY x.history_seq,e.id LIMIT ?
        """, (*keys, *scope, after, limit))]

    def evidence_page(self, character, candidate, memory, version, after, limit):
        scope, permission = self.access(character)
        if type(limit) is not int or not 1 <= limit <= 20:
            raise Rejected("invalid_request")
        if candidate:
            item = self.candidate(scope, candidate)
            if self.typed and item["topic"].startswith("m2."):
                from .typed_memory import detail
                detail(self, scope, permission, item, candidate=True)
        else:
            item = self.current_item(scope, memory)
            if self.typed and item["topic"].startswith("m2."):
                from .typed_memory import closure
                closure(self, scope, permission, memory, version)
            self.usable_ids(scope, permission, memory=memory, version=version)
        rows = self.evidence(scope, candidate=candidate, memory=memory, version=version,
                             limit=limit+1, after=time_bound(after))
        if self.batch:
            column = "b.candidate_id=?" if candidate else """((b.memory_id,b.version)=(?,?) OR
                b.candidate_id=(SELECT candidate_id FROM memory_reviews WHERE id=(
                    SELECT review_id FROM memory_versions WHERE memory_id=? AND version=?)))"""
            params = (candidate,) if candidate else (memory,version,memory,version)
            extras = self.db.execute(f"""
                SELECT DISTINCT e.id AS evidence_id,e.source_event_id,x.history_seq,x.message_id,x.conversation_id,
                    x.turn_id,x.actor_id,x.subject_actor_id AS source_subject_actor_id,x.occurred_at,x.received_at,
                    e.permission_version,e.visibility_scope,h.kind AS source_kind,'memory_extraction' AS extractor,
                    z.model,'memory_batch_v1' AS rules_version,0 AS explicit_request,0 AS suppressed
                FROM memory_batch_items b JOIN memory_evidence e ON e.id=b.evidence_id
                JOIN memory_batches z ON z.attempt_id=b.batch_id
                JOIN experience_sources x USING(source_event_id) JOIN conversation_history h ON h.seq=x.history_seq
                JOIN conversations c ON c.id=x.conversation_id JOIN conversation_turns q ON q.operation=x.operation
                WHERE b.decision='duplicate' AND {column} AND (e.owner_id,e.character_id)=(?,?)
                  AND x.history_seq>? AND c.state='active' AND q.withdrawn_at IS NULL
                  AND q.context_generation=c.context_generation AND e.permission_version=?
                  AND NOT EXISTS (SELECT 1 FROM memory_suppressed_turns WHERE operation=x.operation)
                ORDER BY x.history_seq LIMIT ?""", (*params,*scope,after or 0,permission,limit+1))
            combined = {r["evidence_id"]: dict(r) for r in [*rows,*extras]}
            rows = sorted(combined.values(), key=lambda r:r["history_seq"])
        if self.assisted:
            for ref in rows[:limit]:
                if ref["permission_version"] == permission and not ref["suppressed"]:
                    result = self.db.execute(f"SELECT quote FROM {self.result_table} WHERE evidence_id=?",
                                             (ref["evidence_id"],)).fetchone()
                    if not result and self.observations:
                        result = self.db.execute("SELECT quote FROM role_observations WHERE evidence_id=?",
                                                 (ref["evidence_id"],)).fetchone()
                    if not result and self.batch and ref["rules_version"] == "memory_batch_v1":
                        result = (self.collect_source(scope, ref["source_event_id"])["content"],)
                    if result:
                        ref["quote"] = result[0]
                        ref.update(self.quote_span(ref["evidence_id"]))
        return {"items": rows[:limit], "next_cursor": rows[limit-1]["history_seq"] if len(rows) > limit else None}

    def quote_span(self, evidence_id):
        if self.full_message:
            row = self.db.execute("SELECT start,end FROM local_discovery_spans WHERE evidence_id=?",
                                  (evidence_id,)).fetchone()
            if row:
                return dict(row)
        return {}

    def usable_ids(self, scope, permission, *, candidate=None, memory=None, version=None):
        # All supporting sources must satisfy the gate, including beyond the
        # bounded audit response.
        sources = self.evidence(scope, candidate=candidate, memory=memory, version=version, limit=-1)
        if not sources or any(src["permission_version"] != permission or src["suppressed"] for src in sources):
            raise Rejected("evidence_unavailable")
        return [src["evidence_id"] for src in sources]

    def inspect(self, character, candidate_id):
        scope, permission = self.access(character)
        candidate = dict(self.candidate(scope, candidate_id))
        sources = self.evidence(scope, candidate=candidate_id)
        current = self.current_for(scope, candidate["subject_actor_id"], candidate["memory_type"], candidate["topic"])
        fact = (self.current_for(scope, candidate["subject_actor_id"], "fact", candidate["topic"])
                if candidate["memory_type"] in {"reflection", "model"} else None)
        blocks = []
        if candidate["sensitivity"] == "restricted":
            blocks.append("sensitive")
        if candidate["subject_actor_id"] is None:
            blocks.append("subject_unresolved")
        if candidate["permission_version"] != permission or self.topic_suppressed(
                scope, candidate["subject_actor_id"], candidate["topic"]):
            blocks.append("evidence_unavailable")
        try:
            self.usable_ids(scope, permission, candidate=candidate_id)
        except Rejected:
            if "evidence_unavailable" not in blocks:
                blocks.append("evidence_unavailable")
        conflicts = []
        if current and not current["forgotten"] and current["content"] != candidate["content"]:
            conflicts.append({"kind": "different_value", "memory_id": current["id"], "version": current["version"]})
        if fact and not fact["forgotten"]:
            conflicts.append({"kind": "inference_vs_fact", "memory_id": fact["id"], "version": fact["version"]})
        alternatives = self.db.execute("""
            SELECT id FROM memory_candidates WHERE (owner_id,character_id,subject_actor_id,memory_type,topic)=(?,?,?,?,?)
              AND status='pending' AND content<>? ORDER BY received_at,id LIMIT 20
        """, (*scope, candidate["subject_actor_id"], candidate["memory_type"], candidate["topic"],
              candidate["content"])).fetchall()
        conflicts.extend({"kind": "pending_disagreement", "candidate_id": row["id"]} for row in alternatives)
        if "evidence_unavailable" in blocks:
            candidate["content"] = None
        if self.assisted and not blocks:
            source = self.db.execute(f"""SELECT evidence_id,quote,proposed_value,qualifiers,rules_version FROM {self.result_table}
                                       WHERE candidate_id=? ORDER BY evidence_id LIMIT 1""", (candidate_id,)).fetchone()
            if source:
                candidate["proposal"] = {**dict(source), "qualifiers": json.loads(source["qualifiers"])}
                evidence_id = candidate["proposal"].pop("evidence_id")
                candidate["proposal"].update(self.quote_span(evidence_id))
                candidate["owner_edited"] = bool(self.db.execute(
                    "SELECT 1 FROM memory_reviews WHERE candidate_id=? AND action='edit' LIMIT 1",
                    (candidate_id,)).fetchone())
                if current and not current["forgotten"] and current["permission_version"] == permission:
                    candidate["current_content"] = current["content"]
        if self.typed and candidate["topic"].startswith("m2.") and not blocks:
            from .typed_memory import detail
            try:
                candidate["typed"] = detail(self, scope, permission, candidate, candidate=True)
            except Rejected:
                blocks.append("evidence_unavailable")
                candidate["content"] = None
                candidate.pop("proposal", None)
                candidate.pop("current_content", None)
        candidate.pop("signature")
        return {**candidate, "blocks": blocks, "conflicts": conflicts, "evidence_refs": sources}

    def queue(self, character, status, after, limit):
        scope, _ = self.access(character)
        if status not in ("pending", "accepted", "rejected") or type(limit) is not int or not 1 <= limit <= 20:
            raise Rejected("invalid_request")
        rows = self.db.execute("""
            SELECT id FROM memory_candidates WHERE (owner_id,character_id)=(?,?) AND status=? AND id>?
            ORDER BY id LIMIT ?
        """, (*scope, status, after or "", limit + 1)).fetchall()
        return {"items": [{key: value for key, value in self.inspect(character, row["id"]).items()
                           if key not in {"evidence_refs", "conflicts", "proposal", "current_content", "typed"}} for row in rows[:limit]],
                "next_cursor": rows[limit-1]["id"] if len(rows) > limit else None}

    def review(self, character, target, request_key, change):
        scope, permission = self.access(character)
        action = change["action"]
        if action not in ("accept", "update", "edit", "reject", "correct", "forget"):
            raise Rejected("invalid_request")
        from .memory_review_authority import review_payload
        proof = review_payload(target, change, digest)
        with self.db:
            if ("typed" in change or "person_impact" in change) and not self.db.in_transaction:
                self.db.execute("BEGIN IMMEDIATE")
                scope, permission = self.access(character)
            return self._review_locked(scope, permission, target, request_key, change, proof)

    def _review_locked(self, scope, permission, target, request_key, change, proof):
        """Caller owns the transaction; preserve the shared domain mutation and receipt."""
        action = change["action"]
        actor, timestamp, review_id = self.owner_actor(), now_ms(), new_id()
        prior = self.db.execute("""
            SELECT request_hash,result FROM memory_reviews WHERE (owner_id,character_id,request_key)=(?,?,?)
        """, (*scope, request_key)).fetchone()
        if prior:
            if prior["request_hash"] != proof:
                raise Rejected("id_conflict")
            return json.loads(prior["result"])
        inherited = None
        if action == "correct" and self.category_policy and "typed" in change:
            # Capture eligibility before typed_memory.publish retires the old receipt.
            from .memory_policy import correction_grant
            inherited = correction_grant(self.db, scope, target)
        if action in {"forget", "correct"}:
            result = self.change_item(scope, permission, target, action, change, review_id, actor, timestamp)
            candidate_id, memory_id = None, target
        else:
            result = self.change_candidate(scope, permission, target, action, change, review_id, actor, timestamp)
            candidate_id, memory_id = target, result.get("memory_id")
        self.db.execute("""
            INSERT INTO memory_reviews(id,owner_id,character_id,request_key,request_hash,candidate_id,memory_id,
                                       action,result,created_by,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
        """, (review_id, *scope, request_key, proof, candidate_id, memory_id, action,
              json.dumps(result, sort_keys=True), actor, timestamp))
        if self.category_policy and action in ("accept", "update", "correct"):
            from .memory_policy import published
            published(self, result["memory_id"], result.get("memory_version", result["version"]), candidate_id, inherited)
        if action == "forget" and self.batch:
            from .memory_restore import protect
            protect(self.db)
        return result

    def change_candidate(self, scope, permission, candidate_id, action, change, review_id, actor, timestamp):
        row = self.candidate(scope, candidate_id)
        version_check(change.get("expected_version"), row["version"])
        if row["status"] != "pending":
            raise Rejected("review_closed")
        if action == "reject":
            self.db.execute("UPDATE memory_candidates SET status='rejected',version=version+1 WHERE id=?", (candidate_id,))
            return {"candidate_id": candidate_id, "version": row["version"] + 1, "status": "rejected"}
        if row["sensitivity"] != "ordinary":
            raise Rejected("sensitive")
        if row["permission_version"] != permission:
            raise Rejected("evidence_unavailable")
        evidence = self.usable_ids(scope, permission, candidate=candidate_id)
        if self.typed and row["topic"].startswith("m2.") and self.db.execute(
                "SELECT 1 FROM memory_candidate_details WHERE candidate_id=?", (candidate_id,)).fetchone():
            from .typed_memory import publish
            if action not in ("accept", "update"):
                raise Rejected("invalid_request")
            return publish(self, scope, permission, row, change, review_id, actor, timestamp)
        if "typed" in change:
            raise Rejected("invalid_request")
        if action == "edit":
            return self.edit_candidate(scope, row, change)
        if row["subject_actor_id"] is None:
            raise Rejected("subject_unresolved")
        current = self.current_for(scope, row["subject_actor_id"], row["memory_type"], row["topic"])
        if self.topic_suppressed(scope, row["subject_actor_id"], row["topic"]):
            raise Rejected("evidence_unavailable")
        if (current["version"] if current else 0) != row["base_version"]:
            raise Rejected("version_conflict")
        if current and current["permission_version"] != permission:
            raise Rejected("evidence_unavailable")
        same_content = current and current["content"] == row["content"]
        additional_sources = same_content and shared_topic(row["topic"])
        if same_content and not additional_sources:
            memory_id, version = current["id"], current["version"]
        else:
            if additional_sources:
                # A subsequent completed experience needs a new, explicitly approved
                # version. Frozen source links of the older MemoryVersion stay intact.
                previous = self.usable_ids(scope, permission, memory=current["id"], version=current["version"])
                evidence = list(dict.fromkeys([*previous, *evidence]))
            elif (current is not None) != (action == "update"):
                raise Rejected("memory_conflict")
            if current and current["change_reason"] == "user_correction" and row["occurred_at"] <= current["created_at"]:
                raise Rejected("version_conflict")
            valid_from = time_bound(change.get("valid_from", row["occurred_at"]))
            valid_until = change.get("valid_until")
            if additional_sources:
                valid_from = timestamp
                if current["valid_until"] is not None and current["valid_until"] <= timestamp:
                    raise Rejected("evidence_unavailable")
                if "valid_until" not in change:
                    valid_until = current["valid_until"]
            if valid_from > timestamp or (current and (valid_from < current["valid_from"]
                    or valid_from == current["valid_from"] and not additional_sources)):
                raise Rejected("invalid_request")
            if valid_until is not None and time_bound(valid_until) <= valid_from:
                raise Rejected("invalid_request")
            memory_id = current["id"] if current else new_id()
            version = current["version"] + 1 if current else 1
            if current:
                self.supersede(scope, memory_id, current, valid_from, timestamp)
            else:
                self.db.execute("INSERT INTO memory_items VALUES (?,?,?,?,?,?,?)",
                                (memory_id, *scope, row["subject_actor_id"], row["memory_type"], row["topic"], VISIBILITY))
            self.write_version(scope, memory_id, version, row, permission, valid_from, valid_until, actor, timestamp,
                               review_id, "temporal_update" if current else "accepted", evidence)
        self.db.execute("UPDATE memory_candidates SET status='accepted',version=version+1,memory_id=? WHERE id=?",
                        (memory_id, candidate_id))
        return {"candidate_id": candidate_id, "version": row["version"] + 1, "status": "accepted",
                "memory_id": memory_id, "memory_version": version}

    def edit_candidate(self, scope, row, change):
        content = change.get("content", row["content"])
        from_local = self.full_message and self.db.execute("""
            SELECT 1 FROM continuous_results JOIN local_discovery_spans USING(evidence_id)
            WHERE candidate_id=? LIMIT 1""", (row["id"],)).fetchone() is not None
        if not self.can_edit(row, content, assisted=row["created_by"] == "memory_extraction", local=from_local):
            raise Rejected("proposal_unverified")
        subject = change.get("subject_actor_id", row["subject_actor_id"])
        if subject is None:
            raise Rejected("subject_unresolved")
        if row["subject_actor_id"] is not None and subject != row["subject_actor_id"]:
            raise Rejected("subject_unresolved")
        self.ensure_subject(scope, subject, row["subject_kind"])
        if row["topic"].startswith("relationship.external.") and row["topic"].rsplit(".", 1)[-1] != subject:
            raise Rejected("subject_unresolved")
        base = row["base_version"]
        if row["subject_actor_id"] is None:
            current = self.current_for(scope, subject, row["memory_type"], row["topic"])
            if self.topic_suppressed(scope, subject, row["topic"]):
                raise Rejected("evidence_unavailable")
            base = current["version"] if current else 0
        self.db.execute("""
            UPDATE memory_candidates SET content=?,subject_actor_id=?,version=version+1,base_version=? WHERE id=?
        """, (content, subject, base, row["id"]))
        return {"candidate_id": row["id"], "status": "pending", "version": row["version"] + 1}

    @staticmethod
    def can_edit(row, content, *, assisted, local=False):
        if row["topic"].startswith("observation."):
            from .role_observation import eligible
            return eligible(row["topic"], content)
        if local and assisted:
            from . import named_event
            from .legacy_reply import PROGRESS_TOPIC
            from .full_message_claim import editable, eligible_source
            if row["memory_type"] == "summary" and eligible_source(content):
                if row["topic"].startswith(PROGRESS_TOPIC + "."):
                    from . import progress_event
                    entry = progress_event.parse(content)
                    if not entry or not row["topic"].startswith(entry.prefix):
                        return False
                    if entry.cue:
                        before = progress_event.parse(row["content"])
                        return bool(before and before.cue == entry.cue)
                    return True
                event = named_event.parse(content)
                return bool(event and event.topic == row["topic"] and event.content == content)
            return row["memory_type"] == "fact" and editable(row["topic"], content)
        if assisted:
            from .assisted_claim import editable
            return row["memory_type"] == "fact" and editable(row["topic"], content)
        return allowed_edit(row["memory_type"], row["topic"], content)

    def assisted_version(self, memory, version):
        return self.assisted and self.db.execute(
            "SELECT 1 FROM assisted_versions WHERE memory_id=? AND version=?", (memory, version)
        ).fetchone() is not None

    def current_item(self, scope, memory_id):
        row = self.db.execute("""
            SELECT i.id,i.subject_actor_id,i.memory_type,i.topic,v.*,
                   EXISTS (SELECT 1 FROM memory_tombstones t WHERE t.memory_id=i.id) AS forgotten
            FROM memory_items i JOIN memory_versions v ON v.memory_id=i.id AND v.status='active'
            WHERE (i.owner_id,i.character_id,i.id)=(?,?,?)
        """, (*scope, memory_id)).fetchone()
        if row is None:
            raise Rejected("not_found")
        return row

    def change_item(self, scope, permission, memory_id, action, change, review_id, actor, timestamp):
        row = self.current_item(scope, memory_id)
        version_check(change.get("expected_version"), row["version"])
        if row["forgotten"] or (action == "correct" and self.topic_suppressed(scope, row["subject_actor_id"], row["topic"])):
            raise Rejected("evidence_unavailable")
        if action == "forget":
            if "person_impact" in change:
                from .typed_memory import forget_related
                forget_related(self, scope, permission, row, change["person_impact"])
            if self.typed and row["topic"].startswith("m2."):
                from .typed_memory import revoke
                revoke(self.db, scope, memory_id, row["version"])
            self.forget(scope, memory_id, review_id, timestamp)
            return {"memory_id": memory_id, "version": row["version"], "status": "suppressed_local"}
        if row["permission_version"] != permission:
            raise Rejected("evidence_unavailable")
        evidence = self.usable_ids(scope, permission, memory=memory_id, version=row["version"])
        if self.typed and row["topic"].startswith("m2."):
            from .typed_memory import publish
            return publish(self, scope, permission, row, change, review_id, actor, timestamp)
        if "typed" in change:
            raise Rejected("invalid_request")
        content = change.get("content")
        from_local = self.full_message and self.db.execute("""
            SELECT 1 FROM memory_source_links JOIN local_discovery_spans USING(evidence_id)
            WHERE memory_id=? AND version=? LIMIT 1""", (memory_id, row["version"])).fetchone() is not None
        if not self.can_edit(row, content, assisted=self.assisted_version(memory_id, row["version"]), local=from_local):
            raise Rejected("proposal_unverified")
        if row["valid_until"] is not None and row["valid_until"] <= timestamp:
            raise Rejected("evidence_unavailable")
        self.supersede(scope, memory_id, row, timestamp, timestamp)
        self.write_version(scope, memory_id, row["version"] + 1, {**dict(row), "content": content},
                           permission, timestamp, row["valid_until"], actor, timestamp, review_id,
                           "user_correction", evidence)
        return {"memory_id": memory_id, "version": row["version"] + 1, "status": "active"}

    def supersede(self, scope, memory_id, current, cutoff, timestamp):
        end = min(cutoff, current["valid_until"]) if current["valid_until"] is not None else cutoff
        self.db.execute("UPDATE memory_versions SET status='historical',valid_until=? WHERE memory_id=? AND version=?",
                        (end, memory_id, current["version"]))
        self.db.execute("""
            INSERT INTO memory_invalidations(owner_id,character_id,memory_id,version,reason,created_at)
            VALUES (?,?,?,?,'superseded',?)
        """, (*scope, memory_id, current["version"], timestamp))

    def write_version(self, scope, memory_id, version, row, permission, valid_from, valid_until,
                      actor, timestamp, review_id, reason, evidence):
        self.db.execute("""
            INSERT INTO memory_versions VALUES (?,?,?,?,?,'ordinary',?,?,?,?,?,?,?,'active',?,?,?,?)
        """, (*scope, memory_id, version, row["content"], permission, row["occurred_at"], row["received_at"],
              valid_from, valid_until, row["confidence"], row["importance"], reason, review_id, actor, timestamp))
        if self.assisted and (row["created_by"] == "memory_extraction"
                or self.assisted_version(memory_id, version - 1)):
            self.db.execute("INSERT INTO assisted_versions VALUES (?,?,?,?)", (*scope, memory_id, version))
        self.db.executemany("INSERT INTO memory_source_links VALUES (?,?,?,?,?)",
                            [(*scope, memory_id, version, eid) for eid in evidence])

    def forget(self, scope, memory_id, review_id, timestamp):
        marker = self.db.execute("""
            INSERT INTO memory_tombstones(owner_id,character_id,memory_id,review_id,created_at)
            VALUES (?,?,?,?,?)
        """, (*scope, memory_id, review_id, timestamp)).lastrowid
        if self.batch:
            # A batch evidence row can belong to several unrelated facts.
            # Never propagate a tombstone along those shared edges.
            self.db.execute("UPDATE assisted_recall SET enabled=0 WHERE memory_id=?", (memory_id,))
        self.suppress_legacy_sources(memory_id, marker)
        self.invalidate_forgotten(scope, memory_id, timestamp)

    def suppress_legacy_sources(self, memory_id, marker):
        independent = """AND NOT EXISTS (SELECT 1 FROM memory_batch_items b
            WHERE b.evidence_id=l.evidence_id)""" if self.batch else ""
        # Keep the evidence and raw conversation. Suppress cited turns for new projections.
        self.db.execute(f"""
            INSERT INTO memory_suppressed_sources
            SELECT DISTINCT owner_id,character_id,evidence_id,? FROM memory_source_links l WHERE memory_id=? {independent}
            ON CONFLICT DO NOTHING
        """, (marker, memory_id))
        table = "candidate_sources" if self.assisted else "memory_extractions"
        self.db.execute(f"""
            INSERT INTO memory_suppressed_sources
            SELECT x.owner_id,x.character_id,x.evidence_id,? FROM memory_items i
            JOIN memory_candidates c ON (c.owner_id,c.character_id,c.subject_actor_id,c.topic)=
                                        (i.owner_id,i.character_id,i.subject_actor_id,i.topic)
            JOIN {table} x ON x.candidate_id=c.id WHERE i.id=? {independent.replace("l.", "x.")}
            ON CONFLICT DO NOTHING
        """, (marker, memory_id))

    def invalidate_forgotten(self, scope, memory_id, timestamp):
        self.db.execute("""
            INSERT INTO memory_invalidations(owner_id,character_id,memory_id,version,reason,created_at)
            SELECT owner_id,character_id,memory_id,version,'forgotten',? FROM memory_versions WHERE memory_id=?
        """, (timestamp, memory_id))
        self.db.execute("""
            INSERT INTO memory_invalidations(owner_id,character_id,memory_id,version,reason,created_at)
            SELECT DISTINCT l.owner_id,l.character_id,l.memory_id,l.version,'source_suppressed',?
            FROM memory_source_links l JOIN memory_evidence e ON e.id=l.evidence_id
            JOIN experience_sources x ON x.source_event_id=e.source_event_id
            JOIN memory_suppressed_turns s ON (s.owner_id,s.character_id,s.operation)=(x.owner_id,x.character_id,x.operation)
            WHERE (l.owner_id,l.character_id)=(?,?) AND l.memory_id<>?
        """, (timestamp, *scope, memory_id))

    def audit(self, character, target, after, limit):
        scope, _ = self.access(character)
        if type(limit) is not int or not 1 <= limit <= 20:
            raise Rejected("invalid_request")
        rows = self.db.execute("""
            SELECT seq,id,candidate_id,memory_id,action,result,created_by,created_at FROM memory_reviews
            WHERE (owner_id,character_id)=(?,?) AND seq>?
              AND (? IS NULL OR candidate_id=? OR memory_id=?) ORDER BY seq LIMIT ?
        """, (*scope, time_bound(after or 0), target, target, target, limit + 1)).fetchall()
        return {"items": [{**dict(row), "result": json.loads(row["result"])} for row in rows[:limit]],
                "next_cursor": rows[limit-1]["seq"] if len(rows) > limit else None}

    def suppression_epoch(self, scope):
        return self.db.execute("""
            SELECT coalesce(max(seq),0) FROM memory_tombstones WHERE (owner_id,character_id)=(?,?)
        """, scope).fetchone()[0]
