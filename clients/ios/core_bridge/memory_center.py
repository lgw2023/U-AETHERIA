"""IOS-11 private, owned-fixture Memory review bridge (A25 Core).

Core owns eligibility and writes. The bridge never stores a mutable selected role.
"""
from hashlib import sha256
import json
import re

PREFIX = "/ios11/"
STATUS = PREFIX + "status"
QUEUE = PREFIX + "candidates"
INSPECT = PREFIX + "inspect"
SEARCH = PREFIX + "search"
EVIDENCE = PREFIX + "evidence"
REVIEW = PREFIX + "review"
OUTCOME = PREFIX + "review-outcome"
P = {"expected_permission_version"}
EXTRA_FIELDS = {STATUS: set(), QUEUE: P | {"cursor"}, INSPECT: P | {"candidate_id"},
                SEARCH: P | {"query", "cursor"}, EVIDENCE: P | {"target_kind", "target_id", "version", "subject_actor_id", "cursor"},
                REVIEW: P | {"target_id", "request_key", "change"},
                OUTCOME: P | {"target_id", "request_key", "change"}}
ROUTES = set(EXTRA_FIELDS)
ACTIONS = {"accept", "update", "edit", "reject", "correct", "forget"}
TYPES = {"fact", "summary", "reflection", "model"}
LIMIT = 4096
PAGE = 10
ZERO = ("live_admissions", "proactive_attempts", "proactive_grants", "proactive_idle_use", "social_use",
        "extraction_grants", "extraction_attempts", "assisted_results", "assisted_versions", "assisted_recall",
        "role_observations", "reflection_grants", "reflection_attempts", "reflection_evidence_review", "reflection_text_grants",
        "perception_grants", "perception_requests", "social_operations", "proactive_events", "proactive_receipts",
        "proactive_social", "cognition_scopes", "continuous_grants", "cognition_opportunities",
        "continuous_attempts", "continuous_results", "growth_dismissals", "growth_reviews",
        "local_discovery_spans", "local_discovery_metrics", "proactive_followups",
        "local_auto_followup_plans", "local_auto_followup_items")


def integer(v, minimum=1):
    return type(v) is int and minimum <= v < 2**63


def identifier(v):
    return isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", v) is not None


def bounded(v, n):
    try:
        return isinstance(v, str) and len(v) <= n and len(v.encode("utf-8")) <= n * 4
    except UnicodeEncodeError:
        return False


def digest(v):
    return sha256(json.dumps(v, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


class MemoryCenter:
    def __init__(self, bridge, error):
        self.bridge, self.error = bridge, error
        self.commands = {}
        self.attempts = []
        self.replies = []
        self.reads = []
        self.outcomes = []

    def invalid(self):
        return self.error("invalid_core_memory", 502)

    def check(self, path, value):
        if path == STATUS:
            return
        if not integer(value["expected_permission_version"]):
            raise self.error("invalid_request", 400)
        for k in ("candidate_id", "target_id", "request_key"):
            if k in value and not identifier(value[k]):
                raise self.error("invalid_request", 400)
        if path == SEARCH:
            q = value["query"]
            if (not isinstance(q, dict) or q.keys() != {"keyword", "memory_type", "subject_actor_id"}
                    or not bounded(q["keyword"], 80) or (q["memory_type"] is not None and q["memory_type"] not in tuple(TYPES))
                    or (q["subject_actor_id"] is not None and not identifier(q["subject_actor_id"]))):
                raise self.error("invalid_request", 400)
        if path == EVIDENCE:
            if (value["target_kind"] not in ("candidate", "memory") or not integer(value["version"])
                    or (value["target_kind"] == "candidate" and value["subject_actor_id"] is not None)
                    or (value["target_kind"] == "memory" and not identifier(value["subject_actor_id"]))):
                raise self.error("invalid_request", 400)
        if path in (REVIEW, OUTCOME):
            c = value["change"]
            if (not isinstance(c, dict) or not isinstance(c.get("action"), str) or c["action"] not in ACTIONS
                    or not integer(c.get("expected_version")) or c["expected_version"] == 2**63 - 1):
                raise self.error("invalid_request", 400)
            fields = {"action", "expected_version"}
            if c["action"] in ("edit", "correct"):
                fields.add("content")
                if not bounded(c.get("content"), 1200) or not c["content"].strip():
                    raise self.error("invalid_request", 400)
            if c["action"] in ("accept", "update"):
                for k in ("valid_from", "valid_until"):
                    if k in c:
                        fields.add(k)
                        if c[k] is not None or k == "valid_from":
                            if not integer(c[k], 0):
                                raise self.error("invalid_request", 400)
            if c.keys() != fields:
                raise self.error("invalid_request", 400)

    def capability(self, scope):
        owner = self.bridge._rpc("owner")
        if not isinstance(owner, dict) or owner.get("owner_id") != scope["owner_id"]:
            raise self.error("core_identity_mismatch", 502)
        if any(type(owner.get(k)) is not int or owner[k] != 1 for k in ("assisted_memory", "memory_review_receipts")):
            raise self.error("unsupported_memory_center", 409)

    def stamp(self, scope):
        self.capability(scope)
        _, parent = self.bridge._conversation_target(scope)
        return parent["permission_version"]

    def binding(self, path, value, scope):
        return digest([path, scope, value["bridge_id"], value["core_generation"],
                       {k: value[k] for k in EXTRA_FIELDS[path] - {"cursor"}}])

    def cursor(self, path, value, scope):
        cursor = value["cursor"]
        if cursor is None:
            return None
        if not isinstance(cursor, dict) or cursor.keys() != {"binding", "after"} or cursor["binding"] != self.binding(path, value, scope):
            raise self.error("invalid_cursor", 409)
        after = cursor["after"]
        if path == QUEUE:
            valid = identifier(after)
        elif path == EVIDENCE:
            valid = integer(after)
        else:
            a = after.get("after") if isinstance(after, dict) else None
            valid = (isinstance(after, dict) and after.keys() == {"binding", "after"}
                     and isinstance(after["binding"], str) and re.fullmatch(r"[0-9a-f]{64}", after["binding"]) is not None
                     and isinstance(a, list) and len(a) == 4
                     and all(type(a[i]) is int for i in (0, 1, 3))
                     and integer(-a[0], 0) and integer(-a[1], 0) and identifier(a[2]) and integer(-a[3]))
        if not valid:
            raise self.error("invalid_cursor", 409)
        return after

    def project_candidate(self, row, scope, permission, target=None):
        if (not isinstance(row, dict) or any(row.get(k) != scope[k] for k in ("owner_id", "character_id"))
                or not identifier(row.get("id")) or (target is not None and row["id"] != target)
                or not integer(row.get("version")) or not integer(row.get("permission_version"))
                or row.get("status") not in ("pending", "accepted", "rejected") or row.get("memory_type") not in tuple(TYPES)
                or row.get("visibility_scope") != "character_private" or row.get("sensitivity") not in ("ordinary", "restricted")
                or not bounded(row.get("topic"), 256) or not isinstance(row.get("blocks"), list)
                or any(not bounded(v, 80) for v in row["blocks"])):
            raise self.invalid()
        subject = row.get("subject_actor_id")
        if subject is not None and not identifier(subject):
            raise self.invalid()
        out = {k: row[k] for k in ("id", "version", "permission_version", "status", "memory_type", "topic", "blocks")}
        out["subject_actor_id"] = subject
        out["content"] = None
        if row["status"] == "pending" and row["permission_version"] == permission and row["sensitivity"] == "ordinary" and not row["blocks"]:
            if not bounded(row.get("content"), 4000):
                raise self.invalid()
            out["content"] = row["content"]
        if target is not None:
            conflicts = row.get("conflicts")
            if not isinstance(conflicts, list) or len(conflicts) > 22:
                raise self.invalid()
            for c in conflicts:
                if not isinstance(c, dict) or c.get("kind") not in ("different_value", "inference_vs_fact", "pending_disagreement"):
                    raise self.invalid()
                if c["kind"] == "pending_disagreement":
                    valid = c.keys() == {"kind", "candidate_id"} and identifier(c["candidate_id"])
                else:
                    valid = c.keys() == {"kind", "memory_id", "version"} and identifier(c["memory_id"]) and integer(c["version"])
                if not valid:
                    raise self.invalid()
            out["conflicts"] = conflicts if out["content"] is not None else []
        return out

    def project_memory(self, row, permission):
        if (not isinstance(row, dict) or not identifier(row.get("id")) or not identifier(row.get("subject_actor_id"))
                or not integer(row.get("version")) or row.get("permission_version") != permission
                or not integer(row.get("permission_version")) or row.get("status") != "active"
                or row.get("sensitivity") != "ordinary" or row.get("visibility_scope") != "character_private"
                or row.get("memory_type") not in tuple(TYPES) or not bounded(row.get("content"), 4000)
                or not bounded(row.get("topic"), 256) or ("assisted" in row and type(row["assisted"]) is not bool)):
            raise self.invalid()
        return {**{k: row[k] for k in ("id", "subject_actor_id", "version", "permission_version", "status", "memory_type", "topic", "content")},
                "assisted": row.get("assisted", False)}

    def project_evidence(self, row, permission):
        ids = ("evidence_id", "source_event_id", "conversation_id", "message_id", "turn_id", "actor_id")
        if (not isinstance(row, dict) or any(not identifier(row.get(k)) for k in ids)
                or not integer(row.get("history_seq")) or not integer(row.get("permission_version"))
                or row["permission_version"] != permission or type(row.get("suppressed")) is not int or row["suppressed"] != 0
                or row.get("visibility_scope") != "character_private" or row.get("source_kind") not in ("user", "assistant")):
            raise self.invalid()
        out = {k: row[k] for k in (*ids, "history_seq", "source_kind", "permission_version")}
        if "quote" in row:
            if not bounded(row["quote"], 4000):
                raise self.invalid()
            out["quote"] = row["quote"]
        return out

    def receipt(self, row, value):
        c, target = value["change"], value["target_id"]
        action, version = c["action"], c["expected_version"]
        target_field = "memory_id" if action in ("correct", "forget") else "candidate_id"
        expected_status = {"accept": "accepted", "update": "accepted", "edit": "pending", "reject": "rejected", "correct": "active", "forget": "suppressed_local"}[action]
        fields = {target_field, "version", "status"}
        if action in ("accept", "update"):
            fields |= {"memory_id", "memory_version"}
        if (not isinstance(row, dict) or row.keys() != fields or row[target_field] != target
                or row["status"] != expected_status or not integer(row["version"])
                or row["version"] != version + (action != "forget")
                or (action in ("accept", "update") and (not identifier(row["memory_id"]) or not integer(row["memory_version"])))):
            raise self.invalid()
        return dict(row)

    def freeze(self, value, scope):
        key = value["request_key"]
        permission = value["expected_permission_version"]
        payload = digest([value["target_id"], value["change"]])
        proof = digest(["memory-review-guarded-v1", [scope[k] for k in ("owner_id", "character_id", "conversation_id")],
                        key, permission, payload])
        command = {**scope, "request_key": key, "permission_version": permission, "target_id": value["target_id"],
                   "action": value["change"]["action"], "payload_sha256": payload, "request_hash": proof}
        if key in self.commands and self.commands[key] != command:
            raise self.error("id_conflict", 409)
        if key not in self.commands and len(self.commands) >= LIMIT:
            raise self.error("memory_evidence_limit", 429)
        self.commands[key] = command
        return command

    def outcome(self, row, value):
        if not isinstance(row, dict) or row.get("outcome") not in ("committed", "not_committed", "unknown"):
            raise self.invalid()
        if row["outcome"] != "committed":
            if row.keys() != {"outcome"}:
                raise self.invalid()
            return dict(row)
        if row.keys() != {"outcome", "receipt"}:
            raise self.invalid()
        receipt = row["receipt"]
        action = value["change"]["action"]
        expected = {"accept": "accepted", "update": "accepted", "edit": "pending", "reject": "rejected",
                    "correct": "active", "forget": "suppressed_local"}[action]
        fields = {"action", "status", "version"} | ({"memory_version"} if action in ("accept", "update") else set())
        if (not isinstance(receipt, dict) or receipt.keys() != fields or receipt["action"] != action
                or receipt["status"] != expected or not integer(receipt["version"])
                or receipt["version"] != value["change"]["expected_version"] + (action != "forget")
                or ("memory_version" in receipt and not integer(receipt["memory_version"]))):
            raise self.invalid()
        return {"outcome": "committed", "receipt": dict(receipt)}

    def dispatch(self, path, value, scope):
        if len(self.attempts) >= LIMIT or len(self.reads) >= LIMIT:
            raise self.error("memory_evidence_limit", 429)
        call = self.bridge._rpc
        # Freeze even when the current permission/anchor preflight rejects.
        # That is not proof of the original command's durable outcome.
        command = self.freeze(value, scope) if path in (REVIEW, OUTCOME) else None
        if path == OUTCOME:
            self.capability(scope)
            result = self.outcome(call("memory_review_outcome", **scope, request_key=command["request_key"],
                                       expected_permission_version=command["permission_version"],
                                       payload_sha256=command["payload_sha256"]), value)
            # This is the ORIGINAL permission, not a new authorization stamp.
            return {"permission_version": command["permission_version"], "request_key": command["request_key"], **result}
        permission = self.stamp(scope)
        args = {k: scope[k] for k in ("owner_id", "character_id")}
        if path == STATUS:
            return {"permission_version": permission}
        if permission != value["expected_permission_version"]:
            raise self.error("memory_permission_changed", 409)
        if path == REVIEW:
            key = command["request_key"]
            self.attempts.append(dict(command))
            row = self.receipt(call("memory_review_guarded", **scope, expected_permission_version=permission,
                                    target_id=value["target_id"], request_key=key, change=value["change"]), value)
            self.replies.append({**command, "receipt": row})
            result = {"request_key": key, "receipt": row}
        elif path == INSPECT:
            result = {"candidate": self.project_candidate(call("memory_inspect", **args, candidate_id=value["candidate_id"]), scope, permission, value["candidate_id"])}
        else:
            after = self.cursor(path, value, scope)
            if path == QUEUE:
                page = call("memory_candidates", **args, status="pending", after=after, limit=PAGE)
                project = lambda row: self.project_candidate(row, scope, permission)
            elif path == SEARCH:
                page = call("memory_search", **args, query={**value["query"], "status": "active"}, cursor=after, limit=PAGE)
                project = lambda row: self.project_memory(row, permission)
            else:
                target = value["target_id"]
                if value["target_kind"] == "candidate":
                    row = self.project_candidate(call("memory_inspect", **args, candidate_id=target), scope, permission, target)
                    if row["status"] != "pending" or row["content"] is None or row["version"] != value["version"]:
                        raise self.error("evidence_unavailable", 409)
                    fields = {"candidate_id": target}
                else:
                    # Exact active fact/summary approval is Core's existing gate.
                    fields = {"memory_id": target, "memory_version": value["version"], "subject_actor_id": value["subject_actor_id"]}
                page = call("memory_evidence", **args, **fields, after=after or 0, limit=PAGE)
                project = lambda row: self.project_evidence(row, permission)
            if not isinstance(page, dict) or page.keys() != {"items", "next_cursor"} or not isinstance(page["items"], list) or len(page["items"]) > PAGE:
                raise self.invalid()
            items = [project(row) for row in page["items"]]
            following = page["next_cursor"]
            if path == QUEUE and (any(row["status"] != "pending" for row in items) or [r["id"] for r in items] != sorted(set(r["id"] for r in items)) or (items and items[0]["id"] <= (after or ""))):
                raise self.invalid()
            if path == SEARCH:
                q = value["query"]
                if len({(r["id"], r["version"]) for r in items}) != len(items) or any((q["memory_type"] is not None and r["memory_type"] != q["memory_type"]) or (q["subject_actor_id"] is not None and r["subject_actor_id"] != q["subject_actor_id"]) for r in items):
                    raise self.invalid()
            if path == EVIDENCE and ([r["history_seq"] for r in items] != sorted(set(r["history_seq"] for r in items)) or (items and items[0]["history_seq"] <= (after or 0))):
                raise self.invalid()
            cursor = None if following is None else {"binding": self.binding(path, value, scope), "after": following}
            if cursor is not None:
                if len(items) != PAGE or following == after:
                    raise self.invalid()
                self.cursor(path, {**value, "cursor": cursor}, scope)
                last = items[-1]
                if (path == QUEUE and following != last["id"]) or (path == EVIDENCE and following != last["history_seq"]) or (path == SEARCH and following["after"][2:] != [last["id"], -last["version"]]):
                    raise self.invalid()
            if path == EVIDENCE and value["target_kind"] == "candidate":
                latest = self.project_candidate(call("memory_inspect", **args, candidate_id=target), scope, permission, target)
                if latest != row:
                    raise self.error("version_conflict", 409)
            elif path == EVIDENCE:
                # Forget/correction can retire an exact version without a role permission bump.
                current = call("memory_evidence", **args, **fields, after=after or 0, limit=PAGE)
                if current != page:
                    raise self.error("evidence_unavailable", 409)
            result = {"items": items, "next_cursor": cursor}
        if self.stamp(scope) != permission:
            # A review may already have committed. Do not turn this into proof of failure.
            raise self.error("memory_permission_changed", 409)
        return {"permission_version": permission, **result}

    def record(self, path, value, scope, result, dropped=False):
        if path == REVIEW:
            self.replies[-1]["response_dropped"] = dropped
        else:
            if path == OUTCOME:
                self.outcomes.append({**self.commands[value["request_key"]], "outcome": result["outcome"],
                                      **({"receipt": result["receipt"]} if "receipt" in result else {})})
            self.reads.append({**scope, "route": path, "permission_version": result["permission_version"],
                               "bridge_id": value["bridge_id"], "core_generation": value["core_generation"],
                               "request_sha256": digest({k: value[k] for k in EXTRA_FIELDS[path]}), "response_sha256": digest(result)})

    def audit(self, db):
        durable, available = {}, set()
        for key, cmd in self.commands.items():
            row = db.execute("SELECT request_hash,action,candidate_id,memory_id,result FROM memory_reviews WHERE (owner_id,character_id,request_key)=(?,?,?)", (cmd["owner_id"], cmd["character_id"], key)).fetchone()
            if row is not None:
                durable[key] = {"request_hash": row[0], "action": row[1], "candidate_id": row[2], "memory_id": row[3], "result": json.loads(row[4])}
        matched = True
        for key, row in durable.items():
            cmd = self.commands[key]
            target = "memory_id" if cmd["action"] in ("correct", "forget") else "candidate_id"
            matched &= bool(row["request_hash"] == cmd["request_hash"] and row["action"] == cmd["action"]
                            and row[target] == cmd["target_id"])
        for r in self.replies:
            key = r["request_key"]
            row = durable.get(key)
            target = "memory_id" if r["action"] in ("correct", "forget") else "candidate_id"
            matched &= bool(row and row["request_hash"] == r["request_hash"] and row["action"] == r["action"] and row[target] == r["target_id"] and row["result"] == r["receipt"])
            if r.get("response_dropped") is False:
                available.add(key)
        for observed in self.outcomes:
            key = observed["request_key"]
            row = durable.get(key)
            if observed["outcome"] == "committed":
                fields = ("status", "version", "memory_version") if observed["action"] in ("accept", "update") else ("status", "version")
                expected = {"action": row["action"], **{k: row["result"].get(k) for k in fields}} if row else None
                matched &= expected == observed.get("receipt")
                if expected == observed.get("receipt") and row is not None:
                    available.add(key)
            elif observed["outcome"] == "not_committed":
                epoch = db.execute("SELECT permission_version FROM characters WHERE owner_id=? AND id=?",
                                   (observed["owner_id"], observed["character_id"])).fetchone()
                matched &= bool(row is None and epoch is not None and epoch[0] > observed["permission_version"])
        # Bridge-wide request keys must not acquire a second character ledger row.
        for key, cmd in self.commands.items():
            if db.execute("SELECT count(*) FROM memory_reviews WHERE owner_id=? AND request_key=?", (cmd["owner_id"], key)).fetchone()[0] > 1:
                matched = False
        unresolved = sorted(set(durable) - available)
        return {"memory_attempts": self.attempts, "memory_replies": self.replies, "memory_reads": self.reads,
                "memory_outcomes": self.outcomes,
                "memory_unreconciled_committed_keys": unresolved, "memory_receipts_match_ledger": bool(matched and not unresolved),
                "memory_schema": db.execute("PRAGMA user_version").fetchone()[0],
                "memory_counts": {table: db.execute("SELECT count(*) FROM " + table).fetchone()[0] for table in ZERO}}
