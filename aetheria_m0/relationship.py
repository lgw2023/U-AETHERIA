"""Core relationship authority, scoped event history and read-only projection."""
from .identity import Rejected, new_id, now_ms
from .memory import VISIBILITY, time_bound
from .social_evidence import expected_version, write_transaction
from .social_signals import DailySocialAdapter, relationship_proposal

KEY = "(owner_id,character_id,subject_actor_id,scope_id)=(?,?,?,?)"


class Relationship:
    """Legacy evidence reviews only. Natural chat uses profile and guidance below."""
    def __init__(self, evidence, conversations, *, adapter=None, clock=now_ms):
        self.evidence, self.conversations, self.clock = evidence, conversations, clock
        self.db = evidence.db
        self.adapter = adapter if adapter is not None else DailySocialAdapter()

    def access(self, character, subject, scope_id):
        scope, permission = self.evidence.memory.access(character)
        conversation = None
        if scope_id != VISIBILITY:
            conversation = self.conversations.scope(character, scope_id)
            if not self.conversations.active(conversation):
                raise Rejected("archived")
        if subject != self.evidence.memory.owner_actor():
            self.evidence.memory.ensure_subject(scope, subject, "external")
        return (*scope, subject, scope_id), permission

    def dimension(self, dimension):
        if not isinstance(dimension, str) or not self.db.execute(
            "SELECT 1 FROM relationship_dimensions WHERE id=?", (dimension,)
        ).fetchone():
            raise Rejected("invalid_request")

    def head(self, key):
        return self.db.execute(f"SELECT coalesce(max(version),0) FROM relationship_versions WHERE {KEY}",
                               key).fetchone()[0]

    def evaluate(self, character, subject, scope_id, dimension, memory_id, memory_version, permission, expected):
        if getattr(self, "natural_chat", False):
            return {"candidate_id": None, "status": "no_signal"}
        self.dimension(dimension)
        key, actual = self.access(character, subject, scope_id)
        if type(permission) is not int or permission != actual:
            raise Rejected("evidence_unavailable")
        expected_version(expected, self.head(key))
        memory = self.evidence.projection.approved(key[:2], permission, subject, memory_id,
                                                  time_bound(memory_version), timestamp=self.clock())
        proposal = self.adapter.relationship(dict(memory), dimension)
        if proposal is None:
            return {"candidate_id":None, "status":"no_signal"}
        with write_transaction(self.db):
            key, actual = self.access(character, subject, scope_id)
            if permission != actual:
                raise Rejected("evidence_unavailable")
            head = self.head(key)
            expected_version(expected, head)
            now = self.clock()
            memory, refs = self.evidence.select(key[:2], permission, subject, memory_id, memory_version, now,
                                               None if scope_id == VISIBILITY else scope_id)
            if proposal != relationship_proposal(memory, dimension):
                raise Rejected("proposal_unverified")
            prior = self.db.execute("""
                SELECT c.id,c.status FROM relationship_candidates c JOIN social_evidence_sets s ON s.id=c.evidence_set_id
                WHERE (c.owner_id,c.character_id,c.subject_actor_id,c.scope_id,c.dimension,s.memory_id,s.memory_version)=(?,?,?,?,?,?,?)
                  AND (c.status<>'pending' OR c.base_version=?) ORDER BY c.created_at DESC,c.id LIMIT 1
            """, (*key, dimension, memory_id, memory_version, head)).fetchone()
            if prior:
                return {"candidate_id": prior["id"], "status": self.inspect(character, prior["id"])["status"]}
            used = {row[0] for row in self.db.execute(f"""
                SELECT source_event_id FROM relationship_consumption WHERE {KEY} AND dimension=?
            """, (*key, dimension))}
            selected = [ref for ref in refs if ref["source_event_id"] not in used][:2]
            if len(selected) < 2:
                return {"candidate_id": None, "status": "insufficient_evidence"}
            self.db.execute("INSERT OR IGNORE INTO relationship_scopes VALUES (?,?,?,?)",
                            (*key[:2], scope_id, None if scope_id == VISIBILITY else scope_id))
            self.db.execute("INSERT OR IGNORE INTO relationships VALUES (?,?,?,?)", key)
            evidence_set = self.evidence.save(key[:2], "relationship", memory, selected, now)
            candidate = new_id()
            self.db.execute("""
                INSERT INTO relationship_candidates(id,owner_id,character_id,subject_actor_id,scope_id,dimension,
                    base_version,evidence_set_id,suggestion,reason,extractor,model,rules_version,status,created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'pending',?)
            """, (candidate, *key, dimension, head, evidence_set, proposal.signal, proposal.reason,
                  self.adapter.name, self.adapter.model, self.adapter.rules_version, now))
            return {"candidate_id": candidate, "status": "pending"}

    def candidate(self, scope, candidate):
        row = self.db.execute("""
            SELECT c.*,s.permission_version,v.valid_from,v.valid_until
            FROM relationship_candidates c JOIN social_evidence_sets s ON s.id=c.evidence_set_id
            JOIN memory_versions v ON (v.owner_id,v.character_id,v.memory_id,v.version)=
                                      (s.owner_id,s.character_id,s.memory_id,s.memory_version)
            WHERE (c.owner_id,c.character_id,c.id)=(?,?,?)
        """, (*scope, candidate)).fetchone()
        if not row:
            raise Rejected("not_found")
        return dict(row)

    def evidence_invalidations(self, row, permission, now):
        reasons = [item[0] for item in self.db.execute("""
            SELECT reason FROM relationship_invalidations WHERE candidate_id=? ORDER BY reason
        """, (row["id"],))]
        if not reasons and not self.evidence.live(row["evidence_set_id"], permission, now):
            reasons.append("evidence_unavailable")
        return reasons

    def was_corrected(self, row):
        if row["status"] != "accepted":
            return False
        key = (row["owner_id"], row["character_id"], row["subject_actor_id"], row["scope_id"])
        # An acceptance appends base_version + 1. A later correction supersedes
        # every earlier acceptance of this dimension, including older snapshots.
        return self.db.execute(f"""
            SELECT 1 FROM relationship_events WHERE {KEY}
                AND dimension=? AND version>? AND action='correct' LIMIT 1
        """, (*key, row["dimension"], row["base_version"] + 1)).fetchone() is not None

    def inspect(self, character, candidate):
        scope, permission = self.evidence.memory.access(character)
        row = self.candidate(scope, candidate)
        key = (*scope, row["subject_actor_id"], row["scope_id"])
        now = self.clock()
        invalid = self.evidence_invalidations(row, permission, now)
        reasons = sorted([*invalid, "corrected"]) if self.was_corrected(row) else invalid
        current_status = row["status"]
        if current_status == "pending":
            if invalid:
                current_status = "invalid"
            elif row["base_version"] != self.head(key):
                current_status = "stale"
        past = self.at_version(key, permission, row["base_version"], now)
        return {**row, "status": current_status, "invalidations": reasons,
                "before": past.get(row["dimension"], {}).get("state"),
                "suggestion": row["suggestion"] if not invalid else None,
                "reason": row["reason"] if not invalid else None,
                "evidence_refs": self.evidence.rows(row["evidence_set_id"]) if not invalid else []}

    def at_version(self, key, permission, version, now):
        rows = self.db.execute(f"""
            WITH latest AS (SELECT dimension,max(version) AS version FROM relationship_events
                WHERE {KEY} AND version<=? GROUP BY dimension)
            SELECT e.* FROM relationship_events e JOIN latest l USING(dimension,version)
            WHERE {KEY} ORDER BY e.dimension
        """, (*key, version, *key)).fetchall()
        result = {}
        for row in rows:
            # Never fall back to an older assessment after a correction or invalidation.
            if row["action"] == "correct":
                continue
            candidate = self.candidate(key[:2], row["candidate_id"])
            if not self.evidence_invalidations(candidate, permission, now):
                result[row["dimension"]] = {"state":candidate["suggestion"], "candidate_id":candidate["id"],
                                            "reason":candidate["reason"], "version":row["version"],
                                            "valid_from":candidate["valid_from"], "valid_until":candidate["valid_until"],
                                            "evidence_refs":self.evidence.rows(candidate["evidence_set_id"])}
        return result

    def project(self, character, subject, scope_id=VISIBILITY, *, version=None):
        key, permission = self.access(character, subject, scope_id)
        head = self.head(key)
        version = head if version is None else time_bound(version)
        if version > head:
            raise Rejected("not_found")
        state = self.at_version(key, permission, version, self.clock())
        return {"character_id":character, "subject_actor_id":subject, "scope_id":scope_id, "version":version,
                "permission_version":permission, "validity":"current" if state else "unknown", "state":state,
                "evidence_refs":[ref for item in state.values() for ref in item["evidence_refs"]]}

    def review(self, character, request_key, change):
        with write_transaction(self.db):
            scope, permission = self.evidence.memory.access(character)
            prior = self.evidence.replay("relationship_reviews", scope, request_key, change)
            if prior is not None:
                return prior
            now = self.clock()
            action = change["action"]
            row = self.candidate(scope, change["candidate_id"]) if action != "correct" else None
            data = row if row is not None else change
            key, _ = self.access(character, data["subject_actor_id"], data["scope_id"])
            dimension = data["dimension"]
            self.dimension(dimension)
            head = self.head(key)
            expected_version(change["expected_version"], head)
            if row:
                if row["status"] != "pending":
                    raise Rejected("review_closed")
                if action == "accept":
                    expected_version(row["base_version"], head)
                    if self.evidence_invalidations(row, permission, now):
                        raise Rejected("evidence_unavailable")
                    if self.db.execute(f"""SELECT 1 FROM relationship_consumption
                            WHERE {KEY} AND dimension=? AND source_event_id IN
                                (SELECT source_event_id FROM social_evidence_links WHERE evidence_set_id=?) LIMIT 1""",
                                       (*key, dimension, row["evidence_set_id"])).fetchone():
                        raise Rejected("evidence_consumed")
                    self.db.executemany("INSERT INTO relationship_consumption VALUES (?,?,?,?,?,?,?)",
                                        [(*key, dimension, ref["source_event_id"], row["id"])
                                         for ref in self.evidence.rows(row["evidence_set_id"])])
                self.db.execute("UPDATE relationship_candidates SET status=? WHERE id=?",
                                ("accepted" if action=="accept" else "rejected", row["id"]))
            if action != "reject":
                if action=="correct" and not self.db.execute(f"""
                    SELECT 1 FROM relationship_events WHERE {KEY} AND dimension=? ORDER BY version DESC LIMIT 1
                """, (*key, dimension)).fetchone():
                    raise Rejected("not_found")
                self.db.execute("INSERT INTO relationship_versions VALUES (?,?,?,?,?,?,?)",
                                (*key, head+1, head or None, now))
                self.db.execute("INSERT INTO relationship_events VALUES (?,?,?,?,?,?,?,?)",
                                (*key, head+1, dimension, action, row["id"] if row else None))
                head += 1
            result = {"version":head, "dimension":dimension, "subject_actor_id":key[2], "scope_id":key[3],
                      "candidate_id":row["id"] if row else None, "action":action}
            self.evidence.review("relationship_reviews", scope, request_key, change, result, now)
            return result

    def audit(self, character, after, limit):
        scope, _ = self.evidence.memory.access(character)
        return self.evidence.audit("relationship_reviews", scope, after, limit)

    def events(self, character, subject, scope_id, after, limit):
        key, permission = self.access(character, subject, scope_id)
        now = self.clock()
        rows = self.db.execute(f"""
            SELECT e.version,e.dimension,e.action,e.candidate_id,v.parent_version,v.created_at
            FROM relationship_events e JOIN relationship_versions v USING(owner_id,character_id,subject_actor_id,scope_id,version)
            WHERE {KEY} AND e.version>? ORDER BY e.version LIMIT ?
        """, (*key, time_bound(after), limit + 1)).fetchall()
        items = []
        for row in rows[:limit]:
            dimension = row["dimension"]
            before = self.at_version(key, permission, row["version"]-1, now).get(dimension)
            after = self.at_version(key, permission, row["version"], now).get(dimension)
            items.append({**dict(row), "before":before, "after":after})
        return {"items":items, "next_cursor":rows[limit-1]["version"] if len(rows)>limit else None}


def profile(observations, now=None):
    """Natural chat only. Observations arrive newest first, already reauthorized."""
    dates, collaboration, jokes = set(), set(), set()
    codes, boundaries, rules = {}, {}, {}
    quiet = False
    for item in observations:
        day = item["day"]
        dates.add(day)
        signal = item.get("signals", {})
        if signal.get("cooperate"):
            collaboration.add(day)
        if signal.get("boundary") and signal.get("rule"):
            rules.setdefault(signal["boundary"], signal["rule"])
        if signal.get("humor"):
            if signal["humor"] < 0 and not signal.get("rule") and (signal.get("boundary") or
                    now is not None and 0 <= now - item.get("at", 0) < 1_800_000):
                quiet = True
            if signal["humor"] > 0:
                jokes.add(day)
        for key, dest in (("code", codes), ("boundary", boundaries)):
            if signal.get(key):
                dest.setdefault(signal[key], item["source"])
    return dict(days=len(dates), months=len({day[:7] for day in dates}),
                collaboration=len(collaboration), humor=-1 if quiet else int(bool(jokes)), jokes=len(jokes),
                codes=codes, boundaries=boundaries, rules=rules)


def guidance(state, *, proactive=False):
    if state["boundaries"]:
        if proactive:
            yield "尊重既有界限，不追问，不开玩笑"
        else:
            for boundary in state["boundaries"]:
                yield f"优先遵守对方界限「{boundary}」"
    days = state["days"]
    if days >= 3:
        milestone = f'，跨{state["months"]}个月' if state["months"] > 1 else ""
        yield f"相识互动{days}天{milestone}，自然熟络，不报数字，不越界"
    if state["collaboration"]:
        yield f'已有{state["collaboration"]}天共同取舍，讨论时延续合作者口吻，保留独立判断'
    if not state["boundaries"] and state["humor"] > 0:
        yield f'有{state["jokes"]}天接梗反馈，气氛合适才轻松打趣'
    elif state["humor"] < 0:
        yield "避免打趣或吐槽"
    if not proactive and not state["boundaries"] and state["humor"] >= 0:
        for code in list(state["codes"])[:2]:
            yield f"有共同暗号「{code}」，相关时才接梗"
