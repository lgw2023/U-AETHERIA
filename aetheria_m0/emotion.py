"""Character-only short-lived affect and read-time temporal projection."""
from .identity import Rejected, new_id, now_ms
from .memory import VISIBILITY, time_bound
from .social_evidence import expected_version, write_transaction
from .social_signals import DAILY_POLICY, DAILY_TTL, HoldWindow, DailySocialAdapter, emotion_proposal

KEY = "(owner_id,character_id,subject_actor_id)=(?,?,?)"
UNKNOWN = {"state": "unknown", "precision": "unknown"}


class Emotion:
    """Legacy evidence reviews only. Natural chat uses layers and guidance below."""
    def __init__(self, evidence, *, adapter=None, clock=now_ms, policies=None):
        self.evidence, self.clock = evidence, clock
        self.db = evidence.db
        self.adapter = adapter if adapter is not None else DailySocialAdapter()
        self.policies = {DAILY_POLICY: HoldWindow(), **(policies or {})}

    def access(self, character):
        scope, permission = self.evidence.memory.access(character)
        profile = self.evidence.memory.identity.get(character)
        return (*scope, profile["actor_id"]), permission

    def head(self, key):
        return self.db.execute(f"SELECT coalesce(max(version),0) FROM emotion_state_versions WHERE {KEY}",
                               key).fetchone()[0]

    def evaluate(self, character, subject, memory_id, memory_version, permission, expected, policy, ttl_ms):
        if getattr(self, "natural_chat", False):
            return {"candidate_id": None, "status": "no_signal"}
        if (not isinstance(policy, str) or not 1 <= len(policy) <= 64 or policy not in self.policies
                or (policy == DAILY_POLICY and ttl_ms != DAILY_TTL)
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
        with write_transaction(self.db):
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
            if self.stopped(key, observed):
                return {"candidate_id":None, "status":"stopped"}
            if self.expired(key, policy, until, now):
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
        return self.candidate(key[:2], row["candidate_id"]) if row and row["candidate_id"] else None

    @staticmethod
    def observation_order(row):
        return row["observed_at"], row["received_at"], row["history_seq"]

    def expired(self, key, policy, until, now, *, read_only=False):
        if policy != DAILY_POLICY:
            return now >= until
        floor = self.db.execute("""
            SELECT expired_through FROM emotion_expiry_floor WHERE owner_id=? AND character_id=?
        """, key[:2]).fetchone()
        if floor and until <= floor[0]:
            return True
        if now < until:
            return False
        if read_only:
            return True
        with write_transaction(self.db):
            self.db.execute("""INSERT INTO emotion_expiry_floor VALUES (?,?,?)
                ON CONFLICT(owner_id,character_id) DO UPDATE SET
                expired_through=max(excluded.expired_through,expired_through)""", (*key[:2], now))
        return True

    def stopped(self, key, observed):
        return self.db.execute(f"""SELECT 1 FROM emotion_state_versions WHERE {KEY}
            AND candidate_id IS NULL AND updated_at>=? LIMIT 1""", (*key, observed)).fetchone() is not None

    def invalidations(self, row, permission, now):
        reasons = [item[0] for item in self.db.execute("""
            SELECT reason FROM emotion_invalidations WHERE candidate_id=? ORDER BY reason
        """, (row["id"],))]
        if self.stopped((row["owner_id"], row["character_id"], row["subject_actor_id"]), row["observed_at"]):
            reasons.append("stopped")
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
            elif self.expired(key, row["policy"], row["valid_until"], now):
                status = "expired"
        return {**row, "scope_id":VISIBILITY, "status":status, "invalidations":invalid,
                "signal":row["signal"] if not invalid else None, "reason":row["reason"] if not invalid else None,
                "evidence_refs":self.evidence.rows(row["evidence_set_id"]) if not invalid else []}

    def review(self, character, request_key, change):
        if change["action"] == "accept":
            key, _ = self.access(character)
            candidate = self.candidate(key[:2], change["candidate_id"])
            self.expired(key, candidate["policy"], candidate["valid_until"], self.clock())
        with write_transaction(self.db):
            key, permission = self.access(character)
            prior = self.evidence.replay("emotion_reviews", key[:2], request_key, change)
            if prior is not None:
                return prior
            if change["action"] == "stop":
                version, now = self.head(key), self.clock()
                expected_version(change["expected_version"], version)
                row = self.latest(key, version)
                if not row:
                    raise Rejected("not_found")
                self.db.execute("INSERT INTO emotion_state_versions VALUES (?,?,?,?,?,NULL,?)",
                                (*key, version+1, version, max(now, row["observed_at"])))
                result = {"version":version+1, "candidate_id":None, "action":"stop"}
                self.evidence.review("emotion_reviews", key[:2], request_key, change, result, now)
                return result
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
                if self.expired(key, row["policy"], row["valid_until"], now):
                    raise Rejected("expired")
                self.db.execute("INSERT INTO emotion_state_versions VALUES (?,?,?,?,?,?,?)",
                                (*key, head+1, head or None, row["id"], now))
                head += 1
            self.db.execute("UPDATE emotion_candidates SET status=? WHERE id=?",
                            ("accepted" if action=="accept" else "rejected", row["id"]))
            result = {"version":head, "candidate_id":row["id"], "action":action}
            self.evidence.review("emotion_reviews", key[:2], request_key, change, result, now)
            return result

    def project(self, character, subject=None, *, read_only=False):
        key, permission = self.access(character)
        if subject is not None and subject != key[2]:
            raise Rejected("subject_unresolved")
        now, version = self.clock(), self.head(key)
        result = {"character_id":character, "subject_actor_id":key[2], "scope_id":VISIBILITY,
                  "version":version, "permission_version":permission, "evidence_refs":[],
                  "observed_at":None, "updated_at":None, "valid_until":None, "validity":"unknown", **UNKNOWN}
        row = self.latest(key, version)
        if row is None:
            return {**result, "validity":"stopped" if version else "unknown"}
        updated = self.db.execute(f"SELECT updated_at FROM emotion_state_versions WHERE {KEY} AND version=?",
                                  (*key, version)).fetchone()[0]
        result.update(observed_at=row["observed_at"], updated_at=updated, valid_until=row["valid_until"])
        if self.invalidations(row, permission, now):
            return {**result, "validity":"invalid"}
        effective_now = max(now, updated)
        if self.expired(key, row["policy"], row["valid_until"], effective_now, read_only=read_only):
            return {**result, "validity":"expired"}
        if read_only:
            # Shadow reads must neither advance the daily expiry ledger nor
            # extend a shorter source lifetime. Recheck the exact version.
            if now < max(updated, row["observed_at"], row["received_at"]):
                return {**result, "validity": "unknown"}
            source = self.db.execute("""
                SELECT v.valid_until FROM social_evidence_sets s JOIN memory_versions v
                  ON (v.owner_id,v.character_id,v.memory_id,v.version)=
                     (s.owner_id,s.character_id,s.memory_id,s.memory_version)
                WHERE s.id=? AND s.purpose='emotion'
                  AND NOT EXISTS (
                      SELECT 1 FROM social_evidence_links l
                      JOIN experience_sources x USING(source_event_id)
                      JOIN conversations c ON c.id=x.conversation_id
                      WHERE l.evidence_set_id=s.id AND c.state<>'active')
            """, (row["evidence_set_id"],)).fetchone()
            if not source:
                return {**result, "validity": "invalid"}
            if source[0] is not None:
                result["valid_until"] = min(source[0], row["valid_until"])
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


def layers(observations, now):
    """Compute from event time, never from worker completion or a new read."""
    moment = echo = None
    for item in observations:
        start = item["at"]
        age = now - start
        if age < 0:
            continue
        signal = item.get("signals", {})
        if moment is None:
            decay = 2 ** (-age / 1_800_000) if age < 7_200_000 else 0
            moment = dict(valence=signal.get("valence", 0) * decay,
                          arousal=signal.get("arousal", 0) * decay,
                          confidence=signal.get("confidence", 1) * decay,
                          mood=item["mood"], source=item["source"])
        event = signal.get("event")
        if event == "closed" or item["mood"] == "joy" and event in (None, "none"):
            break
        if event in ("open", "turn") and signal.get("quote") and signal["confidence"] >= .6:
            expires = start + 3 * 86_400_000
            if now < expires:
                echo = dict(expires=expires, weight=signal["confidence"] * 2 ** (-age / 86_400_000),
                            valence=signal["valence"], source=item["source"])
            break
        if signal and abs(signal["valence"]) >= .35 and signal["confidence"] >= .6:
            break
    return moment, echo


def guidance(observations, now, opening, *, turn=None):
    from .evolution_contract import MOODS
    moment, echo = layers(observations, now)
    if moment and moment["confidence"] >= .12:
        mood = MOODS[moment["mood"]]
        if moment["valence"] < -.25:
            mood = "温柔共情"
        elif moment["valence"] > .25:
            mood = "轻松愉快"
        if mood:
            strength = "稍带" if moment["confidence"] <= .5 else "自然流露"
            yield strength + mood + ("，放慢节奏" if moment["arousal"] > .65 else "")
    if echo and (opening or turn in (1, 2)):
        tone = "轻快" if echo["valence"] > 0 else "温和"
        yield ("略微" if echo["weight"] < .4 else "") + tone + (
            "开场" if opening else "回应") + "，以本轮为准，不假定今天的情绪，不主动重提旧事"
