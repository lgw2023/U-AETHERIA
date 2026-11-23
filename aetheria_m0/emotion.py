"""Character-only short-lived affect and read-time temporal projection."""
from .identity import Rejected, new_id, now_ms
from .memory import VISIBILITY, time_bound
from .social_evidence import expected_version
from .social_signals import LocalSocialAdapter, emotion_proposal

KEY = "(owner_id,character_id,subject_actor_id)=(?,?,?)"
UNKNOWN = {"state": "unknown", "precision": "unknown"}


class Emotion:
    def __init__(self, evidence, *, adapter=None, clock=now_ms, policies=None):
        self.evidence, self.clock = evidence, clock
        self.db = evidence.db
        self.adapter = adapter if adapter is not None else LocalSocialAdapter()
        self.policies = {} if policies is None else dict(policies)

    def access(self, character):
        scope, permission = self.evidence.memory.access(character)
        profile = self.evidence.memory.identity.get(character)
        return (*scope, profile["actor_id"]), permission

    def head(self, key):
        return self.db.execute(f"SELECT coalesce(max(version),0) FROM emotion_state_versions WHERE {KEY}",
                               key).fetchone()[0]

    def evaluate(self, character, subject, memory_id, memory_version, permission, expected, policy, ttl_ms):
        if (not isinstance(policy, str) or not 1 <= len(policy) <= 64 or policy not in self.policies
                or type(ttl_ms) is not int or not 1 <= ttl_ms <= 3_600_000):
            raise Rejected("invalid_request")
        key, actual = self.access(character)
        if subject != key[2]:
            raise Rejected("subject_unresolved")
        if type(permission) is not int or actual != permission:
            raise Rejected("evidence_unavailable")
        expected_version(expected, self.head(key))
        memory = self.evidence.projection.approved(key[:2], permission, subject, memory_id,
                                                  time_bound(memory_version), timestamp=self.clock())
        proposed = self.adapter.emotion(dict(memory))
        if proposed is None:
            return {"candidate_id":None, "status":"no_signal"}
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            key, actual = self.access(character)
            if actual != permission:
                raise Rejected("evidence_unavailable")
            expected_version(expected, self.head(key))
            now = self.clock()
            memory, refs = self.evidence.select(key[:2], permission, subject, memory_id, memory_version, now)
            if proposed != emotion_proposal(memory):
                raise Rejected("proposal_unverified")
            if not refs:
                return {"candidate_id":None, "status":"insufficient_evidence"}
            ref = max(refs, key=lambda r: (r["occurred_at"], r["history_seq"]))
            prior = self.db.execute("""
                SELECT c.id,s.memory_id,s.memory_version,c.policy,o.observed_at,o.valid_until
                FROM emotion_observations o JOIN emotion_candidates c ON c.observation_id=o.id
                JOIN social_evidence_sets s ON s.id=o.evidence_set_id
                WHERE (o.owner_id,o.character_id,o.source_event_id)=(?,?,?)
            """, (*key[:2], ref["source_event_id"])).fetchone()
            if prior:
                if (prior["memory_id"], prior["memory_version"], prior["policy"], prior["valid_until"]-prior["observed_at"]) != (
                    memory_id, memory_version, policy, ttl_ms
                ):
                    raise Rejected("id_conflict")
                return {"candidate_id":prior["id"], "status":self.inspect(character, prior["id"])["status"]}
            observed, received = ref["occurred_at"], ref["received_at"]
            until = observed + ttl_ms
            if now >= until:
                return {"candidate_id":None, "status":"expired"}
            latest = self.latest(key, expected)
            if latest and (observed, received, ref["history_seq"]) <= self.observation_order(latest):
                raise Rejected("version_conflict")
            self.db.execute("INSERT OR IGNORE INTO emotion_states VALUES (?,?,?)", key)
            evidence_set = self.evidence.save(key[:2], "emotion", memory, [ref], now)
            observation, candidate = new_id(), new_id()
            self.db.execute("""
                INSERT INTO emotion_observations(id,owner_id,character_id,subject_actor_id,source_event_id,
                    evidence_set_id,observed_at,received_at,valid_until) VALUES (?,?,?,?,?,?,?,?,?)
            """, (observation, *key, ref["source_event_id"], evidence_set, observed, received, until))
            self.db.execute("""
                INSERT INTO emotion_candidates VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'pending',?)
            """, (candidate, *key, observation, expected, proposed.signal, proposed.reason, policy,
                  self.adapter.name, self.adapter.model, self.adapter.rules_version, now))
            return {"candidate_id":candidate, "status":"pending"}

    def candidate(self, scope, candidate):
        row = self.db.execute("""
            SELECT c.*,o.evidence_set_id,o.observed_at,o.received_at,o.valid_until,s.permission_version,x.history_seq
            FROM emotion_candidates c JOIN emotion_observations o ON o.id=c.observation_id
            JOIN social_evidence_sets s ON s.id=o.evidence_set_id
            JOIN experience_sources x ON x.source_event_id=o.source_event_id
            WHERE (c.owner_id,c.character_id,c.id)=(?,?,?)
        """, (*scope, candidate)).fetchone()
        if not row:
            raise Rejected("not_found")
        return dict(row)

    def latest(self, key, version):
        row = self.db.execute(f"SELECT candidate_id FROM emotion_state_versions WHERE {KEY} AND version=?",
                              (*key, version)).fetchone()
        return self.candidate(key[:2], row["candidate_id"]) if row else None

    @staticmethod
    def observation_order(row):
        return row["observed_at"], row["received_at"], row["history_seq"]

    def invalidations(self, row, permission, now):
        reasons = [item[0] for item in self.db.execute("""
            SELECT reason FROM emotion_invalidations WHERE candidate_id=? ORDER BY reason
        """, (row["id"],))]
        if not reasons and not self.evidence.live(row["evidence_set_id"], permission, now):
            reasons.append("evidence_unavailable")
        return reasons

    def inspect(self, character, candidate):
        key, permission = self.access(character)
        row = self.candidate(key[:2], candidate)
        now = self.clock()
        invalid = self.invalidations(row, permission, now)
        status = row["status"]
        if status == "pending":
            if invalid:
                status = "invalid"
            elif row["base_version"] != self.head(key):
                status = "stale"
            elif now >= row["valid_until"]:
                status = "expired"
        return {**row, "scope_id":VISIBILITY, "status":status, "invalidations":invalid,
                "signal":row["signal"] if not invalid else None, "reason":row["reason"] if not invalid else None,
                "evidence_refs":self.evidence.rows(row["evidence_set_id"]) if not invalid else []}

    def review(self, character, request_key, change):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            key, permission = self.access(character)
            prior = self.evidence.replay("emotion_reviews", key[:2], request_key, change)
            if prior is not None:
                return prior
            row = self.candidate(key[:2], change["candidate_id"])
            if row["status"] != "pending":
                raise Rejected("review_closed")
            head, now = self.head(key), self.clock()
            expected_version(change["expected_version"], head)
            action = change["action"]
            if action == "accept":
                if row["policy"] not in self.policies:
                    raise Rejected("invalid_request")
                expected_version(row["base_version"], head)
                if self.invalidations(row, permission, now):
                    raise Rejected("evidence_unavailable")
                if now >= row["valid_until"]:
                    raise Rejected("expired")
                self.db.execute("INSERT INTO emotion_state_versions VALUES (?,?,?,?,?,?,?)",
                                (*key, head+1, head or None, row["id"], now))
                head += 1
            self.db.execute("UPDATE emotion_candidates SET status=? WHERE id=?",
                            ("accepted" if action=="accept" else "rejected", row["id"]))
            result = {"version":head, "candidate_id":row["id"], "action":action}
            self.evidence.review("emotion_reviews", key[:2], request_key, change, result, now)
            return result

    def project(self, character, subject=None):
        key, permission = self.access(character)
        if subject is not None and subject != key[2]:
            raise Rejected("subject_unresolved")
        now, version = self.clock(), self.head(key)
        result = {"character_id":character, "subject_actor_id":key[2], "scope_id":VISIBILITY,
                  "version":version, "permission_version":permission, "evidence_refs":[],
                  "observed_at":None, "updated_at":None, "valid_until":None, "validity":"unknown", **UNKNOWN}
        row = self.latest(key, version)
        if row is None:
            return result
        updated = self.db.execute(f"SELECT updated_at FROM emotion_state_versions WHERE {KEY} AND version=?",
                                  (*key, version)).fetchone()[0]
        result.update(observed_at=row["observed_at"], updated_at=updated, valid_until=row["valid_until"])
        if self.invalidations(row, permission, now):
            return {**result, "validity":"invalid"}
        effective_now = max(now, updated)
        if effective_now >= row["valid_until"]:
            return {**result, "validity":"expired"}
        policy = self.policies.get(row["policy"])
        if policy is None:
            return result
        elapsed, duration = effective_now - row["observed_at"], row["valid_until"] - row["observed_at"]
        return {**result, **policy.project(row["signal"], elapsed, duration), "validity":"current",
                "candidate_id":row["id"], "policy":row["policy"],
                "evidence_refs":self.evidence.rows(row["evidence_set_id"])}

    def audit(self, character, after, limit):
        key, _ = self.access(character)
        return self.evidence.audit("emotion_reviews", key[:2], after, limit)
