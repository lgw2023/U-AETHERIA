"""Shared evidence and review primitives for two independent Core domains."""
from contextlib import contextmanager
import json

from .identity import Rejected, new_id
from .memory import digest, time_bound
from .memory_extractor import Source, admitted_claim


@contextmanager
def write_transaction(db):
    if db.in_transaction:
        yield
    else:
        with db:
            db.execute("BEGIN IMMEDIATE")
            yield


def expected_version(expected, current):
    if time_bound(expected) != current:
        raise Rejected("version_conflict")


class SocialEvidence:
    def __init__(self, memory, projection):
        self.memory = memory
        self.projection = projection
        self.db = memory.db

    def select(self, scope, permission, subject, memory_id, version, now, conversation=None):
        memory = self.projection.approved(scope, permission, subject, memory_id, time_bound(version), timestamp=now)
        matching = {}
        for ref in self.memory.evidence(scope, memory=memory_id, version=version, limit=-1):
            if conversation is not None and conversation != ref["conversation_id"]:
                continue
            if self.completed_source(scope, ref, memory, now) is not None:
                matching.setdefault(ref["turn_id"], ref)
        return memory, list(matching.values())

    def completed_source(self, scope, ref, memory, now):
        raw = self.memory.collect_source(scope, ref["source_event_id"])
        if raw["actor_kind"] != "owner" or raw["occurred_at"] > now or raw["received_at"] > now:
            return None
        turn = self.db.execute("SELECT state FROM turns WHERE operation=?", (raw["operation"],)).fetchone()
        if not turn or turn["state"] != "completed":
            return None
        claim = admitted_claim(Source(raw["kind"], raw["actor_kind"], raw["content"] or "", raw["state"]),
                               ref["rules_version"])
        if (claim and claim.sensitivity == "ordinary" and (claim.memory_type, claim.topic, claim.content) ==
                (memory["memory_type"], memory["topic"], memory["content"])):
            return raw["content"]
        return None

    def save(self, scope, purpose, memory, refs, now):
        evidence_set = new_id()
        self.db.execute("INSERT INTO social_evidence_sets VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (evidence_set, *scope, memory["subject_actor_id"], purpose, memory["id"],
                         memory["version"], memory["permission_version"], self.memory.owner_actor(), now))
        self.db.executemany("INSERT INTO social_evidence_links VALUES (?,?,?,?,?,?,?)",
                            [(evidence_set, *scope, memory["id"], memory["version"],
                              ref["evidence_id"], ref["source_event_id"]) for ref in refs])
        return evidence_set

    def rows(self, evidence_set):
        return [dict(row) for row in self.db.execute("""
            SELECT l.evidence_id,l.source_event_id,l.memory_id,l.memory_version,x.conversation_id,x.turn_id,
                   x.actor_id,x.occurred_at,x.received_at
            FROM social_evidence_links l JOIN experience_sources x ON x.source_event_id=l.source_event_id
            WHERE l.evidence_set_id=? ORDER BY x.history_seq
        """, (evidence_set,))]

    def live(self, evidence_set, permission, now):
        row = self.db.execute("""
            SELECT s.* FROM social_evidence_sets s WHERE s.id=? AND s.permission_version=?
              AND (SELECT count(*) FROM social_evidence_links l WHERE l.evidence_set_id=s.id)
                  >= CASE s.purpose WHEN 'relationship' THEN 2 ELSE 1 END
        """, (evidence_set, permission)).fetchone()
        if not row:
            return False
        try:
            self.projection.approved((row["owner_id"],row["character_id"]), permission, row["subject_actor_id"],
                                     row["memory_id"], row["memory_version"], timestamp=now)
        except Rejected:
            return False
        return True

    def replay(self, ledger, scope, key, change):
        row = self.db.execute(f"""
            SELECT request_hash,result FROM {ledger} WHERE (owner_id,character_id,request_key)=(?,?,?)
        """, (*scope, key)).fetchone()
        if row:
            if row["request_hash"] != digest(change):
                raise Rejected("id_conflict")
            return json.loads(row["result"])
        return None

    def audit(self, ledger, scope, after, limit):
        rows = self.db.execute(f"""
            SELECT seq,action,candidate_id,actor_id,result,created_at
            FROM {ledger} WHERE (owner_id,character_id)=(?,?) AND seq>? ORDER BY seq LIMIT ?
        """, (*scope, time_bound(after), limit + 1)).fetchall()
        return {"items": [{**dict(row), "result": json.loads(row["result"])} for row in rows[:limit]],
                "next_cursor": rows[limit-1]["seq"] if len(rows) > limit else None}

    def review(self, ledger, scope, key, change, result, now):
        self.db.execute(f"""
            INSERT INTO {ledger}(owner_id,character_id,request_key,request_hash,action,candidate_id,actor_id,result,created_at)
            VALUES (?,?,?,?,?,?,?,?,?)
        """, (*scope, key, digest(change), change["action"], change.get("candidate_id"), self.memory.owner_actor(),
              json.dumps(result, sort_keys=True), now))

    def candidates(self, table, scope, after, limit, inspect):
        rows = self.db.execute(f"""
            SELECT id FROM {table} WHERE (owner_id,character_id)=(?,?) AND id>?
            ORDER BY id LIMIT ?
        """, (*scope, after, limit+1)).fetchall()
        return {"items":[inspect(scope[1], row["id"]) for row in rows[:limit]],
                "next_cursor":rows[limit-1]["id"] if len(rows)>limit else None}
