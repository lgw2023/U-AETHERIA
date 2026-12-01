"""Private Owner-facing social commands. Domain adapters have no IPC entry."""
from .identity import Rejected
from .memory import VISIBILITY

COMMANDS = frozenset({
    "relationship_evaluate", "relationship_candidates", "relationship_inspect", "relationship_get",
    "relationship_review", "relationship_audit", "relationship_events",
    "emotion_evaluate", "emotion_candidates", "emotion_inspect", "emotion_get", "emotion_review", "emotion_audit",
})
FIELDS = ("scope_id", "dimension", "policy", "ttl_ms")


def command(store, method, request, valid_id):
    def identifier(name, *, source=request, default=None):
        value = source.get(name, default)
        if not valid_id(value):
            raise Rejected("invalid_request")
        return value

    character = identifier("character_id")
    relationship = method.startswith("relationship_")
    domain = store.relationship if relationship else store.emotion
    op = method.split("_", 1)[1]
    if op == "evaluate":
        if request.get("allow") is not True:
            raise Rejected("evidence_unavailable")
        expected = request.get("expected_version")
        common = (identifier("memory_id"), request.get("memory_version"), request.get("permission_version"), expected)
        subject = identifier("subject_actor_id")
        if relationship:
            return domain.evaluate(character, subject, identifier("scope_id", default=VISIBILITY),
                                   request.get("dimension"), *common)
        return domain.evaluate(character, subject, *common, request.get("policy"), request.get("ttl_ms"))
    if op == "get":
        if relationship:
            return domain.project(character, identifier("subject_actor_id"), identifier("scope_id", default=VISIBILITY),
                                  version=request.get("version"))
        subject = identifier("subject_actor_id") if "subject_actor_id" in request else None
        return domain.project(character, subject)
    if op == "inspect":
        return domain.inspect(character, identifier("candidate_id"))
    if op == "review":
        change = request.get("change")
        if not isinstance(change, dict):
            raise Rejected("invalid_request")
        action = change.get("action")
        common = {"action", "expected_version"}
        if relationship and action == "correct":
            if change.keys() != common | {"subject_actor_id", "scope_id", "dimension"}:
                raise Rejected("invalid_request")
            identifier("subject_actor_id", source=change)
            identifier("scope_id", source=change)
        elif not relationship and action == "stop" and change.keys() == common:
            pass
        elif action in ("accept", "reject") and change.keys() == common | {"candidate_id"}:
            identifier("candidate_id", source=change)
        else:
            raise Rejected("invalid_request")
        return domain.review(character, identifier("request_key"), change)
    limit = request.get("limit", 10)
    if type(limit) is not int or not 1 <= limit <= 12:
        raise Rejected("invalid_request")
    if op == "audit":
        return domain.audit(character, request.get("after", 0), limit)
    if op == "events":
        return domain.events(character, identifier("subject_actor_id"), identifier("scope_id", default=VISIBILITY),
                             request.get("after", 0), limit)
    scope, _ = store.memory.access(character)
    after = identifier("after") if "after" in request else ""
    return domain.evidence.candidates("relationship_candidates" if relationship else "emotion_candidates",
                                     scope, after, limit, domain.inspect)
