"""Exercise positive and negative owner/character/actor constraints in SQLite drafts."""
import sqlite3
from pathlib import Path

DB = sqlite3.connect(":memory:")
DB.execute("PRAGMA foreign_keys = ON")
for name in (
    "schema-draft.sql",
    "relational-constraints-draft.sql",
    "device-sync-schema-draft.sql",
    "ios-cache-schema.sql",
):
    DB.executescript((Path("docs/database") / name).read_text(encoding="utf-8"))

def must_fail(label, sql, args=()):
    try:
        DB.execute(sql, args)
    except sqlite3.IntegrityError:
        print(f"expected rejection: {label}")
        return
    raise SystemExit(f"constraint did not reject invalid relation: {label}")

DB.executemany(
    "INSERT INTO owners(owner_id, created_at) VALUES (?, ?)",
    [("o1", "2026-01-01T00:00:00Z"), ("o2", "2026-01-01T00:00:00Z")],
)
DB.executemany(
    "INSERT INTO characters(character_id, owner_id, display_name, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
    [("c1", "o1", "A", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
     ("c2", "o2", "B", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z")],
)
DB.executemany(
    "INSERT INTO actors(actor_id, owner_id, actor_type, created_at) VALUES (?, ?, ?, ?)",
    [("a1", "o1", "owner", "2026-01-01T00:00:00Z"),
     ("a2", "o2", "owner", "2026-01-01T00:00:00Z")],
)
DB.execute(
    "INSERT INTO conversations_v2(conversation_id, owner_id, character_id, status, started_at) VALUES ('cv1','o1','c1','open','2026-01-01T00:00:00Z')"
)
DB.execute(
    "INSERT INTO turns_v2(turn_id, owner_id, character_id, conversation_id, client_request_id, session_generation, status, started_at) VALUES ('t1','o1','c1','cv1','req1',0,'accepted','2026-01-01T00:00:00Z')"
)
DB.execute(
    "INSERT INTO messages_v2(message_id, owner_id, character_id, turn_id, sequence_no, actor_id, role, content, content_status, visibility_scope, created_at) VALUES ('m1','o1','c1','t1',0,'a1','user','hello','committed','owner_private','2026-01-01T00:00:00Z')"
)
DB.execute(
    "INSERT INTO memory_items_v2(memory_id, owner_id, character_id, memory_type, subject_actor_id, content, visibility_scope, created_at, updated_at) VALUES ('mem1','o1','c1','fact','a1','fact','owner_private','2026-01-01T00:00:00Z','2026-01-01T00:00:00Z')"
)
DB.execute(
    "INSERT INTO relationships_v2(relationship_id, owner_id, character_id, subject_actor_id, created_at) VALUES ('rel1','o1','c1','a1','2026-01-01T00:00:00Z')"
)

must_fail(
    "turn cannot cross character/owner conversation",
    "INSERT INTO turns_v2(turn_id, owner_id, character_id, conversation_id, client_request_id, session_generation, status, started_at) VALUES ('bad-turn','o1','c2','cv1','req2',0,'accepted','2026-01-01T00:00:00Z')",
)
must_fail(
    "message cannot reference another owner's actor",
    "INSERT INTO messages_v2(message_id, owner_id, character_id, turn_id, sequence_no, actor_id, role, content, content_status, visibility_scope, created_at) VALUES ('bad-msg','o1','c1','t1',1,'a2','assistant','x','committed','owner_private','2026-01-01T00:00:00Z')",
)
must_fail(
    "memory cannot reference another owner's actor",
    "INSERT INTO memory_items_v2(memory_id, owner_id, character_id, memory_type, subject_actor_id, content, visibility_scope, created_at, updated_at) VALUES ('bad-mem','o1','c1','fact','a2','x','owner_private','2026-01-01T00:00:00Z','2026-01-01T00:00:00Z')",
)
must_fail(
    "relationship cannot reference another owner's actor",
    "INSERT INTO relationships_v2(relationship_id, owner_id, character_id, subject_actor_id, created_at) VALUES ('bad-rel','o1','c1','a2','2026-01-01T00:00:00Z')",
)
must_fail(
    "idempotency record cannot cross owner/character",
    "INSERT INTO idempotency_records_v2(idempotency_record_id, owner_id, principal_id, operation_scope, idempotency_key_hash, request_payload_hash, character_id, status, created_at, updated_at, expires_at) VALUES ('bad-idem','o1','p1','create','k','h','c2','accepted','2026-01-01T00:00:00Z','2026-01-01T00:00:00Z','2027-01-01T00:00:00Z')",
)
DB.execute("INSERT INTO devices(device_id, owner_id, device_type, display_name, created_at) VALUES ('d1','o1','macos_host','Mac','2026-01-01T00:00:00Z')")
DB.execute("INSERT INTO devices(device_id, owner_id, device_type, display_name, created_at) VALUES ('d2','o2','ios_client','Phone','2026-01-01T00:00:00Z')")
DB.execute("INSERT INTO installations_v2(installation_id, owner_id, device_id, app_id, app_version, created_at) VALUES ('i1','o1','d1','host','1','2026-01-01T00:00:00Z')")
DB.execute("INSERT INTO installations_v2(installation_id, owner_id, device_id, app_id, app_version, created_at) VALUES ('i2','o2','d2','client','1','2026-01-01T00:00:00Z')")
must_fail(
    "pairing cannot cross owners",
    "INSERT INTO pairings_v2(pairing_id, owner_id, host_installation_id, client_installation_id, status, granted_capabilities_json, created_at) VALUES ('bad-pair','o1','i1','i2','active','[]','2026-01-01T00:00:00Z')",
)
must_fail(
    "pairing cannot use same installation twice",
    "INSERT INTO pairings_v2(pairing_id, owner_id, host_installation_id, client_installation_id, status, granted_capabilities_json, created_at) VALUES ('same-pair','o1','i1','i1','active','[]','2026-01-01T00:00:00Z')",
)

violations = DB.execute("PRAGMA foreign_key_check").fetchall()
if violations:
    raise SystemExit(f"foreign key violations after fixture tests: {violations}")
print("SQLite relational negative fixtures passed.")
