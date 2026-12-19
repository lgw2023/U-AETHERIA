"""Private Host socket validation for M1.1 Memory commands."""
import re

from .identity import Rejected
from . import memory_review_authority

GUARDED_FIELDS = memory_review_authority.FIELDS

COMMANDS = frozenset({
    "memory_external_create", "memory_extract", "memory_candidates", "memory_inspect", "memory_evidence",
    "memory_review", "memory_audit", "memory_search", "memory_project",
}) | frozenset(GUARDED_FIELDS)
FIELDS = ("label", "allow", "source_event_id", "candidate_id", "memory_id", "memory_version", "target_id",
          "request_key", "change", "query", "status", "subject_actor_id", "permission_version", "keyword")
REVIEW_FIELDS = {
    "accept": {"valid_from", "valid_until", "typed"},
    "update": {"valid_from", "valid_until", "typed"},
    "edit": {"content", "subject_actor_id"},
    "reject": set(),
    "correct": {"content", "typed"},
    "forget": {"person_impact"},
}


# A chat reference such as "that preference" has no reviewed item/version.
# Keep it local and point to the existing scoped, version-checked action.
_FORGET = re.compile(
    r"(?:栖光[，,]?)?(?:请你?|麻烦你?|帮我)?(?:把)?"
    r"(?:(?:忘掉|忘记|删除|删掉|停止使用)(?:我|刚才|之前|上次|这|那|关于|所有|全部|有关|记忆|偏好)"
    r"|(?:刚才|之前|上次|这|那)[^，。！？]{0,20}(?:记忆|偏好|消息|件事)(?:请你?)?(?:忘掉|忘记|删除|删掉|停止使用))"
)


# An explicit control can request review, never approve a candidate, choose
# a target version or confer a new outbound grant. Leave questions in chat.
_CONTROL = re.compile(r"^(?:栖光[,，]?)?(?:请你?|麻烦你?|帮我)?"
                      r"(?P<action>记住|记下来|记一下|记到长期记忆里|保存到记忆里|修改记忆|更新记忆|更正记忆)"
                      r"(?!了|没|吗|的|什么)")


def memory_control(text, store, operation):
    match = _CONTROL.match("".join(text.split()))
    if not match or text.rstrip().endswith(("?", "？")):
        return None
    if match["action"] in ("修改记忆", "更新记忆", "更正记忆"):
        return lambda _: "还没有修改。请在「角色记忆」的「有效记忆」里选中要改的那一条。"

    def request_review(scope):
        # Store.submit has already recorded this owner's input. Enqueue and
        # acknowledge once in its transaction, with the existing privacy rules.
        from .cognition import discover
        discover(store, operation, store.cognition_clock)
        pending = store.db.execute("""
            SELECT 1 FROM cognition_opportunities o JOIN experience_sources x USING(source_event_id)
            WHERE x.operation=? AND o.status='pending' AND o.grant_id IS NOT NULL
        """, (operation,)).fetchone()
        if pending:
            return "已排队提取，还没保存为长期记忆。提取后可在「角色记忆」里审核。"
        return "这条还没保存为长期记忆。可以在「角色记忆」里选择这条消息，提取后再审核。"

    return request_review


def forget_requested(text):
    return bool(_FORGET.match("".join(text.split())))


def forget_guidance(scope):
    return ("还没有删除。请到「角色记忆」的「有效记忆」里选中那一条，点「停止使用」。"
            "这会停止本机使用该记忆，原聊天记录仍会保留。")


def command(store, method, request, valid_id):
    if method in GUARDED_FIELDS:
        return memory_review_authority.command(store, method, request, valid_id, REVIEW_FIELDS)

    def identifier(name, optional=False):
        value = request.get(name)
        if value is None and optional:
            return None
        if not valid_id(value):
            raise Rejected("invalid_request")
        return value

    if request.get("owner_id", store.identity.owner_id) != store.identity.owner_id:
        raise Rejected("stale_owner")
    character = identifier("character_id")
    memory = store.memory
    if method == "memory_external_create":
        return store.identity.confirm_external(character, request.get("label"))
    if method == "memory_extract":
        if request.get("allow") is not True:
            raise Rejected("evidence_unavailable")
        return memory.extract(character, identifier("source_event_id"))
    if method == "memory_inspect":
        item = memory.inspect(character, identifier("candidate_id"))
        if item.get("typed") and not item["base_version"] and any(
                isinstance(value, dict) for value in item["typed"]["payload"].values()):
            from .typed_memory import identity_options
            item["identity_options"] = identity_options(memory, *memory.access(character))
        return item
    if method == "memory_candidates":
        return memory.queue(character, request.get("status", "pending"), identifier("after", optional=True),
                            request.get("limit", 10))
    if method == "memory_review":
        change = request.get("change")
        if not isinstance(change, dict) or not isinstance(change.get("action"), str):
            raise Rejected("invalid_request")
        fields = REVIEW_FIELDS.get(change["action"])
        if fields is None or change.keys() - (fields | {"action", "expected_version"}):
            raise Rejected("invalid_request")
        if "subject_actor_id" in change and not valid_id(change["subject_actor_id"]):
            raise Rejected("invalid_request")
        return memory.review(character, identifier("target_id"), identifier("request_key"), change)
    if method == "memory_audit":
        return memory.audit(character, identifier("target_id", optional=True),
                            request.get("after", 0), request.get("limit", 20))
    if method == "memory_evidence":
        candidate = identifier("candidate_id", optional=True)
        item = identifier("memory_id", optional=True)
        version = request.get("memory_version")
        if bool(candidate) == bool(item) or (item and (type(version) is not int or not 1 <= version < 2**63)):
            raise Rejected("invalid_request")
        if "subject_actor_id" in request:
            scope, permission = memory.access(character)
            store.memory_projection.approved(scope, permission, identifier("subject_actor_id"), item, version)
        return memory.evidence_page(character, candidate, item, version, request.get("after", 0),
                                    request.get("limit", 20))
    if method == "memory_search":
        query = request.get("query", {})
        if isinstance(query, dict) and query.keys() == {"person", "memory_id", "memory_version"}:
            from .typed_memory import person_impact
            scope, permission = memory.access(character)
            return person_impact(memory, scope, permission, query["memory_id"], query["memory_version"], query["person"])
        if isinstance(query, dict) and "include_typed" in query:
            if (query["include_typed"] is not True or query.keys() - {"keyword", "include_typed"}
                    or not memory.typed):
                raise Rejected("invalid_request")
            return store.retrieval.search(character, {"keyword": query.get("keyword", "")}, request.get("cursor"),
                                          request.get("limit", 5), owner_review=True)
        return store.retrieval.search(character, query, request.get("cursor"),
                                      request.get("limit", 10))
    permission = request.get("permission_version")
    if type(permission) is not int or permission < 1:
        raise Rejected("invalid_request")
    scope = store.conversations.scope(character, identifier("conversation_id"))
    return store.memory_projection.build(scope, identifier("subject_actor_id"), permission,
                                         keyword=request.get("keyword", ""), limit=request.get("limit", 5))
