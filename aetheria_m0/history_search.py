"""Private literal search over committed message sources, ordered by history sequence."""
import hashlib
import json

from .identity import Rejected, Scope

SCAN_ROWS = 128
SCAN_BYTES = 256 * 1024
CONTEXT_BYTES = 48
HISTORY_ROWS = 20
PAGE_BYTES = 120 * 1024
SEARCH = "conversation_search"
LOCATE = "conversation_locate"
SEARCH_FIELDS = {
    SEARCH: {"owner_id", "character_id", "conversation_id", "speaker", "query", "cursor"},
    LOCATE: {"owner_id", "character_id", "conversation_id", "target", "cursor"},
}


def prepare_indexes(db):
    # Secondary indexes only. Keep existing v13 databases readable by the A18 app.
    for name, columns in (("role", "owner_id,character_id"), ("chat", "owner_id,character_id,conversation_id")):
        db.execute(f"""CREATE INDEX IF NOT EXISTS history_search_{name} ON experience_sources({columns},history_seq)
                       WHERE message_id IS NOT NULL""")


def snippet(chunk, index, needle, offset, size):
    start = max(0, index - CONTEXT_BYTES)
    end = min(len(chunk), index + len(needle) + CONTEXT_BYTES)
    # A clipped context starts/ends at whitespace, never inside a grapheme.
    left = chunk[start:index].decode("utf-8", "ignore")
    right = chunk[index + len(needle):end].decode("utf-8", "ignore")
    if offset + start:
        left = "…" + left[next((i for i, ch in enumerate(left) if ch.isspace()), len(left)):]
    if offset + end < size:
        right = right[:next((i for i in reversed(range(len(right))) if right[i].isspace()), 0)] + "…"
    return left + needle.decode() + right


def search(conversations, request, valid_id):
    owner, character = request["owner_id"], request["character_id"]
    chat = request.get("conversation_id")
    query, speaker = request.get("query"), request.get("speaker")
    if (not isinstance(query, str) or not 1 <= len(query.strip()) <= 128 or speaker not in ("all", "user", "assistant")
            or ("conversation_id" in request and not valid_id(chat))):
        raise Rejected("invalid_request")
    try:
        needle = query.strip().encode()
    except UnicodeEncodeError:
        raise Rejected("invalid_request") from None
    if owner != conversations.identity.owner_id:
        raise Rejected("stale_owner")
    parent = conversations.identity.get(character)
    card = conversations.get(Scope(owner, character, chat)) if chat else None
    binding = dict(protocol="literal-v1", owner_id=owner, character_id=character, permission=parent["permission_version"],
                   conversation_id=chat, lifecycle=card["version"] if card else None, speaker=speaker,
                   query_hash=hashlib.sha256(needle).hexdigest(), order="seq_desc")
    params = [owner, character]
    where = "e.owner_id=? AND e.character_id=? AND e.message_id IS NOT NULL"
    if chat:
        where += " AND e.conversation_id=?"
        params.append(chat)
    db = conversations.db
    cursor = request.get("cursor")
    if cursor is None:
        high = db.execute(f"SELECT coalesce(max(history_seq),0) FROM experience_sources e WHERE {where}", params).fetchone()[0]
        upper, offset = high, 0
    else:
        fields = conversations.verified(cursor, binding, {"as_of", "upper", "offset"})
        high, upper, offset = (fields[k] for k in ("as_of", "upper", "offset"))

    # CROSS JOIN keeps the indexed, scoped keyset as the driver. Fetch no body
    # during candidate selection. blobopen reads exactly the requested UTF-8 slice.
    rows = db.execute(f"""
        SELECT e.history_seq AS seq,e.message_id,e.operation,e.turn_id,e.conversation_id,h.kind,h.content IS NULL AS missing,
               CASE WHEN e.timestamp_source='dsh_event' THEN e.occurred_at END AS occurred_at,
               d.title,d.rowid AS number,d.state,d.version AS lifecycle
        FROM experience_sources e CROSS JOIN conversation_history h ON h.seq=e.history_seq
        CROSS JOIN conversations d ON d.id=e.conversation_id
        WHERE {where} AND e.history_seq<=? ORDER BY e.history_seq DESC LIMIT ?
    """, (*params, upper, SCAN_ROWS + 1))
    items, scanned, consumed, used = [], 0, 0, 2048
    position = None
    for row in rows:
        seq = row["seq"]
        if scanned == SCAN_ROWS or len(items) == HISTORY_ROWS or SCAN_BYTES - consumed < len(needle):
            position = (seq, offset)
            break
        scanned += 1
        if row["missing"] or row["kind"] not in ("user", "assistant") or speaker not in ("all", row["kind"]):
            offset = 0
            continue
        with db.blobopen("conversation_history", "content", seq, readonly=True) as blob:
            size = len(blob)
            blob.seek(offset)
            chunk = blob.read(SCAN_BYTES - consumed)
        consumed += len(chunk)
        index = chunk.find(needle)
        if index >= 0:
            target = {k: row[k] for k in ("seq", "message_id", "operation", "turn_id", "conversation_id", "lifecycle")}
            target.update(owner_id=owner, character_id=character, permission=binding["permission"], as_of=high,
                          protocol="locate-v1", query=query.strip())
            item = {k: row[k] for k in row.keys() if k != "missing"}
            item.update(target=conversations.signed(target), summary=snippet(chunk, index, needle, offset, size))
            length = len(json.dumps(item)) + 2
            if used + length > PAGE_BYTES:
                position = (seq, offset)
                break
            items.append(item)
            used += length
        elif offset + len(chunk) < size:
            position = (seq, offset + len(chunk) - len(needle) + 1)
            break
        offset = 0
    next_cursor = conversations.signed(dict(binding, as_of=high, upper=position[0], offset=position[1])) if position else None
    return dict(items=items, next_cursor=next_cursor, as_of=high, scanned=scanned, scanned_bytes=consumed)


def locate(conversations, scope, request):
    card = conversations.get(scope)
    permission = conversations.identity.get(scope.character_id)["permission_version"]
    binding = dict(scope._asdict(), lifecycle=card["version"], permission=permission, protocol="locate-v1")
    target = conversations.verified(request.get("target"), binding,
                                    {"seq", "message_id", "operation", "turn_id", "query", "as_of"})
    keys = ("message_id", "operation", "turn_id")
    row = conversations.db.execute("""
        SELECT message_id,operation,turn_id FROM experience_sources
        WHERE (owner_id,character_id,conversation_id,history_seq)=(?,?,?,?)
    """, (*scope, target["seq"])).fetchone()
    if not row or any(row[k] != target[k] for k in keys):
        raise Rejected("invalid_cursor")
    page = conversations.history_window(scope, request.get("cursor"), center=target["seq"], cutoff=target["as_of"])
    return dict(page=page, state=card["state"], character_state=card["character_state"])
