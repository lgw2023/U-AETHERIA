"""Private Host socket validation for M1.1 Memory commands."""
import json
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


def remember_request(text):
    compact = "".join(text.split())
    match = _CONTROL.match(compact)
    if not match or compact.endswith(("?", "？")):
        return False
    rest = compact[match.end():].strip("，,。！!：:")
    return (match["action"] not in ("修改记忆", "更新记忆", "更正记忆")
            and bool(rest) and not re.fullmatch(r"(?:这次|这个|这回)?教训(?:吧|啊|呀)?", rest))


def memory_control(text):
    match = _CONTROL.match("".join(text.split()))
    if (match and not text.rstrip().endswith(("?", "？"))
            and match["action"] in ("修改记忆", "更新记忆", "更正记忆")):
        return lambda _: "还没有修改。请在「角色记忆」的「有效记忆」里选中要改的那一条。"


def memory_receipts(store, scope, grant, generation, *, display=None):
    """Local display only. Bound work by the route's admission cap, never read another scope."""
    rows = store.db.execute("""
        SELECT a.operation, h.content, o.status, o.expires_at, g.enabled, g.expires_at,
               c.status, c.memory_id, t.memory_id, s.mode, auto.id,
               saved.version, saved.content, ar.enabled, ev.qualifiers
        FROM live_admissions a INDEXED BY live_budget
        JOIN conversation_turns q USING(operation) JOIN turns v USING(operation)
        JOIN conversation_history h ON h.operation=a.operation AND h.entry_key='user'
        JOIN experience_sources x ON x.history_seq=h.seq
        LEFT JOIN cognition_opportunities o USING(source_event_id)
        LEFT JOIN continuous_grants g ON g.id=o.grant_id
        LEFT JOIN cognition_scopes s ON s.id=o.scope_id
        JOIN characters ch ON ch.id=q.character_id AND ch.owner_id=q.owner_id
        LEFT JOIN memory_evidence e ON (e.owner_id,e.character_id,e.source_event_id)=
            (q.owner_id,q.character_id,x.source_event_id) AND e.permission_version=ch.permission_version
        LEFT JOIN continuous_results r ON r.evidence_id=e.id
        LEFT JOIN assisted_results m ON m.evidence_id=e.id
        LEFT JOIN memory_extractions manual ON manual.evidence_id=e.id
        LEFT JOIN memory_candidates c ON c.id=coalesce(r.candidate_id,m.candidate_id,manual.candidate_id)
            AND c.permission_version=ch.permission_version
        LEFT JOIN memory_tombstones t ON t.memory_id=c.memory_id
        LEFT JOIN memory_reviews auto ON (auto.owner_id, auto.character_id, auto.request_key)=
            (q.owner_id, q.character_id, 'daily_' || r.attempt_id) AND auto.candidate_id=c.id
        LEFT JOIN memory_versions saved ON saved.memory_id=c.memory_id AND saved.status='active'
            AND saved.permission_version=ch.permission_version
            AND (auto.id IS NULL OR saved.review_id=auto.id)
            AND NOT EXISTS (SELECT 1 FROM memory_invalidations z
                            WHERE (z.memory_id,z.version)=(saved.memory_id,saved.version))
        LEFT JOIN assisted_recall ar ON (ar.memory_id,ar.version)=(saved.memory_id,saved.version)
        LEFT JOIN memory_events ev ON (ev.memory_id,ev.version)=(saved.memory_id,saved.version)
        WHERE a.grant_id=? AND (q.owner_id,q.character_id,q.conversation_id)=(?,?,?)
          AND q.context_generation=? AND q.withdrawn_at IS NULL AND v.state='completed'
          AND NOT EXISTS (SELECT 1 FROM memory_suppressed_turns b WHERE b.operation=a.operation)
        ORDER BY h.seq DESC LIMIT 20
    """, (grant, *scope, generation))
    now = store.cognition_clock()
    rows = rows.fetchall()
    result = {}
    operations = [r[0] for r in rows]
    if store.memory.category_policy:
        from .batch_receipts import receipts
        result = receipts(store.db, scope, operations)
    # Keep compact per-turn state separate from the optional interactive receipts.
    # One bounded lookup per snapshot, including batches with no candidate yet.
    batches = {}
    if store.memory.batch and operations:
        batches = {op: (status, end, allowed, pending, saved)
                   for op, status, end, allowed, pending, saved in store.db.execute("""
            SELECT x.operation,n.state,n.expires_at,g.enabled,
                   max(c.status='pending'), max(v.memory_id IS NOT NULL AND t.memory_id IS NULL)
            FROM json_each(?) wanted JOIN experience_sources x ON x.operation=wanted.value
            JOIN memory_inbox n USING(source_event_id)
            JOIN continuous_grants g ON g.id=n.grant_id JOIN characters p ON p.id=x.character_id
            LEFT JOIN memory_batch_items i USING(batch_id,source_no)
            LEFT JOIN memory_candidates c ON c.id=i.candidate_id AND c.permission_version=p.permission_version
            LEFT JOIN memory_tombstones t ON t.memory_id=c.memory_id
            LEFT JOIN memory_versions v ON v.memory_id=c.memory_id AND c.status='accepted'
                AND v.status='active' AND v.permission_version=p.permission_version
                AND NOT EXISTS (SELECT 1 FROM memory_invalidations z
                                WHERE (z.memory_id,z.version)=(v.memory_id,v.version))
            WHERE (x.owner_id,x.character_id,x.conversation_id)=(?,?,?)
            GROUP BY x.operation""", (json.dumps(operations), *scope))}
    states = {}
    for (op, text, state, expiry, enabled, until, candidate, mid, forgotten, mode, automatic,
         version, summary, chat_enabled, qualifiers) in rows:
        if op in result:
            continue
        receipt = "not_saved"
        if op in batches:
            status, end, allowed, pending, saved = batches[op]
            if pending:
                receipt = "review"
            elif saved:
                receipt = "saved"
            elif status in ("pending", "running") and (not end or now < end) and allowed:
                receipt = "queued"
                if display is not None and op == operations[0]:
                    display["pending_receipt"] = op
        elif candidate == "accepted" and mid and not forgotten:
            if automatic and not version:
                # The original version has been replaced. Retire both actions.
                receipt = "updated"
            elif automatic:
                receipt = dict(status="auto_saved", memory_id=mid, memory_version=version,
                               summary=summary, chat_revoked=chat_enabled == 0)
                if qualifiers and (day := json.loads(qualifiers).get("plan_day")):
                    receipt["plan_day"] = day
            elif version:
                receipt = "chat_revoked" if chat_enabled == 0 else "saved"
        elif candidate == "pending":
            receipt = "review"
        elif (state in ("pending", "admitted") and enabled and mode == "local"
              and now < expiry and (not until or now < until)):
            receipt = "queued"
        if automatic or remember_request(text):
            result[op] = receipt
        else:
            states[op] = receipt
    if display is not None:
        display["memory_states"] = states
    return result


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
