"""Private Host commands. An adapter cannot call the user review path."""
from .identity import Rejected
from .memory import time_bound
from . import persona_control_authority

GUARDED_FIELDS = persona_control_authority.FIELDS

COMMANDS = frozenset({
    "persona_get", "persona_versions", "persona_evaluate", "persona_candidates",
    "persona_inspect", "persona_control", "persona_audit",
}) | frozenset(GUARDED_FIELDS)
FIELDS = ("persona_version", "expected_persona_version", "pending_only")
USER_ACTIONS = frozenset({"edit", "accept", "reject", "edit_candidate", "lock", "pause", "rollback"})


def command(store, method, request, valid_id):
    if method in GUARDED_FIELDS:
        return persona_control_authority.command(store, method, request, valid_id)

    def identifier(name):
        value = request.get(name)
        if not valid_id(value):
            raise Rejected("invalid_request")
        return value

    if request.get("owner_id", store.identity.owner_id) != store.identity.owner_id:
        raise Rejected("stale_owner")
    character = identifier("character_id")
    persona = store.persona
    if method == "persona_get":
        from .persona_entries import items
        result = persona.get(character, request.get("persona_version"))
        scope = (store.identity.owner_id, character)
        return dict(result, field_schema=persona.fields(scope),
                    entries=list(items(persona, scope, result["permission_version"], result["version"])))
    if method == "persona_evaluate":
        if request.get("allow") is not True:
            raise Rejected("evidence_unavailable")
        memory_version = time_bound(request.get("memory_version"))
        permission = time_bound(request.get("permission_version"))
        return persona.evaluate(character, identifier("memory_id"), memory_version,
                                request.get("expected_persona_version"), permission)
    if method == "persona_inspect":
        return persona.inspect(character, identifier("candidate_id"))
    if method == "persona_control":
        change = request.get("change")
        if (not isinstance(change, dict) or not isinstance(change.get("action"), str)
                or change["action"] not in USER_ACTIONS):
            raise Rejected("invalid_request")
        return persona.control(character, identifier("request_key"), change)
    limit = request.get("limit", 10)
    if type(limit) is not int or not 1 <= limit <= 12:
        raise Rejected("invalid_request")
    if method == "persona_candidates":
        after, pending = request.get("after"), request.get("pending_only", True)
        if (after is not None and not valid_id(after)) or type(pending) is not bool:
            raise Rejected("invalid_request")
        return persona.candidates_page(character, after, limit, pending_only=pending)
    if method == "persona_versions":
        return persona.versions_page(character, request.get("after", 0), limit)
    return persona.audit(character, request.get("after", 0), limit)
