"""Scoped opt-in Persona controls and content-free historical outcomes."""
import json
import re

from .identity import Rejected
from .memory_review_authority import digest, positive
from .persona import value_json

STAMP = "persona_control_stamp"
WRITE = "persona_control_guarded"
OUTCOME = "persona_control_outcome"
CAPABILITY = "persona_control_receipts"
SCOPE = {"owner_id", "character_id", "conversation_id"}
BASE = SCOPE | {"request_key", "expected_permission_version", "expected_control_revision",
                "expected_memory_revision", "expected_anchor_version"}
FIELDS = {STAMP: SCOPE, WRITE: BASE | {"change"}, OUTCOME: BASE | {"payload_sha256"}}
DOMAIN = "persona-control-guarded-v1"
ACTION_FIELDS = {
    "edit": {"field_id", "value"}, "lock": {"field_id", "locked"}, "pause": {"paused"},
    "rollback": {"target_version"}, "accept": {"candidate_id", "expected_candidate_version"},
    "reject": {"candidate_id", "expected_candidate_version"},
    "edit_candidate": {"candidate_id", "expected_candidate_version", "value"},
}


def revision(value):
    return type(value) is int and 0 <= value < 2**63


def validate_change(change, valid_id):
    if not isinstance(change, dict) or not isinstance(change.get("action"), str):
        raise Rejected("invalid_request")
    action = change["action"]
    extra = ACTION_FIELDS.get(action)
    if (extra is None or change.keys() != extra | {"action", "expected_persona_version"}
            or not positive(change["expected_persona_version"])):
        raise Rejected("invalid_request")
    if any(k in change and not valid_id(change[k]) for k in ("field_id", "candidate_id")):
        raise Rejected("invalid_request")
    if any(k in change and not positive(change[k]) for k in ("target_version", "expected_candidate_version")):
        raise Rejected("invalid_request")
    if any(k in change and type(change[k]) is not bool for k in ("locked", "paused")):
        raise Rejected("invalid_request")
    if "value" in change and (change["value"] is not None or action != "edit"):
        value_json(change["value"])


def fingerprint(scope, key, permission, anchor, control, memory, payload):
    return digest([DOMAIN, list(scope), key, permission, anchor, control, memory, payload])


def read_stamp(store, scope, permission, anchor_version):
    control = store.db.execute("SELECT coalesce(max(seq),0) FROM persona_reviews "
                               "WHERE (owner_id,character_id)=(?,?)", scope).fetchone()[0]
    memory = store.db.execute("SELECT coalesce(max(seq),0) FROM memory_reviews "
                              "WHERE (owner_id,character_id)=(?,?)", scope).fetchone()[0]
    version = store.persona.current(scope)
    if not positive(version) or not revision(control) or not revision(memory):
        raise Rejected("persistence_failed")
    return {"permission_version": permission, "anchor_version": anchor_version, "persona_version": version,
            "control_revision": control, "memory_revision": memory}


def receipt_projection(row):
    """Historical receipt excludes target IDs, field values, sources and current state."""
    action, seq = row["action"], row["seq"]
    result = json.loads(row["result"])
    if (action not in ACTION_FIELDS or not positive(seq) or not isinstance(result, dict)
            or not positive(result.get("version"))):
        raise Rejected("persistence_failed")
    receipt = {"action": action, "version": result["version"], "control_revision": seq}
    if action in ("accept", "reject", "edit_candidate"):
        status = {"accept": "accepted", "reject": "rejected", "edit_candidate": "pending"}[action]
        if result.get("status") != status or not positive(result.get("candidate_version")):
            raise Rejected("persistence_failed")
        receipt.update(status=status, candidate_version=result["candidate_version"])
    return receipt


def command(store, method, request, valid_id):
    if (method not in FIELDS or request.keys() - {"method", "id"} != FIELDS[method]
            or not all(valid_id(request[k]) for k in SCOPE)):
        raise Rejected("invalid_request")
    owner, character, conversation = (request[k] for k in ("owner_id", "character_id", "conversation_id"))
    if owner != store.identity.owner_id:
        raise Rejected("stale_owner")
    if method != STAMP:
        key, permission = request["request_key"], request["expected_permission_version"]
        control, memory = request["expected_control_revision"], request["expected_memory_revision"]
        anchor_version = request["expected_anchor_version"]
        if (not valid_id(key) or not positive(permission) or not positive(anchor_version)
                or not revision(control) or not revision(memory)):
            raise Rejected("invalid_request")
        if method == WRITE:
            change = request["change"]
            validate_change(change, valid_id)
            payload = digest(change)
        else:
            payload = request["payload_sha256"]
            if not isinstance(payload, str) or not re.fullmatch(r"[0-9a-f]{64}", payload):
                raise Rejected("invalid_request")
        proof = fingerprint((owner, character, conversation), key, permission, anchor_version, control, memory, payload)
    with store.db:
        store.db.execute("BEGIN IMMEDIATE" if method == WRITE else "BEGIN")
        if owner != store.identity.owner_id:
            raise Rejected("stale_owner")
        profile = store.identity.get(character)
        scope = store.conversations.scope(character, conversation)
        anchor = store.conversations.get(scope)
        if tuple(scope) != (owner, character, conversation) or profile["owner_id"] != owner:
            raise Rejected("stale_owner")
        actual = profile["permission_version"]
        actual_anchor = anchor["version"]
        if not positive(actual) or not positive(actual_anchor):
            raise Rejected("persistence_failed")
        if method != OUTCOME:
            if profile["state"] != "active" or anchor["state"] != "active" or anchor["character_state"] != "active":
                raise Rejected("archived")
            if method == STAMP:
                return read_stamp(store, scope[:2], actual, actual_anchor)
            if actual != permission:
                raise Rejected("persona_permission_changed")
            if actual_anchor != anchor_version:
                raise Rejected("version_conflict")
        sql = ("SELECT seq,request_hash,action,result FROM persona_reviews "
               "WHERE (owner_id,character_id,request_key)=(?,?,?)")
        args = (owner, character, key)
        row = store.db.execute(sql, args).fetchone()
        if row is not None:
            if row["request_hash"] != proof:
                raise Rejected("id_conflict")
            receipt = receipt_projection(row)
            return {"outcome": "committed", "receipt": receipt} if method == OUTCOME else {"receipt": receipt}
        if method == OUTCOME:
            if actual < permission or actual_anchor < anchor_version:
                raise Rejected("version_conflict")
            # Retired permission or anchor lifecycle is a permanent fence in the
            # same continuous authority. Absence at both live epochs is unknown.
            fenced = actual > permission or actual_anchor > anchor_version
            return {"outcome": "not_committed" if fenced else "unknown"}
        stamp = read_stamp(store, scope[:2], actual, actual_anchor)
        if (stamp["control_revision"] != control or stamp["memory_revision"] != memory
                or stamp["persona_version"] != change["expected_persona_version"]):
            raise Rejected("version_conflict")
        # Strict confirmation: no implicit auto-only rebase here. Domain checks
        # (evidence, field mutability, candidate CAS) remain inside the same lock.
        store.persona._control_locked(scope[:2], actual, key, change, proof)
        row = store.db.execute(sql, args).fetchone()
        if row is None or row["request_hash"] != proof:
            raise Rejected("persistence_failed")
        return {"receipt": receipt_projection(row)}
