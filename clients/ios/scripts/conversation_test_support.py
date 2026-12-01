"""IOS-07 owned multi-conversation fixtures and independent SQLite evidence."""

import argparse
from contextlib import contextmanager, ExitStack
import hashlib
import json
from pathlib import Path
import sqlite3
import time
import uuid

from core_test_support import CoreBridge, verify_core_audit
from history_test_support import bridge_request, digest, verify_history_pages
from search_test_support import (ORACLE_SQL as SEARCH_ORACLE_SQL,
                                 build_search_oracle, verify_location_records, verify_search_traversal)


ACTIVE_CONVERSATIONS = 18
SCOPE_FIELDS = ("owner_id", "character_id", "conversation_id")
AUTHORITY_FIELDS = (*SCOPE_FIELDS, "bridge_id", "core_generation")
ITEM_FIELDS = ("conversation_id", "number", "state", "version", "created_at", "metadata_revision")
NATIVE_SCENARIOS = {"conversation-native-selection": "normal", "conversation-native-active": "dropped-response"}
ORACLE_SQL = """
    SELECT d.id AS conversation_id,d.owner_id,d.character_id,d.rowid AS number,
           d.state,d.version,d.created_at,d.title,d.metadata_revision,
           c.state AS character_state,c.permission_version,p.display_name
    FROM conversations d JOIN characters c ON (c.owner_id,c.id)=(d.owner_id,d.character_id)
    JOIN character_profiles p ON (p.owner_id,p.character_id)=(c.owner_id,c.id)
    ORDER BY d.id
"""


def _write(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def _rename(bridge, scope, title):
    parent = bridge._rpc("character_get", character_id=scope["character_id"])
    current = bridge._rpc("conversation_manage_get", **scope)
    bridge._rpc("conversation_rename_receipted", **scope, title=title,
                expected_permission_version=parent["permission_version"],
                expected_metadata_revision=current["metadata_revision"], request_key=uuid.uuid4().hex)


def seed_conversations(bridge):
    """Core commands create metadata; only actual HTTP submit creates messages."""
    base = dict(bridge._scope)
    active = [base["conversation_id"]]
    for _ in range(ACTIVE_CONVERSATIONS - 1):
        row = bridge._rpc("conversation_create", character_id=base["character_id"])
        active.append(row["conversation_id"])
    active.sort()
    a = base["conversation_id"]
    b = next(identifier for identifier in reversed(active) if identifier != a)
    untitled = next(identifier for identifier in active if identifier not in (a, b))
    for index, identifier in enumerate(active):
        if identifier != untitled:
            _rename(bridge, {**base, "conversation_id": identifier},
                    "同名合成会话" if identifier in (a, b) else f"IOS-07 合成会话 {index:02d}")
    archived = bridge._rpc("conversation_create", character_id=base["character_id"])
    archived_scope = {key: archived[key] for key in SCOPE_FIELDS}
    _rename(bridge, archived_scope, "IOS-07 已归档排除项")
    bridge._rpc("conversation_archive", **archived_scope)
    foreign_character = bridge._rpc("character_create", profile={"display_name": "IOS-07 Other Synthetic"})
    foreign = bridge._rpc("conversation_create", character_id=foreign_character["character_id"])
    _rename(bridge, {key: foreign[key] for key in SCOPE_FIELDS}, "同名合成会话")
    configuration = bridge.launch_configuration()
    records = []
    for label, identifier in (("a", a), ("b", b)):
        session = bridge_request(configuration, "/ios07/session", {
            "bridge_id": bridge.bridge_id, "character_id": base["character_id"], "conversation_id": identifier})
        common = {key: session[key] for key in ("bridge_id", "core_generation", "character_id", "conversation_id")}
        operation = "ios07-seed-" + label + "-" + uuid.uuid4().hex
        text = f"ios07 seed {label} · 同角色独立会话 {label.upper()}"
        body = {**common, "operation": operation}
        reply = bridge_request(configuration, "/ios04/submit", {**body, "text": text})
        deadline = time.monotonic() + 12
        while reply["operation"]["turn_state"] not in ("completed", "cancelled", "failed", "unknown"):
            if time.monotonic() >= deadline:
                raise RuntimeError("Conversation HTTP seed did not settle")
            time.sleep(0.025)
            reply = bridge_request(configuration, "/ios04/snapshot", body)
        row = reply["operation"]
        if row["turn_state"] != "completed" or row["response"] != "mock reply":
            raise RuntimeError("Conversation HTTP seed did not complete through Core")
        records.append({"operation": operation, "turn_id": row["turn_id"],
                        **{key: session[key] for key in AUTHORITY_FIELDS}, "label": label,
                        "input_sha256": digest(text), "response_sha256": digest(row["response"])})
    cards = {name: bridge._rpc("conversation_manage_get", **{**base, "conversation_id": identifier})
             for name, identifier in (("a", a), ("b", b))}
    fixture = {"protocol": 1, "bridge_id": bridge.bridge_id, **{key: base[key] for key in ("owner_id", "character_id")},
               "conversation_a_id": a, "conversation_b_id": b, "untitled_id": untitled,
               "archived_id": archived["conversation_id"], "foreign_character_id": foreign["character_id"],
               "foreign_conversation_id": foreign["conversation_id"], "active_count": ACTIVE_CONVERSATIONS,
               "seed_operations": [record["operation"] for record in records],
               "selection_read_start": len(bridge._selection_reads)}
    for name, card in cards.items():
        fixture["conversation_" + name + "_number"] = card["number"]
        fixture["conversation_" + name + "_display_title"] = card["title"] or f"会话 {card['number']}"
    return fixture, records


def build_conversation_oracle(database, scope, *, bridge_id, generations):
    """Use a separate read-only SQL projection, never response IDs as expected IDs."""
    database.execute("BEGIN")
    try:
        records = []
        for row in database.execute(ORACLE_SQL):
            item = dict(row)
            item["title_sha256"] = digest(item.pop("title"))
            item["display_name_sha256"] = digest(item.pop("display_name"))
            records.append(item)
        if database.total_changes:
            raise RuntimeError("Conversation oracle must remain read-only")
        active = [row["conversation_id"] for row in records if row["owner_id"] == scope["owner_id"]
                  and row["character_id"] == scope["character_id"] and row["state"] == "active"]
        return {"protocol": 1, "source": "independent read-only SQLite conversation query",
                "sql_sha256": hashlib.sha256(ORACLE_SQL.encode()).hexdigest(), "database_changes": 0,
                "bridge_id": bridge_id, "core_generations": sorted(generations),
                "owner_id": scope["owner_id"], "character_id": scope["character_id"],
                "active_ids": active, "conversations": records}
    finally:
        database.rollback()


def capture_conversation_oracle(bridge, output):
    path = bridge._state / "core.sqlite" if bridge._state is not None else None
    if path is None or not path.is_file():
        raise RuntimeError("Conversation fixture lacks its own SQLite authority")
    database = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    database.row_factory = sqlite3.Row
    try:
        audit = bridge.audit()
        oracle = build_conversation_oracle(database, audit["scope"], bridge_id=audit["bridge_id"],
                                           generations=audit["core_generations"])
        oracle["search_oracles"] = []
        for identifier in sorted({read["conversation_id"] for read in audit.get("search_reads", [])}):
            reads = [read for read in audit["search_reads"] if read["conversation_id"] == identifier]
            oracle["search_oracles"].append(build_search_oracle(
                database, {**audit["scope"], "conversation_id": identifier}, reads, bridge._search_queries,
                bridge_id=audit["bridge_id"], generations=audit["core_generations"]))
    finally:
        database.close()
    _write(output, oracle)
    return oracle


def verify_conversation_fixture(audit, fixture, seeds, oracle, *, dropped=False):
    verify_core_audit(audit, expected_submissions=3 if dropped else 4, dropped=dropped)
    if (fixture.get("protocol") != 1 or fixture.get("bridge_id") != audit.get("bridge_id")
            or any(fixture.get(key) != audit["scope"][key] for key in ("owner_id", "character_id"))
            or fixture.get("conversation_a_id") != audit["scope"]["conversation_id"]):
        raise RuntimeError("Conversation fixture belongs to another authority")
    if (oracle.get("protocol") != 1 or oracle.get("bridge_id") != audit["bridge_id"]
            or oracle.get("source") != "independent read-only SQLite conversation query"
            or oracle.get("database_changes") != 0
            or oracle.get("sql_sha256") != hashlib.sha256(ORACLE_SQL.encode()).hexdigest()
            or set(oracle.get("core_generations", [])) != set(audit["core_generations"])
            or any(oracle.get(key) != audit["scope"][key] for key in ("owner_id", "character_id"))):
        raise RuntimeError("Conversation oracle does not belong to this stage's SQLite")
    rows = oracle.get("conversations", [])
    ids = [row["conversation_id"] for row in rows]
    if ids != sorted(set(ids)):
        raise RuntimeError("Conversation oracle identities are duplicated or unordered")
    active = [row["conversation_id"] for row in rows if row["owner_id"] == fixture["owner_id"]
              and row["character_id"] == fixture["character_id"] and row["state"] == "active"]
    if active != oracle.get("active_ids") or len(active) != ACTIVE_CONVERSATIONS:
        raise RuntimeError("Conversation fixture must have eighteen actual active same-character conversations")
    by_id = {row["conversation_id"]: row for row in rows}
    a, b = fixture["conversation_a_id"], fixture["conversation_b_id"]
    if (a == b or a not in active or b not in active or b not in active[-2:]
            or by_id[a]["title_sha256"] is None or by_id[a]["title_sha256"] != by_id[b]["title_sha256"]
            or fixture["untitled_id"] not in active or by_id[fixture["untitled_id"]]["title_sha256"] is not None
            or by_id.get(fixture["archived_id"], {}).get("state") != "archived"
            or by_id.get(fixture["foreign_conversation_id"], {}).get("character_id") != fixture["foreign_character_id"]
            or fixture["foreign_character_id"] == fixture["character_id"]):
        raise RuntimeError("Conversation fixture omitted same-title, untitled, archived, foreign, or second-page coverage")
    audited = {row["conversation_id"]: row for row in audit.get("conversations", [])}
    if set(audited) != set(by_id) or any(any(audited[key].get(field) != value for field, value in row.items())
                                       for key, row in by_id.items()):
        raise RuntimeError("Independent conversation oracle differs from bridge SQLite audit")
    for prefix in ("conversation", "selection"):
        if (audit.get(prefix + "_reads_truncated") is not False
                or audit.get(prefix + "_reads_match_ledger") is not True or not audit.get(prefix + "_reads")):
            raise RuntimeError("Conversation directory/session response ledger is incomplete")
    operations = {row["id"]: row for row in audit["operations"]}
    seed_ids = {seed.get("operation") for seed in seeds}
    if len(seeds) != 2 or len(seed_ids) != 2 or seed_ids != set(fixture.get("seed_operations", [])):
        raise RuntimeError("Conversation fixture needs two distinct actual HTTP seed operations")
    if {seed["conversation_id"] for seed in seeds} != {a, b}:
        raise RuntimeError("Conversation seeds were not independently admitted to A and B")
    start = fixture.get("selection_read_start")
    if (type(start) is not int or start != 2 or len(audit["selection_reads"]) < start
            or any(read.get("route") != "/ios07/session"
                   or any(read.get(key) != seed[key] for key in AUTHORITY_FIELDS)
                   for read, seed in zip(audit["selection_reads"][:start], seeds))):
        raise RuntimeError("Conversation seed handshake checkpoint does not match its two actual seed sessions")
    for seed in seeds:
        row = operations.get(seed["operation"], {})
        if (row.get("turn_state") != "completed"
                or any(row.get(key) != seed[key] for key in (*SCOPE_FIELDS, "turn_id", "input_sha256", "response_sha256"))):
            raise RuntimeError("Conversation seed differs from its durable scoped operation")
    added = [row for identifier, row in operations.items() if identifier not in seed_ids]
    if (sorted(row["turn_state"] for row in added) != (["cancelled"] if dropped else ["completed", "completed"])
            or {row["conversation_id"] for row in added} != ({a} if dropped else {a, b})):
        raise RuntimeError("New conversation operations have incorrect terminal states or target scopes")
    for row in operations.values():
        terminal = [item for item in audit["history"] if item["operation"] == row["id"] and item["kind"] == "terminal"]
        if len(terminal) != 1 or terminal[0]["state"] != row["turn_state"]:
            raise RuntimeError("Conversation operation has no unique matching terminal history record")


def _integer(value, minimum=0):
    return type(value) is int and minimum <= value < 2 ** 64


def _no_secrets(value):
    if isinstance(value, dict):
        if {"token", "signature", "target", "cursor", "next_cursor", "older", "newer", "opaqueJSON"} & value.keys():
            raise RuntimeError("Conversation receipt contains a private token or cursor")
        for child in value.values():
            _no_secrets(child)
    elif isinstance(value, list):
        for child in value:
            _no_secrets(child)


def _scope(record, audit, oracle):
    if (not isinstance(record, dict) or record.get("bridge_id") != audit["bridge_id"]
            or record.get("core_generation") not in audit["core_generations"]
            or any(record.get(key) != audit["scope"][key] for key in ("owner_id", "character_id"))
            or record.get("conversation_id") not in oracle["active_ids"]):
        raise RuntimeError("Conversation observation belongs to another authority, character, or inactive conversation")


def _item(item):
    if (not isinstance(item, dict) or set(item) != set(ITEM_FIELDS) | {"title"}
            or item["state"] != "active" or item["title"] is not None and not isinstance(item["title"], str)
            or any(not _integer(item.get(key), 0 if key == "created_at" else 1)
                   for key in ("number", "version", "created_at", "metadata_revision"))):
        raise RuntimeError("Invalid actual conversation item metadata")
    return {**{key: item[key] for key in ITEM_FIELDS}, "title_sha256": digest(item["title"])}


def verify_directory_records(records, audit, oracle):
    if not isinstance(records, list) or not records:
        raise RuntimeError("Missing independently observed directory pages")
    joined = []
    for record in records:
        _no_secrets(record)
        _scope(record, audit, oracle)
        if (not _integer(record.get("request_count"), 1) or not _integer(record.get("applied_lease"), 1)
                or type(record.get("has_next")) is not bool or "after" not in record):
            raise RuntimeError("Directory receipt omitted actual request/lease/continuation evidence")
        page = record.get("conversations", {})
        if set(page) != {"parent", "items"} or not isinstance(page["items"], list) or len(page["items"]) > 16:
            raise RuntimeError("Directory receipt exceeds its bounded page or has unexpected fields")
        parent = page["parent"]
        if (set(parent) != {"display_name", "state", "permission_version"} or parent["state"] != "active"
                or not _integer(parent["permission_version"], 1)):
            raise RuntimeError("Directory parent differs from the active character")
        safe_parent = {"display_name_sha256": digest(parent["display_name"]),
                       "state": parent["state"], "permission_version": parent["permission_version"]}
        items = [_item(item) for item in page["items"]]
        ids = [item["conversation_id"] for item in items]
        if ids != sorted(set(ids)) or any(identifier not in oracle["active_ids"] for identifier in ids):
            raise RuntimeError("Directory page has duplicate, unordered, archived, or foreign identities")
        matching = [read for read in audit["conversation_reads"]
                    if all(read.get(key) == record[key] for key in AUTHORITY_FIELDS)
                    and read.get("parent") == safe_parent and read.get("items") == items
                    and bool(read.get("next_cursor")) == record["has_next"]
                    and (read.get("next_cursor") or {}).get("after") == record["after"]]
        if not matching:
            raise RuntimeError("Directory observation did not match an actual response from this UI/network bridge")
        for read in matching:
            after = (read.get("request_cursor") or {}).get("after", "")
            eligible = [identifier for identifier in oracle["active_ids"] if identifier > after]
            if ids == eligible[:16] and record["has_next"] == (len(eligible) > 16):
                break
        else:
            raise RuntimeError("Directory response omitted or invented eligible SQLite conversations")
        joined.append({"scenario": record.get("scenario"), "conversation_ids": ids,
                       "item_count": len(ids), "sqlite_matches": True})
    return joined


def _initial_traversal(records, oracle):
    initial = [record for record in records if record.get("scenario", "").startswith("initial-")]
    if ([record.get("scenario") for record in initial] != ["initial-0", "initial-1"]
            or [len(record["conversations"]["items"]) for record in initial] != [16, 2]
            or [item["conversation_id"] for record in initial for item in record["conversations"]["items"]]
            != oracle["active_ids"] or not initial[0]["has_next"] or initial[1]["has_next"]
            or initial[0]["request_count"] >= initial[1]["request_count"]
            or initial[0]["applied_lease"] >= initial[1]["applied_lease"]):
        raise RuntimeError("Directory did not traverse all eighteen actual conversations as 16/2 without duplicates")


def verify_session_records(records, audit, oracle, *, native=True, after_index=0):
    if not isinstance(records, list) or not records:
        raise RuntimeError("Missing independently observed selected sessions")
    if not _integer(after_index) or after_index > len(audit["selection_reads"]):
        raise RuntimeError("Invalid post-seed session response checkpoint")
    reads = audit["selection_reads"][after_index:]
    position, previous = 0, None
    for record in records:
        _no_secrets(record)
        _scope(record, audit, oracle)
        if native and not _integer(record.get("applied_lease")):
            raise RuntimeError("Selected session omitted its actual binding lease")
        if not isinstance(record.get("display_name"), str):
            raise RuntimeError("Selected session omitted its observed display name")
        if record.get("scenario") == "home-b":
            # A foreground terminal reconciliation is an operation snapshot,
            # not another session handshake. It can retain only the immediately
            # observed binding; every actual selection/reconnect consumes a new
            # ordered response below.
            if (previous is None or any(previous[key] != record[key] for key in AUTHORITY_FIELDS)
                    or previous["display_name"] != record["display_name"]):
                raise RuntimeError("Home session observation replaced its previous actual binding")
            previous = record
            continue
        route = "/ios04/session" if record.get("scenario") == "initial-a" else "/ios07/session"
        matching = next((index for index in range(position, len(reads))
                         if reads[index].get("route") == route
                         and all(reads[index].get(key) == record[key] for key in AUTHORITY_FIELDS)
                         and reads[index].get("display_name_sha256") == digest(record["display_name"])), None)
        if matching is None:
            raise RuntimeError("Selected session does not match an actual handshake and its SQLite authority")
        position, previous = matching + 1, record
    return [{"scenario": record.get("scenario"), "conversation_id": record["conversation_id"],
             "sqlite_matches": True} for record in records]


def verify_operations(records, audit, seeds, oracle):
    seed_ids = {row["operation"] for row in seeds}
    rows = {row["id"]: row for row in audit["operations"] if row["id"] not in seed_ids}
    if (not isinstance(records, list) or len(records) != len(rows)
            or {record.get("operation") for record in records} != set(rows)):
        raise RuntimeError("Observed new operation set differs from this bridge's SQLite")
    for record in records:
        _scope(record, audit, oracle)
        row = rows[record["operation"]]
        expected_phase = "interrupted" if row["turn_state"] == "cancelled" else "completed"
        if (type(record.get("submission_count")) is not int or record["submission_count"] != 1
                or record.get("phase") != expected_phase
                or any(record.get(key) != row[key] for key in (*SCOPE_FIELDS, "turn_id"))
                or not isinstance(record.get("submitted_text"), str)
                or digest(record["submitted_text"]) != row["input_sha256"]
                or digest(record.get("response")) != row["response_sha256"]):
            raise RuntimeError("Observed operation scope, identity, content, or terminal state differs from SQLite")


def _view(audit, identifier):
    operations = [row for row in audit["operations"] if row["conversation_id"] == identifier]
    ids = {row["id"] for row in operations}
    return {**audit, "scope": {**audit["scope"], "conversation_id": identifier},
            "operations": operations, "history": [row for row in audit["history"] if row["operation"] in ids],
            **{key: [row for row in audit.get(key, []) if row["conversation_id"] == identifier]
               for key in ("history_reads", "search_reads", "location_reads")}}


def verify_scoped_readers(receipt, audit, oracle, fixture):
    required = {fixture["conversation_a_id"], fixture["conversation_b_id"]}
    history, searches = receipt.get("history_pages", []), receipt.get("searches", [])
    if {record.get("conversation_id") for record in history} != required or {record.get("conversation_id") for record in searches} != required:
        raise RuntimeError("Selection evidence omitted actual history/search observations for A or B")
    if audit.get("search_reads_match_ledger") is not True or audit.get("search_reads_truncated") is not False:
        raise RuntimeError("Selected conversation search response ledger is incomplete or differs from SQLite")
    scoped_oracles = {}
    observed_scopes = {read["conversation_id"] for read in audit.get("search_reads", [])}
    for value in oracle.get("search_oracles", []):
        queries = value.get("queries", [])
        identities = {query.get("conversation_id") for query in queries}
        if (not queries or len(identities) != 1 or not identities <= observed_scopes
                or next(iter(identities)) in scoped_oracles):
            raise RuntimeError("Search oracle omitted, duplicated, or mixed its conversation authority")
        identifier = next(iter(identities))
        view = _view(audit, identifier)
        _verify_scoped_search_oracle(value, view)
        scoped_oracles[identifier] = value
    if set(scoped_oracles) != observed_scopes:
        raise RuntimeError("Search oracle omitted an actually observed conversation")
    joined = {"history": [], "searches": []}
    for record in history:
        _scope(record, audit, oracle)
        joined["history"].extend(verify_history_pages([record], _view(audit, record["conversation_id"])))
    for record in searches:
        _scope(record, audit, oracle)
        matching = scoped_oracles.get(record["conversation_id"])
        if matching is None:
            raise RuntimeError("Missing independent literal oracle for selected conversation search")
        # These fixtures contain at most two matching messages per conversation.
        # Require the actual first request through the complete final batch, not
        # merely that a plausible subset occurs in both response and audit.
        joined["searches"].append(verify_search_traversal([record], _view(audit, record["conversation_id"]), matching))
    return joined


def verify_original_location(receipt, audit, oracle, conversation_a):
    locations = receipt.get("locations", [])
    search_a = next(record for record in receipt["searches"] if record["conversation_id"] == conversation_a)
    hit = next(iter(search_a["search"]["items"]), {})
    if (not isinstance(locations, list) or len(locations) != 1
            or locations[0].get("conversation_id") != conversation_a
            or locations[0].get("selected_message_id") != hit.get("message_id")
            or locations[0].get("query") != search_a["query"]
            or locations[0].get("speaker") != search_a["speaker"]
            or locations[0].get("location", {}).get("page", {}).get("as_of") != search_a["search"]["as_of"]
            or audit.get("location_reads_match_ledger") is not True or audit.get("location_reads_truncated") is not False):
        raise RuntimeError("Native original did not match the selected A search hit and complete SQLite location ledger")
    _scope(locations[0], audit, oracle)
    return verify_location_records(locations, _view(audit, conversation_a))


def _verify_scoped_search_oracle(oracle, audit):
    if (type(oracle.get("protocol")) is not int or oracle["protocol"] != 1
            or oracle.get("source") != "independent read-only SQLite literal query"
            or type(oracle.get("database_changes")) is not int or oracle["database_changes"] != 0
            or oracle.get("sql_sha256") != hashlib.sha256(SEARCH_ORACLE_SQL.encode()).hexdigest()
            or oracle.get("bridge_id") != audit["bridge_id"]
            or oracle.get("core_generations") != sorted(audit["core_generations"])):
        raise RuntimeError("Scoped search oracle lacks its actual read-only SQL and bridge/generation provenance")
    ledger = {row["seq"]: row for row in audit["history"]}
    keys = set()
    for query in oracle["queries"]:
        if (any(query.get(key) != audit["scope"][key] for key in SCOPE_FIELDS)
                or not _integer(query.get("as_of")) or query.get("speaker") not in ("all", "user", "assistant")
                or not isinstance(query.get("items"), list)):
            raise RuntimeError("Scoped search oracle contains a foreign query or invalid snapshot")
        key = (query.get("query_sha256"), query["speaker"], query["as_of"])
        if key in keys:
            raise RuntimeError("Scoped search oracle duplicated a query snapshot")
        keys.add(key)
        sequences = [item.get("seq") for item in query["items"]]
        if (any(not _integer(seq, 1) or seq > query["as_of"] for seq in sequences)
                or sequences != sorted(set(sequences), reverse=True)):
            raise RuntimeError("Scoped search oracle identities are unordered, duplicated, or outside the snapshot")
        for item in query["items"]:
            row = ledger.get(item["seq"], {})
            if (item.get("conversation_id") != audit["scope"]["conversation_id"]
                    or any(item.get(field) != row.get(field) for field in
                           ("message_id", "operation", "turn_id", "source_event_id", "kind", "content_sha256"))):
                raise RuntimeError("Scoped search oracle identity/content differs from its own SQLite audit")
    observed = {(row["query_sha256"], row["speaker"], row["as_of"]) for row in audit["search_reads"]}
    if not observed or keys != observed:
        raise RuntimeError("Scoped search oracle omitted or added an actual query snapshot")


def _all_true(value, keys):
    return isinstance(value, dict) and set(value) == set(keys) and all(item is True for item in value.values())


def _named(records, names):
    found = {record.get("scenario"): record for record in records}
    if len(found) != len(records) or any(name not in found for name in names):
        raise RuntimeError("Native conversation evidence duplicated or omitted an action")
    return found


def _same_nonempty(values, names):
    selected = [values.get(name) for name in names]
    if not selected or not isinstance(selected[0], str) or not selected[0] or any(item != selected[0] for item in selected):
        raise RuntimeError("Native conversation draft was lost, replaced, or omitted")


def verify_conversation_native_receipt(receipt, audit, fixture, seeds, oracle):
    scenario = receipt.get("scenario")
    if receipt.get("protocol") != 1 or scenario not in NATIVE_SCENARIOS:
        raise RuntimeError("Unexpected IOS-07 native attachment")
    _no_secrets(receipt)
    dropped = scenario == "conversation-native-active"
    verify_conversation_fixture(audit, fixture, seeds, oracle, dropped=dropped)
    directory = verify_directory_records(receipt.get("directory"), audit, oracle)
    _initial_traversal(receipt["directory"], oracle)
    sessions = verify_session_records(receipt.get("sessions"), audit, oracle,
                                      after_index=fixture["selection_read_start"])
    verify_operations(receipt.get("operations"), audit, seeds, oracle)
    a, b = fixture["conversation_a_id"], fixture["conversation_b_id"]
    checks = receipt.get("checks", {})
    if dropped:
        named = _named(receipt["sessions"], ("initial-a", "selected-b", "returned-a"))
        expected = {"initial-a": a, "selected-b": b, "returned-a": a}
        if not _all_true(checks.get("blocked"), ("unknown", "active", "offline")):
            raise RuntimeError("Unknown, active, or offline selection blocking was not observed")
        operations = checks.get("original_operation", {})
        actual = receipt["operations"][0]["operation"]
        if set(operations) != {"before", "after_reconnect", "after_home", "after_cancel"} or any(value != actual for value in operations.values()):
            raise RuntimeError("Recovery or cancellation replaced the original operation")
        drafts = checks.get("drafts", {})
        _same_nonempty(drafts, ("before", "after_reconnect", "after_home", "after_return"))
        if drafts.get("after_append") != drafts["before"] + " kept":
            raise RuntimeError("Recovered conversation draft was not actually appended")
        reader_report = None
    else:
        named = _named(receipt["sessions"], ("initial-a", "selected-b", "returned-a", "returned-b", "reconnected-b", "home-b"))
        expected = {"initial-a": a, "selected-b": b, "returned-a": a,
                    "returned-b": b, "reconnected-b": b, "home-b": b}
        drafts = checks.get("drafts", {})
        _same_nonempty(drafts, ("a_before", "a_restored"))
        _same_nonempty(drafts, ("b_before", "b_restored"))
        if drafts["a_before"] == drafts["b_before"]:
            raise RuntimeError("Native A/B draft isolation was not exercised")
        _same_nonempty(drafts, ("next_before_reconnect", "next_after_reconnect", "next_after_home"))
        same = checks.get("same_id", {})
        if (set(same) != {"before_lease", "after_lease"} or not _integer(same.get("before_lease"))
                or same["before_lease"] != same.get("after_lease")):
            raise RuntimeError("Selecting the current conversation replaced its binding")
        if not _all_true(checks.get("cleared_readers"), ("history", "search_results", "search_location")):
            raise RuntimeError("Cross-conversation history/search reader retirement was not observed")
        operation_b = next(record["operation"] for record in receipt["operations"] if record["conversation_id"] == b)
        if checks.get("original_operation") != {"after_reconnect": operation_b, "after_home": operation_b}:
            raise RuntimeError("Reconnect or Home did not preserve the original B operation")
        reader_report = verify_scoped_readers(receipt, audit, oracle, fixture)
        reader_report["locations"] = verify_original_location(receipt, audit, oracle, a)
    leases = receipt.get("recovery_leases", {})
    keys = ("before_reconnect", "after_reconnect", "after_home")
    if set(leases) != set(keys) or any(not _integer(leases[key], 1) for key in keys) or not leases[keys[0]] < leases[keys[1]] < leases[keys[2]]:
        raise RuntimeError("Conversation recovery lacks distinct successful operation responses")
    if any(named[name]["conversation_id"] != identifier for name, identifier in expected.items()):
        raise RuntimeError("Native selected/reconnected conversation order differs from the intended explicit selections")
    if not named["initial-a"]["applied_lease"] < named["selected-b"]["applied_lease"] < named["returned-a"]["applied_lease"]:
        raise RuntimeError("Native selection did not apply new binding leases")
    if not dropped and (named["returned-b"]["applied_lease"] <= named["returned-a"]["applied_lease"]
                        or named["returned-b"]["applied_lease"] != named["reconnected-b"]["applied_lease"]
                        or named["returned-b"]["applied_lease"] != named["home-b"]["applied_lease"]):
        raise RuntimeError("Reconnect or Home replaced the selected B binding")
    return {"scenario": scenario, "directory": directory, "sessions": sessions,
            "operations": len(receipt["operations"]), "readers": reader_report,
            "recovery_leases": leases, "sqlite_matches_native": True}


def verify_conversation_probe(result, runtime):
    if result.get("status") != "passed":
        raise RuntimeError("Swift conversation probe did not pass")
    reports = []
    for key, name, dropped in (("normal", "normal", False), ("dropped", "dropped-response", True)):
        folder = Path(runtime) / name
        load = lambda filename: json.loads((folder / filename).read_text())
        audit, fixture, seeds, oracle = (load(filename) for filename in
                                        ("audit.json", "fixture.json", "seeds.json", "conversation-oracle.json"))
        receipt = result.get(key, {})
        _no_secrets(receipt)
        verify_conversation_fixture(audit, fixture, seeds, oracle, dropped=dropped)
        pages = verify_directory_records(receipt.get("directory"), audit, oracle)
        _initial_traversal(receipt["directory"], oracle)
        sessions = verify_session_records(receipt.get("sessions"), audit, oracle, native=False,
                                          after_index=fixture["selection_read_start"])
        verify_operations(receipt.get("operations"), audit, seeds, oracle)
        if dropped:
            if (not _all_true(receipt.get("blocked"), ("unknown", "active", "offline"))
                    or receipt.get("original_operation") != receipt["operations"][0]["operation"]):
                raise RuntimeError("Network recovery did not retain and block the original operation")
            leases = receipt.get("recovery_leases", {})
            keys = ("before_reconnect", "after_reconnect", "after_home")
            if set(leases) != set(keys) or any(not _integer(leases[key], 1) for key in keys) or not leases[keys[0]] < leases[keys[1]] < leases[keys[2]]:
                raise RuntimeError("Network recovery lacked distinct successful responses")
            named = _named(receipt["sessions"], ("initial-a", "selected-b"))
        else:
            verify_scoped_readers(receipt, audit, oracle, fixture)
            expected = [{"scenario": scenario, "status": status, "code": code} for scenario, status, code in (
                ("wrong-character", 403, "scope_mismatch"), ("stale-generation", 409, "stale_core"),
                ("permission-cursor", 409, "invalid_cursor"), ("archived-session", 409, "archived"),
                ("foreign-session", 403, "scope_mismatch"))]
            if receipt.get("negative_requests") != expected:
                raise RuntimeError("Swift directory/session probe omitted an actual HTTP rejection")
            counts = audit.get("request_counts", {})
            if (counts.get("/ios07/conversations:403", 0) < 1 or counts.get("/ios07/conversations:409", 0) < 2
                    or counts.get("/ios07/session:403", 0) < 1 or counts.get("/ios07/session:409", 0) < 1):
                raise RuntimeError("Conversation rejection receipts did not reach this bridge")
            named = _named(receipt["sessions"], ("initial-a", "selected-b", "reconnected-b", "home-b", "returned-a"))
            if (any(named[label]["conversation_id"] != fixture["conversation_b_id"] for label in ("reconnected-b", "home-b"))
                    or named["returned-a"]["conversation_id"] != fixture["conversation_a_id"]):
                raise RuntimeError("Network reconnect/Home/default return mixed selected conversations")
            b_operation = next(row["operation"] for row in receipt["operations"]
                               if row["conversation_id"] == fixture["conversation_b_id"])
            if receipt.get("reconnected_operation") != b_operation:
                raise RuntimeError("B reconnect replaced its actual operation")
        if (named["initial-a"]["conversation_id"] != fixture["conversation_a_id"]
                or named["selected-b"]["conversation_id"] != fixture["conversation_b_id"]):
            raise RuntimeError("Network explicit selection did not choose fixture A then B")
        reports.append({"name": name, "pages": pages, "sessions": sessions,
                        "operation_count": audit["operation_count"], "sqlite_matches_swift": True})
    return reports


@contextmanager
def conversation_bridges(output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    instances, interrupted = [], False
    report = {"source": "independent-m0-host-core", "adapter": "mock", "status": "running"}
    try:
        with ExitStack() as stack:
            values = {}
            for name, dropped in (("normal", False), ("dropped-response", True)):
                folder = output / name
                bridge = stack.enter_context(CoreBridge(output_directory=folder, multi_conversation=True))
                fixture, seeds = seed_conversations(bridge)
                _write(folder / "fixture.json", fixture)
                _write(folder / "seeds.json", seeds)
                instances.append((name, bridge, fixture, seeds, dropped))
                if dropped:
                    bridge.arm_drop_submit_response()
                prefix = "AETHERIA_CORE_CONVERSATIONS_DROP" if dropped else "AETHERIA_CORE_CONVERSATIONS"
                values[prefix + "_CONFIG"] = json.dumps(bridge.launch_configuration(), ensure_ascii=True)
                values[prefix + "_FIXTURE"] = json.dumps(fixture, ensure_ascii=True)
            try:
                yield values
            finally:
                for name, bridge, *_ in instances:
                    capture_conversation_oracle(bridge, output / name / "conversation-oracle.json")
    except BaseException:
        interrupted = True
        raise
    finally:
        results, failures = [], []
        for name, bridge, fixture, seeds, dropped in instances:
            try:
                audit = bridge.audit()
                oracle = json.loads((output / name / "conversation-oracle.json").read_text())
                verify_conversation_fixture(audit, fixture, seeds, oracle, dropped=dropped)
                results.append({"name": name, "operation_count": audit["operation_count"],
                                "history_rows": len(audit["history"]), "audit": name + "/audit.json",
                                "oracle": name + "/conversation-oracle.json", "cleanup": audit["cleanup"]})
            except (RuntimeError, ValueError, KeyError, TypeError, OSError) as error:
                failures.append(str(error))
        passed = not interrupted and not failures and len(instances) == 2
        report.update(status="passed" if passed else "failed", evidence_verified=passed,
                      bridges=results, errors=failures, native_receipts="require two XCResult attachments and reconciliation")
        _write(output / "summary.json", report)
        if failures and not interrupted:
            raise RuntimeError("Conversation fixture evidence or cleanup failed: " + "; ".join(failures))


def extract_native(export_directory, output_directory):
    """Read already exported XCResult attachment bytes; never synthesize receipts."""
    found = {}
    for path in sorted(Path(export_directory).rglob("*")):
        if not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
            continue
        try:
            raw = path.read_bytes()
            value = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeError, OSError):
            continue
        scenario = value.get("scenario") if isinstance(value, dict) else None
        if scenario not in NATIVE_SCENARIOS:
            continue
        if scenario in found:
            raise RuntimeError("Duplicate native conversation attachment in XCResult export")
        found[scenario] = (raw, path)
    if set(found) != set(NATIVE_SCENARIOS):
        raise RuntimeError("XCResult export lacks one or both native conversation attachments")
    destination = Path(output_directory)
    destination.mkdir(parents=True, exist_ok=True)
    for name, (raw, _) in found.items():
        (destination / (name + ".json")).write_bytes(raw)
    _write(destination / "conversation-attachments.json", {name: {"source": str(path), "utf8_bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest()} for name, (raw, path) in found.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    extract = commands.add_parser("extract-native")
    extract.add_argument("--export-directory", type=Path, required=True)
    extract.add_argument("--output-directory", type=Path, required=True)
    verify = commands.add_parser("verify-native")
    verify.add_argument("--runtime", type=Path, required=True)
    verify.add_argument("--receipts", type=Path, nargs=2, required=True)
    verify.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "extract-native":
        extract_native(args.export_directory, args.output_directory)
        return
    receipts = [json.loads(path.read_text()) for path in args.receipts]
    if {row.get("scenario") for row in receipts} != set(NATIVE_SCENARIOS):
        raise RuntimeError("Expected one selection and one active native receipt")
    joined = []
    for receipt in receipts:
        folder = args.runtime / NATIVE_SCENARIOS[receipt["scenario"]]
        load = lambda name: json.loads((folder / name).read_text())
        joined.append(verify_conversation_native_receipt(receipt, load("audit.json"), load("fixture.json"),
                                                       load("seeds.json"), load("conversation-oracle.json")))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    _write(args.output, {"status": "passed", "source": "UI XCResult to each UI bridge's own SQLite", "receipts": joined})
    print("IOS-07 native conversation receipts match their UI-stage SQLite authorities")


if __name__ == "__main__":
    main()
