"""IOS-09 private A20 reset bridge. No new Core write or mutable client scope."""
from hashlib import sha256
import json
import re

PREVIEW = "/ios09/reset-preview"
RESET = "/ios09/reset"
METHOD = "conversation_reset_context"
FIELDS = {"expected_permission_version", "expected_version", "expected_context_generation", "expected_user_seq"}
EXTRA_FIELDS = {PREVIEW: set(), RESET: FIELDS | {"request_key"}}
ROUTES = set(EXTRA_FIELDS)
SCOPE = {"owner_id", "character_id", "conversation_id"}
PENDING = {"queued", "dispatching", "running", "cancelling", "unknown"}
CURRENT_FIELDS = SCOPE | {"number", "title", "state", "character_state", "version", "metadata_revision",
                          "context_generation", "context_boundary"}
RECEIPT_FIELDS = {"conversation_id", "version", "metadata_revision", "state", "changed",
                  "context_generation", "context_boundary"}
LIMIT = 4096
MAX_INT = (1 << 63) - 1


def integer(value, minimum=1):
    return type(value) is int and minimum <= value <= MAX_INT


def digest(payload):
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class ContextReset:
    def __init__(self, bridge, error):
        self.bridge, self.error = bridge, error
        self.previews = []
        self.attempts = []
        self.replies = []

    def check(self, path, value):
        # The bridge first checks exact envelope keys and the owned role.
        if path == PREVIEW:
            return
        key = value["request_key"]
        if (not isinstance(key, str) or re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key) is None
                or any(not integer(value[k], 0 if k == "expected_user_seq" else 1) for k in FIELDS)):
            raise self.error("invalid_request", 400)

    def capability(self, scope):
        owner = self.bridge._rpc("owner")
        if not isinstance(owner, dict) or owner.get("owner_id") != scope["owner_id"]:
            raise self.error("core_identity_mismatch", 502)
        if type(owner.get("context_reset")) is not int or owner["context_reset"] != 1:
            raise self.error("unsupported_context_reset", 409)

    def same_scope(self, row, scope):
        return isinstance(row, dict) and all(row.get(k) == scope[k] for k in SCOPE)

    def invalid(self):
        return self.error("invalid_core_context_reset", 502)

    def checked_preview(self, row, scope):
        if (not self.same_scope(row, scope)
                or row.keys() != SCOPE | FIELDS | {"character_name", "title", "number", "pending"}
                or not isinstance(row["character_name"], str) or not row["character_name"]
                or not self.bridge._valid_conversation_title(row["title"])
                or not integer(row["number"])
                or any(not integer(row[k], 0 if k == "expected_user_seq" else 1) for k in FIELDS)
                or not isinstance(row["pending"], dict) or not row["pending"].keys() <= PENDING
                or any(not integer(n) for n in row["pending"].values())):
            raise self.invalid()
        try:
            if len(row["character_name"].encode("utf-8")) > 1024:
                raise self.invalid()
        except UnicodeEncodeError:
            raise self.invalid() from None
        return row

    def checked_result(self, result, scope, value):
        if not isinstance(result, dict) or result.keys() != {"receipt", "current"}:
            raise self.invalid()
        receipt, row = result["receipt"], result["current"]
        if (not isinstance(receipt, dict) or receipt.keys() != RECEIPT_FIELDS
                or receipt["conversation_id"] != scope["conversation_id"]
                or receipt["state"] != "active" or receipt["changed"] is not True
                or any(not integer(receipt[k], 0 if k == "context_boundary" else 1)
                       for k in ("version", "metadata_revision", "context_generation", "context_boundary"))
                or receipt["version"] != value["expected_version"]
                or receipt["context_generation"] != value["expected_context_generation"] + 1
                or receipt["context_boundary"] != value["expected_user_seq"]):
            raise self.invalid()
        if (not self.same_scope(row, scope) or not CURRENT_FIELDS <= row.keys()
                or row["state"] not in ("active", "archived") or row["character_state"] not in ("active", "archived")
                or not self.bridge._valid_conversation_title(row["title"])
                or any(not integer(row[k], 0 if k == "context_boundary" else 1)
                       for k in ("number", "version", "metadata_revision", "context_generation", "context_boundary"))
                or any(row[k] < receipt[k] for k in ("version", "metadata_revision", "context_generation", "context_boundary"))
                or (row["version"] == receipt["version"] and row["state"] != receipt["state"])
                or (row["context_generation"] == receipt["context_generation"]
                    and row["context_boundary"] != receipt["context_boundary"])):
            raise self.invalid()
        return receipt, {k: row[k] for k in CURRENT_FIELDS}

    def dispatch(self, path, value, scope):
        self.capability(scope)
        if path == PREVIEW:
            if len(self.previews) >= LIMIT:
                raise self.error("reset_evidence_limit", 429)
            preview = self.checked_preview(self.bridge._rpc("conversation_reset_preview", **scope), scope)
            # Do not retain titles or names in the general audit.
            self.previews.append({k: preview[k] for k in SCOPE | FIELDS | {"number", "pending"}})
            return {"preview": preview}
        if len(self.attempts) >= LIMIT:
            raise self.error("reset_evidence_limit", 429)
        # Core performs receipt lookup BEFORE validating current versions. Never
        # refresh or replace CAS fields before retrying a potentially committed key.
        payload = {**scope, **{k: value[k] for k in FIELDS}}
        attempt = {**scope, "request_key": value["request_key"], "method": METHOD,
                   "payload_sha256": digest(payload)}
        self.attempts.append(attempt)
        result = self.bridge._rpc(METHOD, request_key=value["request_key"], **payload)
        receipt, current = self.checked_result(result, scope, value)
        self.replies.append({**attempt, "receipt": dict(receipt),
                             "current": {k: v for k, v in current.items() if k != "title"},
                             "title_sha256": sha256(current["title"].encode("utf-8")).hexdigest()
                             if current["title"] is not None else None})
        # The outer bridge marks response_dropped only after generation and size
        # checks. Uncertain/undelivered replies do not resolve a durable command.
        return {"request_key": value["request_key"], "receipt": receipt, "current": current}

    def audit(self, db):
        durable = {}
        attempted = {(r["owner_id"], r["request_key"]) for r in self.attempts}
        for owner, key in sorted(attempted):
            row = db.execute("SELECT owner_id,request_key,method,digest,character_id,conversation_id,result "
                             "FROM conversation_receipts WHERE owner_id=? AND request_key=?", (owner, key)).fetchone()
            if row is not None:
                item = dict(row)
                item["result"] = json.loads(item["result"])
                durable[(owner, key)] = item
        matched = True
        available = set()
        for reply in self.replies:
            key = (reply["owner_id"], reply["request_key"])
            row = durable.get(key)
            matched &= bool(row and row["method"] == METHOD and row["digest"] == reply["payload_sha256"]
                            and row["character_id"] == reply["character_id"]
                            and row["conversation_id"] == reply["conversation_id"]
                            and row["result"] == reply["receipt"])
            if reply.get("response_dropped") is False:
                available.add(key)
        unresolved = set(durable) - available
        return {"context_reset_previews": list(self.previews), "context_reset_attempts": list(self.attempts),
                "context_reset_replies": list(self.replies),
                "context_reset_receipts": [durable[key] for key in sorted(durable)],
                "context_reset_unreconciled_committed_keys": [list(key) for key in sorted(unresolved)],
                "context_reset_matches_ledger": bool(matched and not unresolved),
                "context_reset_schema": db.execute("PRAGMA user_version").fetchone()[0],
                **{key: db.execute("SELECT count(*) FROM " + table).fetchone()[0] for key, table in (
                    ("context_reset_live_admissions", "live_admissions"),
                    ("context_reset_proactive_attempts", "proactive_attempts"),
                    ("context_reset_proactive_grants", "proactive_grants"),
                    ("context_reset_proactive_idle_uses", "proactive_idle_use"),
                    ("context_reset_social_uses", "social_use"))}}
