"""Private, opt-in memory review CAS and content-free historical outcomes."""
import json
import re
from hashlib import sha256

from .identity import Rejected

WRITE = "memory_review_guarded"
OUTCOME = "memory_review_outcome"
CAPABILITY = "memory_review_receipts"
BASE = {"owner_id", "character_id", "conversation_id", "request_key", "expected_permission_version"}
FIELDS = {WRITE: BASE | {"target_id", "change"}, OUTCOME: BASE | {"payload_sha256"}}
DOMAIN = "memory-review-guarded-v1"
STATUSES = {"accept": "accepted", "update": "accepted", "edit": "pending", "reject": "rejected",
            "correct": "active", "forget": "suppressed_local"}


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode("ascii")).hexdigest()


def review_payload(target, change, hash_value=digest):
    if "typed" in change:
        review = change["typed"]
        if (change["action"] not in ("accept", "update", "correct") or type(review) is not dict
                or not isinstance(review.get("stamp"), str) or len(review["stamp"]) != 64):
            raise Rejected("invalid_request")
        # The stamp binds source, type, permission and base. The receipt
        # additionally covers every explicit identity and owner amendment.
        return hash_value(["typed-review-v1", target, change])
    return hash_value([target, change])


def fingerprint(scope, key, permission, payload_sha256):
    return digest([DOMAIN, list(scope), key, permission, payload_sha256])


def positive(value):
    return type(value) is int and 0 < value < 2**63


def projection(action, receipt):
    """Never expose target IDs, memory text, source or current-state data."""
    if (action not in STATUSES or not isinstance(receipt, dict)
            or receipt.get("status") != STATUSES[action] or not positive(receipt.get("version"))):
        raise Rejected("persistence_failed")
    result = {"action": action, "status": receipt["status"], "version": receipt["version"]}
    if action in ("accept", "update"):
        if not positive(receipt.get("memory_version")):
            raise Rejected("persistence_failed")
        result["memory_version"] = receipt["memory_version"]
    return result


def command(store, method, request, valid_id, review_fields):
    # Host strips its method and Core adds an internal id. Require the exact
    # business fields at both boundaries, without accepting legacy aliases.
    if (method not in FIELDS or request.keys() - {"method", "id"} != FIELDS[method]
            or not all(valid_id(request[k]) for k in ("owner_id", "character_id", "conversation_id", "request_key"))
            or not positive(request["expected_permission_version"])):
        raise Rejected("invalid_request")
    owner, character, conversation = (request[k] for k in ("owner_id", "character_id", "conversation_id"))
    key, permission = request["request_key"], request["expected_permission_version"]
    if owner != store.identity.owner_id:
        raise Rejected("stale_owner")
    if method == WRITE:
        target, change = request["target_id"], request["change"]
        if (not valid_id(target) or not isinstance(change, dict) or not isinstance(change.get("action"), str)
                or not positive(change.get("expected_version")) or change["expected_version"] == 2**63 - 1):
            raise Rejected("invalid_request")
        allowed = review_fields.get(change["action"])
        if allowed is None or change.keys() - (allowed | {"action", "expected_version"}):
            raise Rejected("invalid_request")
        if "subject_actor_id" in change and not valid_id(change["subject_actor_id"]):
            raise Rejected("invalid_request")
        try:
            payload = review_payload(target, change)
        except (TypeError, ValueError, RecursionError):
            raise Rejected("invalid_request") from None
    else:
        payload = request["payload_sha256"]
        if not isinstance(payload, str) or not re.fullmatch(r"[0-9a-f]{64}", payload):
            raise Rejected("invalid_request")
    proof = fingerprint((owner, character, conversation), key, permission, payload)
    with store.db:
        # BEGIN IMMEDIATE precedes *all* mutable authorization/target reads.
        # The read-only outcome uses one consistent snapshot, not a write lock.
        store.db.execute("BEGIN IMMEDIATE" if method == WRITE else "BEGIN")
        if owner != store.identity.owner_id:
            raise Rejected("stale_owner")
        profile = store.identity.get(character)
        scope = store.conversations.scope(character, conversation)
        anchor = store.conversations.get(scope)
        if tuple(scope) != (owner, character, conversation) or profile["owner_id"] != owner:
            raise Rejected("stale_owner")
        actual = profile["permission_version"]
        if method == WRITE:
            if profile["state"] != "active" or anchor["state"] != "active" or anchor["character_state"] != "active":
                raise Rejected("archived")
            if actual != permission:
                raise Rejected("memory_permission_changed")
            return store.memory._review_locked(scope[:2], permission, target, key, change, proof)
        # Historical disclosure is confined to the local Owner, exact original
        # scoped anchor, key and guarded fingerprint, even after archive/restore.
        row = store.db.execute("SELECT request_hash,action,result FROM memory_reviews "
                               "WHERE (owner_id,character_id,request_key)=(?,?,?)",
                               (owner, character, key)).fetchone()
        if row is not None:
            if row["request_hash"] != proof:
                raise Rejected("id_conflict")
            return {"outcome": "committed", "receipt": projection(row["action"], json.loads(row["result"]))}
        if actual < permission:
            raise Rejected("version_conflict")
        # A newer monotonic permission epoch fences this exact command forever
        # in this authority. At the same epoch absence cannot exclude in-flight
        # dispatch; never turn it into proof of failure or an automatic retry.
        return {"outcome": "not_committed" if actual > permission else "unknown"}
