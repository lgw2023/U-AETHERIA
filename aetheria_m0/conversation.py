"""Scoped conversation lifecycle, committed history and provenance reads."""
import json

from .identity import LEGACY, Rejected, Scope, new_id, now_ms

PAGE_BYTES = 120 * 1024
PROJECTION_VERSION = 1


class Conversations:
    def __init__(self, db, identity):
        self.db = db
        self.identity = identity

    def create(self, character):
        profile = self.identity.get(character)
        if profile["state"] != "active":
            raise Rejected("archived")
        scope = Scope(self.identity.owner_id, character, new_id())
        with self.db:
            self.db.execute("INSERT INTO conversations(id,owner_id,character_id,state,created_at) VALUES (?,?,?,'active',?)",
                            (scope.conversation_id, scope.owner_id, character, now_ms()))
        return self.get(scope)

    def list(self, character, after):
        self.identity.get(character)
        rows = self.db.execute("""
            SELECT id AS conversation_id, rowid AS number, state FROM conversations
            WHERE owner_id=? AND character_id=? AND id>? ORDER BY id LIMIT 17
        """, (self.identity.owner_id, character, after or "")).fetchall()
        return {"items": [dict(r) for r in rows[:16]],
                "next_cursor": rows[15]["conversation_id"] if len(rows) > 16 else None}

    def status(self, scope):
        result = self.get(scope)
        result["history_seq"] = self.db.execute("""
            SELECT coalesce(max(h.seq),0) FROM conversation_turns q
            JOIN conversation_history h ON h.operation=q.operation
            WHERE (q.owner_id,q.character_id,q.conversation_id)=(?,?,?)
        """, scope).fetchone()[0]
        # Report the executing turn first, then the oldest pending submission.
        row = self.db.execute("""
            SELECT q.operation, q.id AS turn_id, coalesce(t.state,'queued') AS state FROM conversation_turns q
            LEFT JOIN turns t ON t.operation=q.operation
            WHERE (q.owner_id,q.character_id,q.conversation_id)=(?,?,?) AND q.withdrawn_at IS NULL
              AND (t.state IS NULL OR t.state IN ('dispatching','running','cancelling'))
            ORDER BY t.state IS NULL,q.rowid LIMIT 1
        """, scope).fetchone()
        return {**result, "current": dict(row) if row else None}

    def scope(self, character, conversation):
        scope = Scope(self.identity.owner_id, character, conversation)
        self.get(scope)
        return scope

    def get(self, scope):
        row = self.db.execute("""
            SELECT d.id AS conversation_id,d.rowid AS number,d.owner_id,d.character_id,d.state,d.version,d.created_at,
                   c.state AS character_state
            FROM conversations d JOIN characters c ON (c.owner_id,c.id)=(d.owner_id,d.character_id)
            WHERE (d.owner_id,d.character_id,d.id)=(?,?,?)
        """, scope).fetchone()
        if row is None:
            raise Rejected("not_found")
        return dict(row)

    def set_state(self, scope, state, withdraw):
        current = self.get(scope)
        if state == "active" and current["character_state"] != "active":
            raise Rejected("archived")
        with self.db:
            if current["state"] != state:
                self.db.execute("UPDATE conversations SET state=?,version=version+1 WHERE id=?",
                                (state, scope.conversation_id))
                if state == "archived":
                    withdraw(*scope)
        return self.get(scope)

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
                "conversation_id": scope.conversation_id, "items": items, "next_cursor": next_cursor}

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
