"""Role-private Owner review and local presentation. No transport dependencies."""
import json

from .identity import Rejected, now_ms
from .memory import VISIBILITY, digest, time_bound
from .social_evidence import expected_version, write_transaction
from .social_signals import DAILY_POLICY, DAILY_TTL

INPUTS = {method:fields | {"owner_id","character_id"} for method,fields in {
    "social_status":set(), "social_revision":set(), "social_page":{"domain","list","cursor","limit","permission_version","target"},
    "social_apply":{"request_key","permission_version","domain","change"}, "social_receipt":{"request_key"}
}.items()}
INPUTS["social_select_profile"] = {"owner_id","selection"}
METHODS = INPUTS.keys()
PURPOSES = ("wording", "expression")
DIMENSIONS = ("familiarity", "trust", "intimacy")
PHRASES = {
    "shared_coordination": "想一起理理思路吗？我在。",
    "observed_followthrough": "要一起商量下一步吗？",
    "voluntary_sharing": "想分享点什么的话，我愿意听。",
}
USE_KEY = "owner_id=? AND character_id=?"
PAGE_BYTES = 32 * 1024


class SocialCompanion:
    def __init__(self, store):
        self.store, self.db = store, store.db

    def settings(self, scope, permission):
        result = {purpose: {"version":0, "enabled":False} for purpose in PURPOSES}
        for row in self.db.execute(f"SELECT * FROM social_use WHERE {USE_KEY}", scope):
            result[row["purpose"]] = {"version":row["version"], "enabled":bool(
                row["enabled"] and row["permission_version"] == permission)}
        return result

    def snapshot(self, scope, permission, wording, expression):
        uses = self.settings(scope, permission)
        frozen = {}
        if wording and uses["wording"]["enabled"]:
            rel = self.store.relationship.project(scope[1], self.store.memory.owner_actor())
            for dim in DIMENSIONS:
                row = rel["state"].get(dim)
                if row and row["state"] in PHRASES:
                    frozen["wording"] = self.reference("wording", uses, row, row["version"], row["state"],
                                                        row["valid_until"], "local-wording-v1")
                    break
        if expression and uses["expression"]["enabled"]:
            row = self.store.emotion.project(scope[1])
            if row.get("policy") == DAILY_POLICY and row["state"] in ("engaged", "settled"):
                ref = row["evidence_refs"][0]
                try:
                    memory = self.store.memory_projection.approved(scope, permission, row["subject_actor_id"],
                                                                   ref["memory_id"], ref["memory_version"])
                except Rejected:
                    # The memory can reach its own deadline between the two reads.
                    return frozen
                deadline = min(memory["valid_until"] or row["valid_until"], row["valid_until"])
                frozen["expression"] = self.reference("expression", uses, row, row["version"], row["state"],
                                                       deadline, DAILY_POLICY)
        return frozen

    @staticmethod
    def reference(purpose, uses, row, version, state, until, policy):
        return dict(candidate_id=row["candidate_id"], version=version, use_version=uses[purpose]["version"],
                    state=state, valid_until=until, policy=policy)

    def live(self, event, frozen):
        if not frozen:
            return True
        scope = event["owner_id"], event["character_id"]
        try:
            return frozen == self.snapshot(scope, event["permission_version"], "wording" in frozen, "expression" in frozen)
        except Rejected:
            return False

    def command(self, method, request, valid_id):
        if method == "social_select_profile":
            owner = self.store.identity.owner_id
            selection = request.get("selection")
            if (request.keys() - {"id","method"} != INPUTS[method] or
                    request.get("owner_id") != owner or not valid_id(selection)):
                raise Rejected("invalid_request")
            with write_transaction(self.db):
                prior = self.db.execute("SELECT selection FROM social_profile_selection WHERE owner_id=?", (owner,)).fetchone()
                if not prior or prior[0] != selection:
                    self.db.execute("UPDATE social_use SET enabled=0,version=version+1 WHERE owner_id=? AND enabled=1", (owner,))
                    self.db.execute("INSERT OR REPLACE INTO social_profile_selection VALUES(?,?)", (owner,selection))
            return {"selection":selection}
        character = request.get("character_id")
        if not valid_id(character):
            raise Rejected("invalid_request")
        scope, permission = self.store.memory.access(character)
        if scope[0] != request.get("owner_id"):
            raise Rejected("stale_owner")
        common = {"id","method","owner_id","character_id"}
        fields = request.keys() - common
        revision = self.db.execute(f"SELECT revision FROM social_review_revision WHERE {USE_KEY}", scope).fetchone()
        stamp = [permission, revision[0] if revision else 0]
        if method == "social_revision" and not fields:
            return {"stamp":stamp}
        owner = self.store.memory.owner_actor()
        actor = self.store.identity.get(character)["actor_id"]
        if method == "social_status" and not fields:
            return dict(owner_id=scope[0], character_id=character, permission_version=permission, stamp=stamp,
                        relationship=self.store.relationship.project(character, owner),
                        emotion=self.store.emotion.project(character), settings=self.settings(scope, permission))
        if method == "social_page" and fields == {"domain","list","cursor","limit","permission_version","target"}:
            expected_version(request["permission_version"], permission)
            while True:
                page = self.page(scope, permission, owner, actor, request, valid_id)
                if len(json.dumps(page).encode()) <= PAGE_BYTES:
                    return page
                if request["limit"] == 1:
                    raise Rejected("page_too_large")
                request = {**request, "limit":max(1, request["limit"] // 2)}
        if not valid_id(request.get("request_key")):
            raise Rejected("invalid_request")
        key = (*scope, request["request_key"])
        if method == "social_receipt" and fields == {"request_key"}:
            return self.receipt(key)[1]
        if method != "social_apply" or fields != {"request_key","permission_version","domain","change"}:
            raise Rejected("invalid_request")
        domain, change = request["domain"], request["change"]
        if domain not in ("relationship","emotion") or not isinstance(change, dict):
            raise Rejected("invalid_request")
        if (domain == "emotion" and change.get("action") == "accept"
                and valid_id(change.get("candidate_id")) and request["permission_version"] == permission):
            # Persist an observed deadline even when the review transaction is refused.
            self.store.emotion.inspect(character, change["candidate_id"])
        fingerprint = digest([scope, request["permission_version"], domain, change])
        with write_transaction(self.db):
            scope, permission = self.store.memory.access(character)
            existing = self.receipt(key, required=False)
            if existing:
                if fingerprint != existing[0]:
                    raise Rejected("id_conflict")
                return existing[1]
            expected_version(request["permission_version"], permission)
            result = self.apply(scope, permission, owner, actor, domain, change, key[-1], valid_id)
            self.db.execute("INSERT INTO social_operations VALUES(?,?,?,?,?)",
                            (*key, fingerprint, json.dumps(result)))
            return result

    def receipt(self, key, required=True):
        row = self.db.execute(f"SELECT request_hash,result FROM social_operations WHERE {USE_KEY} AND request_key=?", key).fetchone()
        if row:
            return row[0], json.loads(row[1])
        if required:
            raise Rejected("not_found")

    def apply(self, scope, permission, owner, actor, domain, change, key, valid_id):
        character = scope[1]
        relationship = domain == "relationship"
        service = self.store.relationship if relationship else self.store.emotion
        subject = owner if relationship else actor
        action = change.get("action")
        version = time_bound(change.get("expected_version"))
        fields = change.keys() - {"action","expected_version"}
        if action == "use" and fields == {"enabled"} and type(change["enabled"]) is bool:
            purpose = "wording" if relationship else "expression"
            expected_version(version, self.settings(scope, permission)[purpose]["version"])
            self.db.execute("""INSERT INTO social_use VALUES (?,?,?,?,?,?)
                ON CONFLICT(owner_id,character_id,purpose) DO UPDATE SET
                permission_version=excluded.permission_version,version=excluded.version,enabled=excluded.enabled""",
                            (*scope, purpose, permission, version+1, change["enabled"]))
            return dict(action=action, purpose=purpose, version=version+1)
        dimension = change.get("dimension")
        if relationship and action in ("evaluate","correct") and dimension not in DIMENSIONS:
            raise Rejected("invalid_request")
        if action == "evaluate" and fields == ({"allow","memory_id","memory_version"} | ({"dimension"} if relationship else set())):
            if change["allow"] is not True or not valid_id(change["memory_id"]):
                raise Rejected("invalid_request")
            args = (change["memory_id"], time_bound(change["memory_version"]), permission, version)
            if relationship:
                return service.evaluate(character, owner, VISIBILITY, dimension, *args)
            return service.evaluate(character, actor, *args, DAILY_POLICY, DAILY_TTL)
        if action in ("accept","reject") and fields == {"candidate_id"} and valid_id(change["candidate_id"]):
            row = service.candidate(scope, change["candidate_id"])
            if row["subject_actor_id"] != subject or (relationship and row["scope_id"] != VISIBILITY
                    or not relationship and row["policy"] != DAILY_POLICY):
                raise Rejected("evidence_unavailable")
        elif relationship and action == "correct" and fields == {"dimension"}:
            change = {**change, "subject_actor_id":owner, "scope_id":VISIBILITY}
        elif not (not relationship and action == "stop" and not fields):
            raise Rejected("invalid_request")
        return service.review(character, key, change)

    def page(self, scope, permission, owner, actor, req, valid_id):
        domain, kind, cursor, limit = (req[k] for k in ("domain","list","cursor","limit"))
        if domain not in ("relationship","emotion") or type(limit) is not int or not 1 <= limit <= 12:
            raise Rejected("invalid_request")
        relation = domain == "relationship"
        subject = owner if relation else actor
        target = req["target"]
        if kind == "memories" and target is None:
            page = self.store.retrieval.search(scope[1], {"subject_actor_id":subject}, cursor, limit)
            return {**page, "items":[{k:row[k] for k in ("id","version","content","topic","subject_actor_id")}
                                     for row in page["items"] if row["memory_type"] in ("fact","summary")]}
        if kind == "sources" and isinstance(target, dict) and target.keys() == {"id","version"} and valid_id(target["id"]):
            now = now_ms()
            memory = self.store.memory_projection.approved(scope, permission, subject, target["id"],
                                                           time_bound(target["version"]), timestamp=now)
            page = self.store.memory.evidence_page(scope[1], None, target["id"], target["version"],
                                                   time_bound(0 if cursor is None else cursor), limit)
            for ref in page["items"]:
                text = self.store.relationship.evidence.completed_source(scope, ref, memory, now)
                if text is not None:
                    ref["source_excerpt"] = text.encode("utf-8")[:512].decode("utf-8", errors="ignore")
            return page
        if target is not None or kind not in ("candidates","audit"):
            raise Rejected("invalid_request")
        service = self.store.relationship if relation else self.store.emotion
        predicate = "subject_actor_id=? AND scope_id=?" if relation else "subject_actor_id=? AND policy=?"
        binding = (*scope, subject, VISIBILITY if relation else DAILY_POLICY)
        after = time_bound(0 if cursor is None else cursor)
        if kind == "candidates":
            rows = self.db.execute(f"""SELECT rowid AS cursor,id FROM {domain}_candidates
                WHERE {USE_KEY} AND {predicate} AND status='pending' AND rowid>? ORDER BY rowid LIMIT ?""",
                                   (*binding, after, limit+1)).fetchall()
            items = [service.inspect(scope[1], row["id"]) for row in rows[:limit]]
        else:
            predicate = ("json_extract(result,'$.subject_actor_id')=? AND json_extract(result,'$.scope_id')=?"
                         if relation else "(action='stop' OR candidate_id IN (SELECT id FROM emotion_candidates "
                         "WHERE subject_actor_id=? AND policy=?))")
            rows = self.db.execute(f"""SELECT seq AS cursor,action,candidate_id,actor_id,result,created_at
                FROM {domain}_reviews WHERE {USE_KEY} AND {predicate} AND seq>? ORDER BY seq LIMIT ?""",
                                   (*binding, after, limit+1)).fetchall()
            items = []
            for row in rows[:limit]:
                item = {**dict(row),"result":json.loads(row["result"])}
                if row["candidate_id"]:
                    detail = service.inspect(scope[1], row["candidate_id"])
                    item.update(reason=detail["reason"], evidence_refs=detail["evidence_refs"],
                                invalidations=detail["invalidations"])
                items.append(item)
        return {"items":items, "next_cursor":rows[limit-1]["cursor"] if len(rows)>limit else None}
