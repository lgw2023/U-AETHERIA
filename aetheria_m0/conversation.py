"""Scoped conversation lifecycle, committed history and provenance reads."""
from hashlib import sha256
import hmac
import secrets
import json

from .history_search import HISTORY_ROWS, PAGE_BYTES, SEARCH_FIELDS
from .identity import LEGACY, Rejected, Scope, new_id, now_ms, version_check

PROJECTION_VERSION = 1


PAGE_SIZE = 16
TITLE_TRIM = " \t\r\n\u3000"
TITLE_LIMIT = 80
SCOPE_FIELDS = {"owner_id", "character_id"}
TARGET_FIELDS = SCOPE_FIELDS | {"conversation_id"}
WRITE_FIELDS = SCOPE_FIELDS | {"expected_permission_version", "request_key"}
LIFECYCLE_FIELDS = WRITE_FIELDS | {"conversation_id", "expected_version"}
RESET = "conversation_reset_context"
RESET_PREVIEW = "conversation_reset_preview"
CONVERSATION_WRITES = {
    RESET: LIFECYCLE_FIELDS | {"expected_context_generation", "expected_user_seq"},
    "conversation_create_receipted": WRITE_FIELDS,
    "conversation_rename_receipted": WRITE_FIELDS | {"conversation_id", "expected_metadata_revision", "title"},
    "conversation_archive_receipted": LIFECYCLE_FIELDS,
    "conversation_restore_receipted": LIFECYCLE_FIELDS,
}
CONVERSATION_FIELDS = {
    **CONVERSATION_WRITES,
    **SEARCH_FIELDS,
    RESET_PREVIEW: TARGET_FIELDS,
    "conversation_context_window": TARGET_FIELDS | {"cursor"},
    "conversation_manage_list": SCOPE_FIELDS | {"filter_state", "cursor", "start_at"},
    "conversation_manage_get": TARGET_FIELDS,
    "conversation_manage_history": TARGET_FIELDS | {"cursor", "limit"},
}


def normalize_title(title):
    if not isinstance(title, str):
        raise Rejected("invalid_request")
    title = title.strip(TITLE_TRIM)
    if len(title) > TITLE_LIMIT or any(
        ord(ch) < 32 or 127 <= ord(ch) <= 159 or ch in "\u2028\u2029"
        or 0xD800 <= ord(ch) <= 0xDFFF for ch in title
    ):
        raise Rejected("invalid_request")
    return title or None


class Conversations:
    def __init__(self, db, identity):
        self.db = db
        self.identity = identity
        self.cursor_secret = secrets.token_bytes(32)

    def create(self, character):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if self.identity.get(character)["state"] != "active":
                raise Rejected("archived")
            return self._create(character)

    def _create(self, character):
        scope = Scope(self.identity.owner_id, character, new_id())
        self.db.execute("INSERT INTO conversations(id,owner_id,character_id,state,created_at) VALUES (?,?,?,'active',?)",
                        (scope.conversation_id, scope.owner_id, character, now_ms()))
        return self.get(scope)

    def manage_list(self, character, state, cursor, start_at, valid_id):
        if state not in ("active", "archived") or (start_at is not None and not valid_id(start_at)):
            raise Rejected("invalid_request")
        parent = self.identity.get(character)
        binding = {k: parent[k] for k in ("owner_id", "character_id", "permission_version")}
        binding["filter_state"] = state
        after = ""
        if cursor is not None:
            if (start_at is not None or not isinstance(cursor, dict) or
                    cursor.keys() != binding.keys() | {"after"} or not valid_id(cursor["after"]) or
                    any(cursor[k] != v for k, v in binding.items())):
                raise Rejected("invalid_cursor")
            after = cursor["after"]
        rows = self.db.execute("""
            SELECT id AS conversation_id, rowid AS number, state, version, created_at, title, metadata_revision
            FROM conversations WHERE owner_id=? AND character_id=? AND state=? AND id>? AND id>=?
            ORDER BY id LIMIT ?
        """, (self.identity.owner_id, character, state, after, start_at or "", PAGE_SIZE + 1)).fetchall()
        items = [dict(row) for row in rows[:PAGE_SIZE]]
        return {
            "parent": {k: parent[k] for k in ("display_name", "state", "permission_version")},
            "items": items,
            "next_cursor": {**binding, "after": items[-1]["conversation_id"]} if len(rows) > PAGE_SIZE else None,
        }

    def context_stamp(self, scope):
        row = self.db.execute("""
            SELECT context_generation,context_boundary FROM conversations WHERE (owner_id,character_id,id)=(?,?,?)
        """, scope).fetchone()
        if row is None:
            raise Rejected("not_found")
        return dict(row)

    def user_watermark(self, scope):
        return self.db.execute("""
            SELECT coalesce(max(h.seq),0) FROM conversation_turns q
            JOIN conversation_history h ON h.operation=q.operation AND h.kind='user'
            WHERE (q.owner_id,q.character_id,q.conversation_id)=(?,?,?)
        """, scope).fetchone()[0]

    def reset_preview(self, scope):
        with self.db:
            self.db.execute("BEGIN")
            current = self.get(scope)
            if current["state"] != "active" or current["character_state"] != "active":
                raise Rejected("archived")
            parent = self.identity.get(scope.character_id)
            pending = self.db.execute("""
                SELECT coalesce(t.state,'queued') AS state,count(*) AS n
                FROM conversation_turns q LEFT JOIN turns t ON t.operation=q.operation
                WHERE (q.owner_id,q.character_id,q.conversation_id)=(?,?,?) AND q.context_generation=?
                    AND q.withdrawn_at IS NULL
                    AND (t.state IS NULL OR t.state IN ('dispatching','running','cancelling','unknown'))
                GROUP BY t.state
            """, (*scope, current["context_generation"])).fetchall()
            return {**scope._asdict(), "character_name": parent["display_name"], "title": current["title"],
                    "number": current["number"], "pending": dict(pending), "expected_version": current["version"],
                    "expected_permission_version": parent["permission_version"],
                    "expected_context_generation": current["context_generation"],
                    "expected_user_seq": self.user_watermark(scope)}

    def reset(self, scope, current, request, withdraw):
        if current["state"] != "active":
            raise Rejected("archived")
        version_check(request["expected_version"], current["version"])
        version_check(request["expected_context_generation"], current["context_generation"])
        boundary = request["expected_user_seq"]
        if type(boundary) is not int or boundary < 0:
            raise Rejected("invalid_request")
        if self.user_watermark(scope) != boundary:
            raise Rejected("version_conflict")
        self.db.execute("""
            UPDATE conversations SET context_generation=context_generation+1,context_boundary=? WHERE id=?
        """, (boundary, scope.conversation_id))
        withdraw(*scope, cause="context_reset")

    def write(self, method, request, withdraw):
        owner, character = request["owner_id"], request["character_id"]
        key = request["request_key"]
        fields = CONVERSATION_WRITES[method]
        payload = {k: request[k] for k in fields - {"request_key"}}
        digest = sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if owner != self.identity.owner_id:
                raise Rejected("stale_owner")
            receipt = self.db.execute("""
                SELECT method,digest,result FROM conversation_receipts WHERE owner_id=? AND request_key=?
            """, (owner, key)).fetchone()
            if receipt:
                if receipt["method"] != method or receipt["digest"] != digest:
                    raise Rejected("id_conflict")
                result = json.loads(receipt["result"])
            else:
                parent = self.identity.get(character)
                if parent["state"] != "active":
                    raise Rejected("archived")
                version_check(request["expected_permission_version"], parent["permission_version"])
                if method == "conversation_create_receipted":
                    current = self._create(character)
                    changed = True
                else:
                    scope = Scope(owner, character, request["conversation_id"])
                    current = self.get(scope)
                    if method == RESET:
                        self.reset(scope, current, request, withdraw)
                        changed = True
                    elif method == "conversation_rename_receipted":
                        version_check(request["expected_metadata_revision"], current["metadata_revision"])
                        title = normalize_title(request["title"])
                        changed = title != current["title"]
                        if changed:
                            self.db.execute("""
                                UPDATE conversations SET title=?,metadata_revision=metadata_revision+1 WHERE id=?
                            """, (title, scope.conversation_id))
                    else:
                        version_check(request["expected_version"], current["version"])
                        state = "archived" if method == "conversation_archive_receipted" else "active"
                        changed = self._set_state(scope, current, state, withdraw)
                    current = self.get(scope)
                result = {k: current[k] for k in ("conversation_id", "version", "metadata_revision", "state")}
                if method == RESET:
                    result.update(context_generation=current["context_generation"], context_boundary=current["context_boundary"])
                result.update(changed=changed)
                self.db.execute("""
                    INSERT INTO conversation_receipts(owner_id,request_key,method,digest,character_id,conversation_id,result)
                    VALUES (?,?,?,?,?,?,?)
                """, (owner, key, method, digest, character, result["conversation_id"], json.dumps(result)))
        return {"receipt": result, "current": self.get(Scope(owner, character, result["conversation_id"]))}

    def list(self, character, after):
        self.identity.get(character)
        rows = self.db.execute("""
            SELECT id AS conversation_id, rowid AS number, state FROM conversations
            WHERE owner_id=? AND character_id=? AND id>? ORDER BY id LIMIT 17
        """, (self.identity.owner_id, character, after or "")).fetchall()
        return {"items": [dict(r) for r in rows[:16]],
                "next_cursor": rows[15]["conversation_id"] if len(rows) > 16 else None}

    def high_water(self, scope, cutoff=None):
        condition = "AND h.seq<=?" if cutoff is not None else ""
        params = (*scope, cutoff) if cutoff is not None else scope
        return self.db.execute(f"""
            SELECT coalesce(max(h.seq),0) FROM conversation_turns q
            JOIN conversation_history h ON h.operation=q.operation
            WHERE (q.owner_id,q.character_id,q.conversation_id)=(?,?,?) {condition}
        """, params).fetchone()[0]

    def status(self, scope):
        result = self.get(scope)
        result["history_seq"] = self.high_water(scope)
        # Report the executing turn first, then the oldest pending submission.
        row = self.db.execute("""
            SELECT q.operation, q.id AS turn_id, coalesce(t.state,'queued') AS state FROM conversation_turns q
            LEFT JOIN turns t ON t.operation=q.operation
            WHERE (q.owner_id,q.character_id,q.conversation_id)=(?,?,?) AND q.withdrawn_at IS NULL
              AND q.context_generation=? AND (t.state IS NULL OR t.state IN ('dispatching','running','cancelling'))
            ORDER BY t.state IS NULL,q.rowid LIMIT 1
        """, (*scope, result["context_generation"])).fetchone()
        return {**result, "current": dict(row) if row else None}

    def scope(self, character, conversation):
        scope = Scope(self.identity.owner_id, character, conversation)
        self.get(scope)
        return scope

    def get(self, scope):
        row = self.db.execute("""
            SELECT d.*,d.rowid AS number,c.state AS character_state
            FROM conversations d JOIN characters c ON (c.owner_id,c.id)=(d.owner_id,d.character_id)
            WHERE (d.owner_id,d.character_id,d.id)=(?,?,?)
        """, scope).fetchone()
        if row is None:
            raise Rejected("not_found")
        result = {"title": None, "metadata_revision": 1, **dict(row)}
        result["conversation_id"] = result.pop("id")
        return result

    def set_state(self, scope, state, withdraw):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            current = self.get(scope)
            if state == "active" and current["character_state"] != "active":
                raise Rejected("archived")
            self._set_state(scope, current, state, withdraw)
        return self.get(scope)

    def _set_state(self, scope, current, state, withdraw):
        if current["state"] == state:
            return False
        self.db.execute("UPDATE conversations SET state=?,version=version+1 WHERE id=?", (state, scope.conversation_id))
        if state == "archived":
            withdraw(*scope)
        return True

    def active(self, scope):
        if scope == LEGACY:
            return True
        row = self.get(scope)
        return row["state"] == row["character_state"] == "active"

    def identity_projection(self, scope):
        profile = self.identity.get(scope.character_id)
        conversation = self.get(scope)
        return {
            "owner_id": scope.owner_id, "character_id": scope.character_id, "conversation_id": scope.conversation_id,
            "actor_id": profile["actor_id"], "profile_version": profile["version"],
            "conversation_version": conversation["version"],
            "permission_version": profile["permission_version"], "projection_version": PROJECTION_VERSION,
            "display_name": profile["display_name"], "description": profile["description"], "language": profile["language"],
        }

    def history(self, scope, cursor, limit):
        self.get(scope)
        if type(limit) is not int or not 1 <= limit <= 20:
            raise Rejected("invalid_request")
        high = self.db.execute("""
            SELECT coalesce(max(h.seq),0) FROM conversation_turns q
            JOIN conversation_history h ON h.operation=q.operation
            WHERE (q.owner_id,q.character_id,q.conversation_id)=(?,?,?)
        """, scope).fetchone()[0]
        after = 0
        if cursor is not None:
            if (not isinstance(cursor, dict) or cursor.get("conversation_id") != scope.conversation_id
                    or type(cursor.get("after")) is not int or type(cursor.get("as_of")) is not int
                    or not 0 <= cursor["after"] <= cursor["as_of"] <= high):
                raise Rejected("invalid_cursor")
            after, high = cursor["after"], cursor["as_of"]
        rows = self.db.execute("""
            SELECT h.seq,h.entry_key,h.operation,q.id AS turn_id,h.kind,h.source,h.native_session,h.native_id,
                   h.native_seq,h.content,h.state,e.source_event_id,e.message_id,e.actor_id,e.subject_actor_id,
                   e.occurred_at,e.received_at,e.timestamp_source
            FROM conversation_turns q JOIN conversation_history h ON h.operation=q.operation
            LEFT JOIN experience_sources e ON e.history_seq=h.seq
            WHERE (q.owner_id,q.character_id,q.conversation_id)=(?,?,?) AND h.seq>? AND h.seq<=?
            ORDER BY h.seq LIMIT ?
        """, (*scope, after, high, limit + 1)).fetchall()
        items = []
        remaining = PAGE_BYTES
        for row in rows[:limit]:
            item = dict(row)
            size = len(json.dumps(item, ensure_ascii=True)) + 2
            if size > PAGE_BYTES:
                # The full native tool payload remains on disk. Text turns have smaller admission limits.
                item["content"] = None
                item["content_omitted"] = "frame_size"
                size = len(json.dumps(item, ensure_ascii=True)) + 2
            if size > remaining:
                break
            items.append(item)
            remaining -= size
        next_cursor = ({"conversation_id": scope.conversation_id, "after": items[-1]["seq"], "as_of": high}
                       if len(rows) > len(items) else None)
        return {"owner_id": scope.owner_id, "character_id": scope.character_id,
                "conversation_id": scope.conversation_id, "items": items, "as_of": high, "next_cursor": next_cursor}

    def signed(self, fields):
        data = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()
        return {**fields, "signature": hmac.digest(self.cursor_secret, data, "sha256").hex()}

    def verified(self, token, binding, keys):
        if not isinstance(token, dict) or token.keys() != binding.keys() | keys | {"signature"}:
            raise Rejected("invalid_cursor")
        fields = {k: v for k, v in token.items() if k != "signature"}
        signature = token["signature"]
        if (any(type(fields[k]) is not type(v) or fields[k] != v for k, v in binding.items())
                or not isinstance(signature, str) or not signature.isascii()
                or not hmac.compare_digest(signature, self.signed(fields)["signature"])):
            raise Rejected("invalid_cursor")
        return fields

    def history_window(self, scope, cursor, *, center=None, cutoff=None, current_only=False):
        conversation = self.get(scope)
        binding = dict(scope._asdict(), version=1, lifecycle=conversation["version"],
                       permission=self.identity.get(scope.character_id)["permission_version"])

        generation_filter = ""
        generation_args = ()
        if current_only:
            binding["context_generation"] = conversation["context_generation"]
            generation_filter = "AND q.context_generation=?"
            generation_args = (conversation["context_generation"],)

        def continuation(direction, anchor):
            return self.signed(dict(binding, direction=direction, anchor=anchor, as_of=high))

        high = self.high_water(scope, cutoff)
        direction, anchor = "older", None
        if cursor is not None:
            self.verified(cursor, binding, {"direction", "anchor", "as_of"})
            if (cursor["direction"] not in ("older", "newer") or type(cursor["anchor"]) is not int
                    or type(cursor["as_of"]) is not int or not 0 < cursor["anchor"] <= cursor["as_of"] <= high
                    or (cutoff is not None and cursor["as_of"] != high)):
                raise Rejected("invalid_cursor")
            high, direction, anchor = cursor["as_of"], cursor["direction"], cursor["anchor"]

        older = direction == "older"
        order = "DESC" if older else "ASC"
        lower, upper = 1, high
        if anchor is not None:
            if older:
                upper = anchor - 1
            else:
                # An issued newer cursor always has a successor at or below high.
                lower = anchor + 1
        # Select only scoped keys before fetching payloads. The covering operation/seq
        # index also serves migrated databases without changing their schema version.
        def neighbors(lo, hi, sort, limit):
            return self.db.execute(f"""
                SELECT h.seq FROM conversation_turns q
                JOIN conversation_history h INDEXED BY conversation_history_operation_seq ON h.operation=q.operation
                WHERE (q.owner_id,q.character_id,q.conversation_id)=(?,?,?) AND h.seq BETWEEN ? AND ? {generation_filter}
                ORDER BY h.seq {sort} LIMIT ?
            """, (*scope, lo, hi, *generation_args, limit)).fetchall()

        centered = center is not None and cursor is None
        if centered:
            left = neighbors(1, center - 1, "DESC", HISTORY_ROWS // 2 + 1)
            right = neighbors(center + 1, high, "ASC", HISTORY_ROWS // 2 + 1)
            keys = [(center,)]
            for i in range(HISTORY_ROWS // 2):
                if i < len(left):
                    keys.append(left[i])
                if i < len(right):
                    keys.append(right[i])
        else:
            keys = neighbors(lower, upper, order, HISTORY_ROWS + 1)
        items, used = [], 2
        # Reserve the enclosing object and two fully scoped cursors within PAGE_BYTES.
        budget = PAGE_BYTES - 2048
        page_keys = [row[0] for row in keys[:HISTORY_ROWS]]
        placeholders = ",".join("?" for _ in page_keys)
        rows = self.db.execute(f"""
            SELECT h.seq,h.operation,q.id AS turn_id,h.kind,h.state,e.source_event_id,e.message_id,
                   CASE WHEN length(CAST(h.content AS BLOB))<=? THEN h.content END AS content,
                   coalesce(length(CAST(h.content AS BLOB))>?,0) AS content_omitted
            FROM conversation_history h JOIN conversation_turns q ON q.operation=h.operation
            LEFT JOIN experience_sources e ON e.history_seq=h.seq
            WHERE h.seq IN ({placeholders}) ORDER BY h.seq {order}
        """, (budget, budget, *page_keys))
        if centered:
            by_seq = {row["seq"]: row for row in rows}
            rows = (by_seq[seq] for seq in page_keys)
        for row in rows:
            item = dict(row)
            size = len(json.dumps(item, ensure_ascii=True)) + 2
            if size > budget - 2:
                item.update(content=None, content_omitted=1)
                size = len(json.dumps(item, ensure_ascii=True)) + 2
            if used + size > budget:
                break
            items.append(item)
            used += size
        more = len(items) < len(keys)
        if centered:
            items.sort(key=lambda item: item["seq"])
            has_older = left and left[-1][0] < items[0]["seq"]
            has_newer = right and right[-1][0] > items[-1]["seq"]
        else:
            if older:
                items.reverse()
            has_older = more if older else cursor
            has_newer = cursor if older else more
        return dict(binding, as_of=high, items=items,
                    older=continuation("older", items[0]["seq"]) if items and has_older else None,
                    newer=continuation("newer", items[-1]["seq"]) if items and has_newer else None)

    def record_experience(self, operation, history_seq, kind, occurred_at):
        received_at = now_ms()
        native_time = type(occurred_at) is int and 0 < occurred_at < 2**63
        actor_kind = {"user": "owner", "assistant": "character", "tool_result": "agent"}[kind]
        self.db.execute("""
            INSERT INTO experience_sources
            SELECT ?,?,?,q.operation,q.owner_id,q.character_id,a.id,
                   CASE WHEN ?='tool_result' THEN subject.id END,q.conversation_id,q.id,?,?,?
            FROM conversation_turns q
            JOIN actors a ON a.owner_id=q.owner_id AND a.kind=?
              AND (a.character_id IS NULL OR a.character_id=q.character_id)
            JOIN actors subject ON subject.character_id=q.character_id AND subject.kind='character'
            WHERE q.operation=?
        """, (new_id(), new_id() if kind != "tool_result" else None, history_seq, kind,
              occurred_at if native_time else received_at,
              received_at, "dsh_event" if native_time else "core_received", actor_kind, operation))
