"""IOS-08 private conversation management projection and receipt validation.

Only the isolated, explicitly enabled bridge calls these helpers. Core remains
the authority for permission/version checks, idempotency and lifecycle writes.
"""
import hashlib
import json

EXTRA_FIELDS = {
    "/ios08/conversations": {"filter_state", "cursor"},
    "/ios08/target": {"target_id"},
    "/ios08/create": {"request_key", "expected_permission_version"},
    "/ios08/rename": {"request_key", "expected_permission_version", "target_id", "expected_metadata_revision", "title"},
    "/ios08/archive": {"request_key", "expected_permission_version", "target_id", "expected_version"},
    "/ios08/restore": {"request_key", "expected_permission_version", "target_id", "expected_version"},
}
ROUTES = set(EXTRA_FIELDS)
WRITES = {f"/ios08/{action}": f"conversation_{action}_receipted"
          for action in ("create", "rename", "archive", "restore")}
ITEM_FIELDS = {"conversation_id", "number", "state", "version", "created_at", "title", "metadata_revision"}
RECEIPT_FIELDS = {"conversation_id", "state", "version", "metadata_revision", "changed"}


def payload_digest(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class ConversationManagement:
    def __init__(self, bridge, error):
        self.bridge, self.error = bridge, error
        self.writes = []
        self.attempts = []

    def check(self, path, value):
        b = self.bridge
        if path == "/ios08/conversations":
            state = value["filter_state"]
            if state not in ("active", "archived"):
                raise self.error("invalid_request", 400)
            if not b._valid_conversation_cursor(value["cursor"], filter_state=state, scope=b._request_scope(value)):
                raise self.error("invalid_cursor", 409)
            return
        for name in ("target_id", "request_key"):
            if name in value:
                v = value[name]
                if not isinstance(v, str) or not 1 <= len(v) <= 64 or not v.isascii() or not all(
                        c.isalnum() or c in "_-" for c in v):
                    raise self.error("invalid_request", 400)
        for name in ("expected_permission_version", "expected_version", "expected_metadata_revision"):
            if name in value and not b._integer(value[name], 1):
                raise self.error("invalid_request", 400)
        if path == "/ios08/rename":
            raw = value["title"]
            if not isinstance(raw, str) or len(raw) > 4000 or not b._valid_conversation_title(
                    raw.strip(" \t\r\n\u3000") or None):
                raise self.error("invalid_request", 400)
        if path == "/ios08/archive" and value["target_id"] == value["conversation_id"]:
            raise self.error("current_conversation", 409)

    def item(self, row, scope):
        b = self.bridge
        if (not isinstance(row, dict) or any(row.get(k) != v for k, v in scope.items())
                or not ITEM_FIELDS <= row.keys()
                or row.get("state") not in ("active", "archived")
                or row.get("character_state") not in ("active", "archived")
                or any(not b._integer(row.get(k), 1)
                       for k in ("number", "version", "created_at", "metadata_revision"))
                or not b._valid_conversation_title(row["title"])):
            raise self.error("invalid_core_conversation", 502)
        return {key: row[key] for key in ITEM_FIELDS}

    def dispatch(self, path, value, scope):
        b = self.bridge
        if path == "/ios08/conversations":
            return {"conversations": b._conversations(scope, value["cursor"], filter_state=value["filter_state"])}
        b._conversation_capability()
        if path == "/ios08/target":
            # Read authority and target afresh before the user confirms.
            b._conversation_target(scope)
            target_scope = {**scope, "conversation_id": value["target_id"]}
            row, parent = b._conversation_target(target_scope, require_active=False)
            return {"target": self.item(row, target_scope), "permission_version": parent["permission_version"]}
        if len(self.attempts) >= 4096:
            raise self.error("management_limit", 429)
        # Preserve the original expected versions and raw title. Do not pre-read
        # the target version and replace it: a replay must reach Core's durable
        # receipt lookup even if the current target version/state has advanced.
        b._conversation_target(scope)
        method = WRITES[path]
        payload = {key: value[key] for key in EXTRA_FIELDS[path] - {"target_id", "request_key"}}
        payload.update(owner_id=scope["owner_id"], character_id=scope["character_id"])
        if "target_id" in value:
            payload["conversation_id"] = value["target_id"]
        self.attempts.append({
            "owner_id": scope["owner_id"], "request_key": value["request_key"],
            "method": method, "payload_sha256": payload_digest(payload),
        })
        response = b._rpc(method, request_key=value["request_key"], **payload)
        if not isinstance(response, dict) or response.keys() != {"receipt", "current"}:
            raise self.error("invalid_core_conversation", 502)
        receipt = response["receipt"]
        if (not isinstance(receipt, dict) or receipt.keys() != RECEIPT_FIELDS
                or not isinstance(receipt["conversation_id"], str)
                or not 1 <= len(receipt["conversation_id"]) <= 64
                or not receipt["conversation_id"].isascii()
                or not all(c.isalnum() or c in "_-" for c in receipt["conversation_id"])
                or receipt["state"] not in ("active", "archived")
                or type(receipt["changed"]) is not bool
                or any(not b._integer(receipt[k], 1) for k in ("version", "metadata_revision"))
                or ("target_id" in value and receipt["conversation_id"] != value["target_id"])):
            raise self.error("invalid_core_conversation", 502)
        delta = int(receipt["changed"])
        if ((path == "/ios08/create" and (not receipt["changed"] or receipt["state"] != "active"
                                        or receipt["version"] != 1 or receipt["metadata_revision"] != 1))
                or (path == "/ios08/rename" and receipt["metadata_revision"] != value["expected_metadata_revision"] + delta)
                or (path in ("/ios08/archive", "/ios08/restore") and (
                    receipt["version"] != value["expected_version"] + delta
                    or receipt["state"] != ("archived" if path == "/ios08/archive" else "active")))):
            raise self.error("invalid_core_conversation", 502)
        current = self.item(response["current"], {**scope, "conversation_id": receipt["conversation_id"]})
        # Receipt is the historical write result, current is the authoritative
        # projection now. A legitimate replay can observe a later state/title.
        if current["version"] < receipt["version"] or current["metadata_revision"] < receipt["metadata_revision"]:
            raise self.error("invalid_core_conversation", 502)
        if current["version"] == receipt["version"] and current["state"] != receipt["state"]:
            raise self.error("invalid_core_conversation", 502)
        if path == "/ios08/rename" and current["metadata_revision"] == receipt["metadata_revision"]:
            if current["title"] != (value["title"].strip(" \t\r\n\u3000") or None):
                raise self.error("invalid_core_conversation", 502)
        self.writes.append({
            "route": path, "owner_id": scope["owner_id"], "character_id": scope["character_id"],
            "anchor_id": scope["conversation_id"], "request_key": value["request_key"],
            "method": method, "payload_sha256": payload_digest(payload), "receipt": dict(receipt),
            "current": {k: v for k, v in current.items() if k != "title"},
            "title_sha256": hashlib.sha256(current["title"].encode("utf-8")).hexdigest()
                if current["title"] is not None else None,
        })
        return {"request_key": value["request_key"], "action": path.rsplit("/", 1)[1],
                "receipt": receipt, "current": current}

    def audit(self, db):
        # Called from the bridge's existing read-only consistent SQLite snapshot.
        # Old receipts are compared against immutable receipt rows, not the
        # current conversation's version or title after a subsequent write.
        durable = {}
        for row in db.execute("SELECT owner_id,request_key,method,digest,character_id,conversation_id,result "
                              "FROM conversation_receipts ORDER BY rowid"):
            item = dict(row)
            item["result"] = json.loads(item["result"])
            durable[(item["owner_id"], item["request_key"])] = item
        matched = True
        keys = set()
        available_replies = set()
        for observed in self.writes:
            key = (observed["owner_id"], observed["request_key"])
            keys.add(key)
            if observed.get("response_dropped") is False:
                available_replies.add(key)
            row = durable.get(key)
            matched &= bool(row and row["method"] == observed["method"]
                            and row["digest"] == observed["payload_sha256"]
                            and row["character_id"] == observed["character_id"]
                            and row["conversation_id"] == observed["receipt"]["conversation_id"]
                            and row["result"] == observed["receipt"])
        attempted_keys = {(a["owner_id"], a["request_key"]) for a in self.attempts}
        # A committed key with only an uncertain/invalid response is not
        # silently omitted. It must be reconciled before acceptance.
        unresolved = (attempted_keys & durable.keys()) - available_replies
        return {"management_writes": list(self.writes), "management_attempts": list(self.attempts),
                "management_writes_match_ledger": bool(matched and not unresolved),
                "management_unreconciled_committed_keys": [list(k) for k in sorted(unresolved)],
                "management_distinct_observed_keys": len(keys),
                "management_receipts": [durable[key] for key in sorted(attempted_keys) if key in durable]}
