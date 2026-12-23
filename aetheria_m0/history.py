"""Role-labelled projection and a deterministic, bounded rebuild envelope."""
from hashlib import sha256
import json

from .identity import LEGACY
from .memory import digest
from .turn_privacy import private

VERSION = 1
ESTIMATOR_VERSION = "ascii-json-bytes-v1"
MAX_TURNS = 16
TOKEN_BUDGET = 8_192
FRAME_OVERHEAD = 512
TERMINAL = ("completed", "cancelled", "failed", "unknown")


def encode(value):
    data = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    for char in "<>&":
        data = data.replace(char, f"\\u{ord(char):04x}")
    return data.encode("ascii")


def project(store, row, *, include_reply=True):
    operation = row["operation"]
    entries = []
    # Uncertain past requests remain in Core; do not present them as current actions.
    if row["state"] in {"completed", "cancelled", "failed"}:
        entries.append({"role": "user", "text": row["content"]})
    if row["state"] == "completed" and include_reply:
        entries.extend({"role": "assistant", "text": message["content"]} for message in store.db.execute("""
            SELECT content FROM conversation_history
            WHERE operation=? AND kind='assistant' ORDER BY seq
        """, (operation,)))
    for call in store.tools(operation):
        entries.append({"role": "tool", "name": call["tool_name"], "status": call["effect_state"]})
    return {"seq": row["seq"], "state": row["state"], "entries": entries}


def experience_refs(store, row, *, include_reply=True, user_only=False):
    kinds = set() if user_only else {"tool_result"}
    if row["state"] != "unknown":
        kinds.add("user")
    if row["state"] == "completed" and include_reply and not user_only:
        kinds.add("assistant")
    return [source["source_event_id"] for source in store.db.execute("""
        SELECT e.source_event_id,h.kind FROM experience_sources e
        JOIN conversation_history h ON h.seq=e.history_seq WHERE e.operation=? ORDER BY h.seq
    """, (row["operation"],)) if source["kind"] in kinds]


def conversation_generation_live(store, scope, admitted):
    current = store.conversations.get(scope)
    return current["state"] == current["character_state"] == "active" and (
        current["version"] == admitted["conversation_version"]
    )


def context_generation_live(store, scope, metadata):
    if scope == LEGACY:
        return True
    generation = store.conversations.context_stamp(scope)["context_generation"]
    manifest = metadata.get("cognitive_manifest", metadata)
    return metadata.get("context_generation", 1) == manifest.get("context_generation", 1) == generation


def turn_snapshot_live(store, scope, metadata, *, dispatch=False, recipient=None, in_flight=True):
    # A completed conversation entry has its own historical projection rules.
    # An ongoing turn must still belong to its original lifecycle generation.
    if not context_generation_live(store, scope, metadata):
        return False
    if scope != LEGACY and not metadata.get("cognitive_manifest") and (admitted := metadata.get("scope")):
        current = store.identity.get(scope.character_id)
        if (current["permission_version"] != admitted["permission_version"]
                or (in_flight and not conversation_generation_live(store, scope, admitted))):
            return False
    return snapshot_live(store, scope, metadata, dispatch=dispatch, recipient=recipient)


def snapshot_live(store, scope, metadata, *, dispatch=False, recipient=None):
    if manifest := metadata.get("cognitive_manifest"):
        from .continuity import live
        return (live(store, scope, manifest)
                and store.cognitive.check(scope, manifest, recipient, dispatch=dispatch).allows(dispatch=dispatch))
    route = metadata.get("route") or {}
    if recipient is not None and route.get("grant") and any(
        route.get(k) != getattr(recipient, k) for k in ("mode", "endpoint", "provider", "model", "grant")
    ):
        return False
    return (store.persona.matches_snapshot(scope, metadata)
            and store.social_projection.live(scope, metadata, dispatch=dispatch))


def build(store, scope=LEGACY, *, include_persona=False, include_social=False, recipient=None, live=None, restricted=False, adjacent=False):
    # Each ASCII byte counts as one estimated token. Reserve room for DSH framing;
    # this estimates the history contribution only, independent of model tokenizers.
    scoped = scope != LEGACY
    identity = store.conversations.identity_projection(scope) if scoped else {}
    persona, social, social_metadata = None, {}, {}
    if restricted:
        identity = {**identity, "description": ""}
        include_persona = include_social = False
        total, high, candidates = 0, 0, ()
    elif scoped:
        if include_persona:
            persona = store.persona.projection(scope, identity["permission_version"])
        if include_social:
            social, social_metadata = store.social_projection.build(scope)
        total, high, candidates = scoped_history(store, scope)
    else:
        total = store.db.execute("""
            SELECT count(*) FROM turns t WHERE t.state IN (?,?,?,?)
            AND NOT EXISTS (SELECT 1 FROM conversation_turns q WHERE q.operation=t.operation)
        """, TERMINAL).fetchone()[0]
        high = store.db.execute("""
            SELECT coalesce(max(h.seq),0) FROM conversation_history h
            WHERE NOT EXISTS (SELECT 1 FROM conversation_turns q WHERE q.operation=h.operation)
        """).fetchone()[0]
        candidates = store.db.execute("""
            SELECT h.seq,h.operation,h.content,t.state FROM conversation_history h
            JOIN turns t ON t.operation=h.operation WHERE h.kind='user' AND t.state IN (?,?,?,?)
            AND NOT EXISTS (SELECT 1 FROM conversation_turns q WHERE q.operation=h.operation)
            ORDER BY h.seq DESC LIMIT ?
        """, (*TERMINAL, MAX_TURNS)).fetchall()
    overhead = FRAME_OVERHEAD + (len(encode(identity)) if scoped else 0)
    if persona and include_persona:
        overhead += len(encode({"persona": persona}))
    if social:
        overhead += len(encode({"social": social}))
    result = []
    for candidate in candidates:
        failed = live is not None and candidate["state"] == "failed"
        if live and (candidate["state"] not in ("completed", "failed")
                     or store.live_route(candidate["operation"]) != live.snapshot()):
            continue
        if failed and (private(candidate["content"]) or
                       (scoped and store.memory_projection.superseded_turn(scope, candidate["operation"]))):
            continue
        snapshot = store.context_for_turn(candidate["operation"]) if scoped else None
        include_reply = not failed and (not snapshot or snapshot_live(store, *snapshot, recipient=recipient))
        group = project(store, candidate, include_reply=include_reply)
        if scoped:
            group["experience_refs"] = experience_refs(store, candidate, include_reply=include_reply, user_only=failed)
        if len(encode([group, *result])) + overhead > TOKEN_BUDGET:
            break
        result.insert(0, group)
    if adjacent and result and result[-1]["seq"] != last_user_seq(store, scope):
        result.clear()
    document = {"version": VERSION, "as_of_seq": high,
                "first_seq": result[0]["seq"] if result else None,
                "last_seq": result[-1]["seq"] if result else None,
                "included_turns": len(result), "omitted_turns": total - len(result),
                "token_budget": TOKEN_BUDGET, "estimated_tokens": len(encode(result)) + overhead,
                "turns": result}
    if scoped:
        document["identity"] = identity
        if include_persona:
            document["persona"] = persona
        if social:
            document["social"] = social
    metadata = {key: value for key, value in document.items() if key not in {"turns", "identity", "persona", "social"}}
    if scoped:
        if store.schema_version >= 14:
            metadata.update(store.conversations.context_stamp(scope))
        metadata.update(scope={key: value for key, value in identity.items()
                               if key not in {"display_name", "description", "language"}},
                        experience_refs=[ref for turn in result for ref in turn["experience_refs"]])
        metadata.update(social_metadata)
        metadata["persona_version"] = persona["version"] if persona else store.persona.current(scope[:2])
        if include_persona:
            metadata["persona_hash"] = digest(persona)
        suppression_epoch = store.memory.suppression_epoch(scope[:2])
        if suppression_epoch:
            metadata["memory_suppression_epoch"] = suppression_epoch
    if live:
        document = {"version": VERSION,
                    "identity": {k: identity[k] for k in ("display_name", "description", "language")} if scoped else {},
                    "turns": [{"entries": [e for e in turn["entries"] if e["role"] in ("user", "assistant")]}
                              for turn in result]}
        if live.public.get("reply_schema") == "natural_chat_v1":
            from .identity import now_ms
            from .plan_calendar import local_clock
            document["local_date"] = local_clock(now_ms())
    return document, {**metadata, "hash": sha256(encode(document)).hexdigest()}


def scoped_history(store, scope):
    eligible = """(q.owner_id,q.character_id,q.conversation_id)=(?,?,?)
        AND t.session IS NOT 'local-control'
        AND (t.state IS NOT 'failed' OR q.withdrawn_at IS NULL)
        AND (t.state IN (?,?,?,?) OR q.withdrawn_at IS NOT NULL)
        AND NOT EXISTS (SELECT 1 FROM memory_suppressed_turns s
                       WHERE (s.owner_id,s.character_id,s.operation)=(q.owner_id,q.character_id,q.operation))"""
    if store.schema_version >= 14:
        eligible += " AND q.context_generation=(SELECT context_generation FROM conversations WHERE id=q.conversation_id)"
    total = store.db.execute(f"""
        SELECT count(*) FROM conversation_turns q LEFT JOIN turns t ON t.operation=q.operation
        WHERE {eligible}
    """, (*scope, *TERMINAL)).fetchone()[0]
    # Build the cutoff from terminal turns only: accepting input for a future turn
    # must not change the hash of the current snapshot.
    high = store.db.execute(f"""
        SELECT coalesce(max(h.seq),0) FROM conversation_turns q
        JOIN conversation_history h ON h.operation=q.operation LEFT JOIN turns t ON t.operation=q.operation
        WHERE {eligible}
    """, (*scope, *TERMINAL)).fetchone()[0]
    candidates = store.db.execute(f"""
        SELECT h.seq,h.operation,h.content,q.id AS turn_id,coalesce(t.state,'cancelled') AS state
        FROM conversation_turns q JOIN conversation_history h ON h.operation=q.operation
        LEFT JOIN turns t ON t.operation=q.operation
        WHERE {eligible} AND h.kind='user'
        ORDER BY h.seq DESC LIMIT ?
    """, (*scope, *TERMINAL, MAX_TURNS)).fetchall()
    return total, high, [row for row in candidates if not private(row["content"])]


def last_user_seq(store, scope):
    """Check adjacency by sequence alone, even if the last exchange was private."""
    return store.db.execute("""
        SELECT max(h.seq) FROM conversation_turns q
        JOIN conversation_history h USING(operation)
        LEFT JOIN turns t USING(operation)
        WHERE (q.owner_id,q.character_id,q.conversation_id)=(?,?,?) AND h.kind='user'
        AND q.context_generation=(SELECT context_generation FROM conversations WHERE id=q.conversation_id)
        AND (t.state IN (?,?,?,?) OR q.withdrawn_at IS NOT NULL)
    """, (*scope, *TERMINAL)).fetchone()[0]
