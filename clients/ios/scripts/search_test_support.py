"""Independent IOS-06 search fixtures and response-to-SQLite reconciliation."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import time
import uuid

from core_test_support import CoreBridge, verify_core_audit
from history_test_support import bridge_request, digest, verify_history_operations


SEED_OPERATIONS = 70
EXPECTED_NEW_OPERATIONS = 2
LITERAL_QUERY = "literal%_\\🙂 e\u0301"
SCOPE_FIELDS = ("owner_id", "character_id", "conversation_id")
SEARCH_ITEM_FIELDS = ("seq", "message_id", "operation", "turn_id", "conversation_id",
                      "kind", "occurred_at", "number", "state", "lifecycle")
HISTORY_ITEM_FIELDS = ("seq", "operation", "turn_id", "kind", "state", "source_event_id", "message_id")
ORACLE_SQL = """
    SELECT e.history_seq AS seq,e.message_id,e.operation,e.turn_id,e.conversation_id,
           e.source_event_id,h.kind,h.content
    FROM experience_sources e JOIN conversation_history h ON h.seq=e.history_seq
    WHERE e.owner_id=? AND e.character_id=? AND e.conversation_id=?
      AND e.message_id IS NOT NULL AND e.history_seq<=?
      AND h.kind IN ('user','assistant') AND (?='all' OR h.kind=?)
      AND h.content IS NOT NULL
      AND instr(CAST(h.content AS BLOB),CAST(? AS BLOB))>0
    ORDER BY e.history_seq DESC
"""


def seed_search(bridge):
    """Create all messages through real submit; the oldest has the sparse term."""
    configuration = bridge.launch_configuration()
    session = bridge_request(configuration, "/ios04/session")
    common = {key: session[key] for key in
              ("bridge_id", "core_generation", "character_id", "conversation_id")}
    records = []
    for index in range(SEED_OPERATIONS):
        operation = f"ios06-seed-{index:02d}-{uuid.uuid4().hex}"
        text = f"ios06 synthetic search {index:02d} · 合成搜索 · {LITERAL_QUERY}"
        if index == 0:
            text += " · ios06 oldest"
        body = {**common, "operation": operation}
        reply = bridge_request(configuration, "/ios04/submit", {**body, "text": text})
        deadline = time.monotonic() + 12
        while reply["operation"]["turn_state"] not in ("completed", "cancelled", "failed", "unknown"):
            if time.monotonic() >= deadline:
                raise RuntimeError("Search seed did not settle through the actual Core")
            time.sleep(0.025)
            reply = bridge_request(configuration, "/ios04/snapshot", body)
        row = reply["operation"]
        if row["turn_state"] != "completed" or row["response"] != "mock reply":
            raise RuntimeError("Search seed did not produce the actual completed reply")
        records.append({"operation": operation, "turn_id": row["turn_id"],
                        "input_sha256": digest(text), "response_sha256": digest("mock reply")})
    return records


def build_search_oracle(database, scope, reads, queries, *, bridge_id, generations):
    """Read SQLite independently of Core's search/summary implementation.

    The owned fixture supplies normalized queries from its private in-memory
    request capture. Only their hashes and matching durable identities leave
    this reader. No SQL writes, Core search calls, or response IDs seed expected
    results.
    """
    expected = []
    seen = set()
    database.execute("BEGIN")
    try:
        for read in reads:
            key = (read["query_sha256"], read["speaker"], read["as_of"])
            if key in seen:
                continue
            seen.add(key)
            query = queries.get(key[0])
            if not isinstance(query, str) or digest(query.strip()) != key[0]:
                raise RuntimeError("Missing independently captured search query")
            rows = database.execute(
                ORACLE_SQL, (*[scope[field] for field in SCOPE_FIELDS],
                             key[2], key[1], key[1], query.strip())
            )
            items = []
            for row in rows:
                item = dict(row)
                item["content_sha256"] = digest(item.pop("content"))
                items.append(item)
            expected.append({**scope, "query_sha256": key[0], "speaker": key[1],
                             "as_of": key[2], "items": items})
        if database.total_changes:
            raise RuntimeError("Search oracle must remain read-only")
        return {"protocol": 1, "source": "independent read-only SQLite literal query",
                "bridge_id": bridge_id, "core_generations": sorted(generations),
                "sql_sha256": hashlib.sha256(ORACLE_SQL.encode()).hexdigest(),
                "database_changes": database.total_changes, "queries": expected}
    finally:
        database.rollback()


def capture_search_oracle(bridge, output):
    path = bridge._state / "core.sqlite" if bridge._state is not None else None
    if path is None or not path.is_file():
        raise RuntimeError("Search fixture has no actual SQLite authority")
    database = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    database.row_factory = sqlite3.Row
    try:
        audit = bridge.audit()
        oracle = build_search_oracle(database, audit["scope"], audit["search_reads"],
                                     bridge._search_queries, bridge_id=audit["bridge_id"],
                                     generations=audit["core_generations"])
    finally:
        database.close()
    Path(output).write_text(json.dumps(oracle, indent=2, ensure_ascii=False) + "\n")
    return oracle


def verify_search_fixture(audit, seeds, oracle):
    verify_core_audit(audit, expected_submissions=SEED_OPERATIONS + EXPECTED_NEW_OPERATIONS)
    for prefix in ("search", "location"):
        if (audit.get(prefix + "_reads_truncated") is not False
                or audit.get(prefix + "_reads_match_ledger") is not True
                or not audit.get(prefix + "_reads")):
            raise RuntimeError("Search/location authority evidence is missing or inconsistent")
    seed_ids = {record.get("operation") for record in seeds}
    if len(seeds) != SEED_OPERATIONS or len(seed_ids) != SEED_OPERATIONS:
        raise RuntimeError("Search fixture requires 70 distinct completed HTTP seeds")
    operations = {row["id"]: row for row in audit["operations"]}
    for seed in seeds:
        row = operations.get(seed["operation"], {})
        if (row.get("turn_state") != "completed"
                or any(row.get(key) != seed[key] for key in ("turn_id", "input_sha256", "response_sha256"))):
            raise RuntimeError("Search seed differs from its durable operation")
    added = [row for key, row in operations.items() if key not in seed_ids]
    if sorted(row["turn_state"] for row in added) != ["cancelled", "completed"]:
        raise RuntimeError("Search fixture requires one completed and one cancelled new operation")
    history = audit["history"]
    if len(history) != 215:
        raise RuntimeError("Search fixture must contain its 215 actual history records")
    for row in operations.values():
        terminal = [item for item in history if item["operation"] == row["id"] and item["kind"] == "terminal"]
        if len(terminal) != 1 or terminal[0]["state"] != row["turn_state"]:
            raise RuntimeError("Search fixture terminal records differ from operation states")
    if (oracle.get("protocol") != 1 or oracle.get("bridge_id") != audit["bridge_id"]
            or oracle.get("source") != "independent read-only SQLite literal query"
            or oracle.get("database_changes") != 0
            or oracle.get("sql_sha256") != hashlib.sha256(ORACLE_SQL.encode()).hexdigest()
            or set(oracle.get("core_generations", [])) != set(audit["core_generations"])):
        raise RuntimeError("Search oracle does not belong to this stage's SQLite authority")
    ledger = {row["seq"]: row for row in history}
    keys = set()
    for query in oracle.get("queries", []):
        key = (query["query_sha256"], query["speaker"], query["as_of"])
        if key in keys or any(query.get(field) != audit["scope"][field] for field in SCOPE_FIELDS):
            raise RuntimeError("Search oracle contains duplicate or foreign query snapshots")
        keys.add(key)
        seqs = [item["seq"] for item in query["items"]]
        if seqs != sorted(set(seqs), reverse=True) or any(seq > query["as_of"] for seq in seqs):
            raise RuntimeError("Search oracle sequence is invalid")
        for item in query["items"]:
            actual = ledger.get(item["seq"], {})
            if (any(actual.get(field) != item[field] for field in
                    ("message_id", "operation", "turn_id", "source_event_id", "kind", "content_sha256"))
                    or item["conversation_id"] != audit["scope"]["conversation_id"]):
                raise RuntimeError("Search oracle identity/body differs from SQLite audit")
    observed = {(row["query_sha256"], row["speaker"], row["as_of"]) for row in audit["search_reads"]}
    if not observed or keys != observed:
        raise RuntimeError("Search oracle omitted an actually observed query snapshot")


def _integer(value, minimum=0):
    return type(value) is int and minimum <= value < 2 ** 64


def _scope(record, audit):
    _reject_private_fields(record)
    if (record.get("bridge_id") != audit["bridge_id"]
            or record.get("core_generation") not in audit["core_generations"]
            or any(record.get(key) != audit["scope"][key] for key in SCOPE_FIELDS)):
        raise RuntimeError("Search receipt belongs to another authority or stage")
    if (not isinstance(record.get("query"), str) or not 1 <= len(record["query"]) <= 128
            or record["query"] != record["query"].strip()
            or record.get("speaker") not in ("all", "user", "assistant")
            or not _integer(record.get("applied_lease"), 1)
            or not _integer(record.get("request_count"), 1)):
        raise RuntimeError("Search receipt query, lease, or request count is invalid")


def _reject_private_fields(value):
    if isinstance(value, dict):
        if {"token", "signature", "target", "cursor", "next_cursor", "older", "newer"} & value.keys():
            raise RuntimeError("Public search receipt contains a private token or signed object")
        for child in value.values():
            _reject_private_fields(child)
    elif isinstance(value, list):
        for child in value:
            _reject_private_fields(child)


def _position(value):
    if value is None:
        return None
    if (not isinstance(value, dict) or set(value) != {"as_of", "upper", "offset"}
            or any(not _integer(value[key]) for key in value)
            or value["upper"] > value["as_of"]):
        raise RuntimeError("Search receipt contains an invalid safe continuation position")
    return value


def _search_item(item):
    if (not isinstance(item, dict) or any(key not in item for key in SEARCH_ITEM_FIELDS)
            or not isinstance(item.get("summary"), str) or "target" in item
            or "signature" in item or "title" not in item
            or item["title"] is not None and not isinstance(item["title"], str)
            or item["kind"] not in ("user", "assistant") or not _integer(item["seq"], 1)):
        raise RuntimeError("Invalid or secret-bearing search item receipt")
    return {**{key: item[key] for key in SEARCH_ITEM_FIELDS},
            "title_sha256": digest(item["title"]), "summary_sha256": digest(item["summary"])}


def _search_value(record):
    search = record["search"]
    return {"query_sha256": digest(record["query"]), "speaker": record["speaker"],
            "as_of": search["as_of"], "scanned": search["scanned"],
            "scanned_bytes": search["scanned_bytes"], "next_cursor": _position(search["next_position"]),
            "items": [_search_item(item) for item in search["items"]]}


def verify_search_records(records, audit, oracle):
    if not isinstance(records, list) or not records:
        raise RuntimeError("Missing independently observed search responses")
    ledger = {row["seq"]: row for row in audit["history"]}
    joined = []
    for record in records:
        _scope(record, audit)
        search = record.get("search")
        if (not isinstance(search, dict) or "next_cursor" in search or "next_position" not in search
                or not _integer(search.get("as_of"))
                or not _integer(search.get("scanned")) or search["scanned"] > 128
                or not _integer(search.get("scanned_bytes")) or search["scanned_bytes"] > 256 * 1024
                or not isinstance(search.get("items"), list) or len(search["items"]) > 20):
            raise RuntimeError("Search response exceeds its contract or omitted bounded metadata")
        value = _search_value(record)
        seqs = [item["seq"] for item in value["items"]]
        if seqs != sorted(set(seqs), reverse=True) or any(seq > search["as_of"] for seq in seqs):
            raise RuntimeError("Search response repeated, reordered, or escaped its snapshot")
        expected = _expected_query(oracle, record)
        expected_by_seq = {item["seq"]: item for item in expected["items"]}
        for item in value["items"]:
            actual, match = ledger.get(item["seq"]), expected_by_seq.get(item["seq"])
            if (actual is None or match is None or any(actual.get(field) != item[field] for field in
                    ("message_id", "operation", "turn_id", "kind"))
                    or item["conversation_id"] != audit["scope"]["conversation_id"]):
                raise RuntimeError("Search item did not match literal SQLite search and identity")
        matching = _matching_search_reads(record, audit)
        if not matching:
            raise RuntimeError("Search receipt summary or fields differ from captured HTTP response")
        joined.append({"scenario": record.get("scenario"), "query_sha256": value["query_sha256"],
                       "speaker": record["speaker"], "as_of": search["as_of"],
                       "sequences": seqs, "sqlite_matches": True})
    return joined


def _matching_search_reads(record, audit):
    value = _search_value(record)
    fields = (*SCOPE_FIELDS, "bridge_id", "core_generation")
    return [read for read in audit["search_reads"]
            if all(read.get(key) == record[key] for key in fields)
            and all(read.get(key) == value[key] for key in value if key != "items")
            and [{key: item.get(key) for key in (*SEARCH_ITEM_FIELDS, "title_sha256", "summary_sha256")}
                 for item in read.get("items", [])] == value["items"]]


def _expected_query(oracle, record):
    matches = [query for query in oracle["queries"]
               if query["query_sha256"] == digest(record["query"])
               and query["speaker"] == record["speaker"] and query["as_of"] == record["search"]["as_of"]]
    if len(matches) != 1:
        raise RuntimeError("Search receipt has no unique independent SQLite oracle")
    return matches[0]


def verify_search_traversal(records, audit, oracle, *, require_empty_continue=False):
    verify_search_records(records, audit, oracle)
    first = records[0]
    expected = _expected_query(oracle, first)
    actual = []
    cursor = None
    previous_lease = previous_count = 0
    for record in records:
        if (record["query"] != first["query"] or record["speaker"] != first["speaker"]
                or record["search"]["as_of"] != first["search"]["as_of"]):
            raise RuntimeError("Search traversal mixed queries, filters, or snapshots")
        if record["applied_lease"] <= previous_lease or record["request_count"] <= previous_count:
            raise RuntimeError("Search traversal reused a lease or did not make its next explicit request")
        if not any(read.get("request_cursor") == cursor for read in _matching_search_reads(record, audit)):
            raise RuntimeError("Search traversal did not follow the actual issued continuation")
        actual.extend(item["message_id"] for item in record["search"]["items"])
        cursor = _position(record["search"]["next_position"])
        previous_lease, previous_count = record["applied_lease"], record["request_count"]
    if cursor is not None or actual != [item["message_id"] for item in expected["items"]]:
        raise RuntimeError("Search traversal missed, repeated, or reordered literal matches")
    if require_empty_continue and (len(records) < 2 or first["search"]["items"]
                                   or first["search"]["next_position"] is None
                                   or first["search"]["scanned"] != 128 or len(actual) != 1):
        raise RuntimeError("Sparse search did not observe an empty batch followed by a later match")
    return {"query_sha256": digest(first["query"]), "speaker": first["speaker"],
            "as_of": first["search"]["as_of"], "pages": len(records), "matches": len(actual),
            "complete_literal_match": True}


def _history_page(page):
    if (not isinstance(page, dict) or "older" in page or "newer" in page
            or any(key not in page for key in (*SCOPE_FIELDS, "version", "lifecycle", "permission",
                                               "as_of", "has_older", "has_newer", "items"))):
        raise RuntimeError("Location page omitted identity or exposed a signed cursor")
    if (page["version"] != 1 or any(not _integer(page[key], 1) for key in ("version", "lifecycle", "permission"))
            or not _integer(page["as_of"]) or type(page["has_older"]) is not bool
            or type(page["has_newer"]) is not bool or not isinstance(page["items"], list)
            or len(page["items"]) > 20):
        raise RuntimeError("Invalid bounded location page")
    result = {key: page[key] for key in (*SCOPE_FIELDS, "version", "lifecycle", "permission",
                                        "as_of", "has_older", "has_newer")}
    items = []
    for item in page["items"]:
        if (not isinstance(item, dict) or any(key not in item for key in HISTORY_ITEM_FIELDS)
                or "content" not in item or item["content"] is not None and not isinstance(item["content"], str)
                or type(item.get("content_omitted")) not in (int, bool)
                or item["content_omitted"] not in (0, 1) or item["content_omitted"] and item["content"] is not None):
            raise RuntimeError("Invalid location body observation")
        items.append({**{key: item[key] for key in HISTORY_ITEM_FIELDS},
                      "content_omitted": bool(item["content_omitted"]), "content_sha256": digest(item["content"])})
    result["items"] = items
    return result


def verify_location_records(records, audit):
    if not isinstance(records, list) or not records:
        raise RuntimeError("Missing independently observed original-message locations")
    ledger = {row["seq"]: row for row in audit["history"]}
    joined = []
    for record in records:
        _scope(record, audit)
        if not isinstance(record.get("selected_message_id"), str):
            raise RuntimeError("Location lost its selected stable message identity")
        location = record.get("location", {})
        page = _history_page(location.get("page"))
        if any(page[key] != audit["scope"][key] for key in SCOPE_FIELDS):
            raise RuntimeError("Location page crossed its authority")
        seqs = [item["seq"] for item in page["items"]]
        eligible = sorted(seq for seq in ledger if seq <= page["as_of"])
        if seqs != sorted(set(seqs)) or any(seq > page["as_of"] for seq in seqs):
            raise RuntimeError("Location page is duplicated, unsorted, or outside its snapshot")
        for item in page["items"]:
            actual = ledger.get(item["seq"], {})
            if (any(actual.get(key) != item[key] for key in HISTORY_ITEM_FIELDS)
                    or not item["content_omitted"] and actual.get("content_sha256") != item["content_sha256"]):
                raise RuntimeError("Located original identity/body differs from SQLite")
        if not seqs or seqs != eligible[eligible.index(seqs[0]):eligible.index(seqs[-1]) + 1]:
            raise RuntimeError("Location page skipped an in-snapshot SQLite record")
        if page["has_older"] != (seqs[0] != eligible[0]) or page["has_newer"] != (seqs[-1] != eligible[-1]):
            raise RuntimeError("Location context pagination differs from SQLite")
        if not _matching_location_reads(record, audit):
            raise RuntimeError("Location receipt does not match this stage's captured HTTP response")
        joined.append({"scenario": record.get("scenario"), "selected_message_id": record["selected_message_id"],
                       "as_of": page["as_of"], "sequences": seqs, "sqlite_matches": True})
    return joined


def _matching_location_reads(record, audit):
    location = record["location"]
    page = _history_page(location["page"])
    fields = (*SCOPE_FIELDS, "bridge_id", "core_generation")
    return [read for read in audit["location_reads"]
            if all(read.get(key) == record[key] for key in fields)
            and read.get("query_sha256") == digest(record["query"])
            and read.get("target", {}).get("message_id") == record["selected_message_id"]
            and read.get("state") == location.get("state")
            and read.get("character_state") == location.get("character_state")
            and read.get("page") == page]


def _named(records, required):
    if len({record.get("scenario") for record in records}) != len(records):
        raise RuntimeError("Search receipt repeated a named observation")
    named = {record.get("scenario"): record for record in records}
    if not set(required) <= set(named):
        raise RuntimeError("Search receipt omitted a required named observation")
    return named


def _same_search(left, right):
    return _search_value(left) == _search_value(right)


def _same_location(left, right):
    return (left["selected_message_id"] == right["selected_message_id"]
            and left["query"] == right["query"] and left["speaker"] == right["speaker"]
            and left["location"] == right["location"])


def _verify_refresh(searches, locations, operation, audit):
    named = _named(searches, ("selected-results", "frozen-after-completed", "refreshed-after-completed"))
    locations = _named(locations, ("selected", "older-context", "newer-context", "frozen-after-completed"))
    if (not _same_search(named["selected-results"], named["frozen-after-completed"])
            or not _same_location(locations["newer-context"], locations["frozen-after-completed"])):
        raise RuntimeError("A new operation replaced the frozen search or original-message snapshot")
    fresh = named["refreshed-after-completed"]
    rows = [row for row in audit["history"] if row["operation"] == operation["operation"]
            and row["kind"] in ("user", "assistant")]
    if (operation["phase"] != "completed" or not rows
            or min(row["seq"] for row in rows) <= named["selected-results"]["search"]["as_of"]
            or fresh["search"]["as_of"] != max(row["seq"] for row in rows)
            or not any(item["operation"] == operation["operation"] for item in fresh["search"]["items"])):
        raise RuntimeError("Explicit search refresh did not include its new completed operation")
    selected = locations["selected"]
    if not any(item["message_id"] == selected["selected_message_id"]
               for item in selected["location"]["page"]["items"]):
        raise RuntimeError("Initial original-message location omitted the selected target")
    for record in locations.values():
        if (record["selected_message_id"] != selected["selected_message_id"]
                or record["location"]["page"]["as_of"] != selected["location"]["page"]["as_of"]):
            raise RuntimeError("Original-message navigation changed the selected identity or snapshot")
    initial_seqs = [item["seq"] for item in selected["location"]["page"]["items"]]
    older_seqs = [item["seq"] for item in locations["older-context"]["location"]["page"]["items"]]
    if (older_seqs[-1] >= initial_seqs[0]
            or not any(item["message_id"] == selected["selected_message_id"]
                       for item in locations["newer-context"]["location"]["page"]["items"])):
        raise RuntimeError("Original-message context navigation did not move older then return to the target")
    snapshot = selected["location"]["page"]["as_of"]
    for name, cursor in (("selected", None),
                         ("older-context", {"direction": "older", "anchor": initial_seqs[0], "as_of": snapshot}),
                         ("newer-context", {"direction": "newer", "anchor": older_seqs[-1], "as_of": snapshot})):
        if not any(read.get("request_cursor") == cursor for read in _matching_location_reads(locations[name], audit)):
            raise RuntimeError("Original-message navigation did not follow its actual issued context cursor")


def _verify_return_state(receipt, *, native):
    state = receipt.get("return_state", {})
    before, after = state.get("before", {}), state.get("after", {})
    selected = _named(receipt["searches"], ("selected-results",))["selected-results"]
    locations = _named(receipt["locations"], ("selected", "newer-context"))
    expected = {"query": selected["query"], "speaker": selected["speaker"],
                "message_ids": [item["message_id"] for item in selected["search"]["items"]],
                "selected_message_id": locations["selected"]["selected_message_id"]}
    fields = ("query", "speaker", "message_ids", "selected_message_id")
    if (not all(key in before and key in after for key in fields)
            or any(before[key] != expected[key] or after[key] != expected[key] for key in fields)
            or not _integer(state.get("before_back_request_count"), 1)
            or state["before_back_request_count"] != locations["newer-context"]["request_count"]
            or after.get("request_count") != state["before_back_request_count"]):
        raise RuntimeError("Returning from the original changed search identity or started another request")
    if native:
        left, right = before.get("scroll_frame", {}), after.get("scroll_frame", {})
        if (set(left) != {"x", "y", "width", "height"} or set(right) != set(left)
                or any(type(value) not in (int, float) or not math.isfinite(value)
                       for value in (*left.values(), *right.values()))
                or left["height"] <= 0 or left["width"] <= 0
                or any(abs(left[key] - right[key]) > 2 for key in left)):
            raise RuntimeError("Returning from the original changed the observed result-row position")


def _verify_recovery(receipt, audit):
    named = _named(receipt["locations"], ("selected", "during-active", "offline", "reconnected", "home"))
    original = named["selected"]
    if any(not _same_location(original, named[name]) for name in named):
        raise RuntimeError("In-flight reading or recovery replaced the original-message snapshot")
    if not original["applied_lease"] < named["during-active"]["applied_lease"]:
        raise RuntimeError("In-flight original-message reading did not apply a new response")
    ordered = [named[name] for name in ("selected", "during-active", "reconnected", "home")]
    if (any(later["request_count"] <= earlier["request_count"] for earlier, later in zip(ordered, ordered[1:]))
            or named["offline"]["request_count"] != named["during-active"]["request_count"]
            or len(_matching_location_reads(original, audit)) < len(ordered)):
        raise RuntimeError("Recovery leases do not have distinct actual HTTP location requests")
    leases = receipt.get("recovery_leases", {})
    fields = ("before_reconnect", "after_reconnect", "after_home")
    if (set(leases) != set(fields) or any(not _integer(leases[key], 1) for key in fields)
            or not leases["before_reconnect"] < leases["after_reconnect"] < leases["after_home"]
            or leases["before_reconnect"] != named["offline"]["applied_lease"]
            or leases["after_reconnect"] != named["reconnected"]["applied_lease"]
            or leases["after_home"] != named["home"]["applied_lease"]):
        raise RuntimeError("Search recovery did not apply distinct post-reconnect/Home responses")


def verify_search_native_receipts(receipts, audit, seeds, oracle):
    if (not isinstance(receipts, list) or any(not isinstance(record, dict) for record in receipts)
            or sorted(record.get("scenario", "") for record in receipts)
            != ["search-native-active", "search-native-paging"]):
        raise RuntimeError("Expected exactly two IOS-06 native search attachments")
    verify_search_fixture(audit, seeds, oracle)
    verify_history_operations([record.get("operation", {}) for record in receipts], audit, seeds)
    named = {record["scenario"]: record for record in receipts}
    report = {"searches": [], "locations": [], "traversals": []}
    for receipt in receipts:
        report["searches"].extend(verify_search_records(receipt.get("searches"), audit, oracle))
        report["locations"].extend(verify_location_records(receipt.get("locations"), audit))
    paging, active = named["search-native-paging"], named["search-native-active"]
    initial = [record for record in paging["searches"] if record.get("scenario", "").startswith("initial-")]
    if len(initial) < 2:
        raise RuntimeError("Native search did not traverse multiple result batches")
    if (initial[0]["query"], initial[0]["speaker"]) != ("ios06", "user"):
        raise RuntimeError("Native traversal did not exercise the expected literal user filter")
    assistant = _named(paging["searches"], ("assistant-filter",))["assistant-filter"]
    if ((assistant["query"], assistant["speaker"]) != ("mock reply", "assistant")
            or not assistant["search"]["items"]):
        raise RuntimeError("Native search omitted persistent assistant-filter evidence")
    report["traversals"].append(verify_search_traversal(initial, audit, oracle))
    _verify_refresh(paging["searches"], paging["locations"], paging["operation"], audit)
    _verify_return_state(paging, native=True)
    empty = [record for record in active["searches"] if record.get("scenario", "").startswith("empty-")]
    if not empty or (empty[0]["query"], empty[0]["speaker"]) != ("ios06 oldest", "all"):
        raise RuntimeError("Native sparse search omitted the all-speaker oldest query")
    report["traversals"].append(verify_search_traversal(empty, audit, oracle, require_empty_continue=True))
    if active["operation"]["phase"] != "interrupted":
        raise RuntimeError("The in-flight search operation did not end by actual cancellation")
    _verify_recovery(active, audit)
    return report


def verify_search_probe(result, audit, seeds, oracle):
    if result.get("status") != "passed":
        raise RuntimeError("Swift search probe did not pass")
    verify_search_fixture(audit, seeds, oracle)
    verify_history_operations(result.get("operations"), audit, seeds)
    traversals = result.get("traversals", [])
    required = {"all", "user", "assistant", "literal", "empty-continue", "wrong-case"}
    if len(traversals) != len(required) or {row.get("scenario") for row in traversals} != required:
        raise RuntimeError("Swift search probe omitted a required literal/filter traversal")
    reports = []
    expected_queries = {"all": ("ios06", "all"), "user": ("ios06", "user"),
                        "assistant": ("mock reply", "assistant"), "literal": (LITERAL_QUERY, "all"),
                        "empty-continue": ("ios06 oldest", "all"), "wrong-case": ("IOS06", "all")}
    for traversal in traversals:
        records = traversal.get("records", [])
        if not records or (records[0].get("query"), records[0].get("speaker")) != expected_queries[traversal["scenario"]]:
            raise RuntimeError("Swift probe used the wrong literal query or speaker filter")
        reports.append(verify_search_traversal(records, audit, oracle,
                                               require_empty_continue=traversal["scenario"] == "empty-continue"))
    verify_search_records(result.get("searches"), audit, oracle)
    verify_location_records(result.get("locations"), audit)
    completed = next(row for row in result["operations"] if row["phase"] == "completed")
    _verify_refresh(result["searches"], result["locations"], completed, audit)
    _verify_return_state(result, native=False)
    recovery = result.get("recovery", {})
    verify_location_records(recovery.get("locations"), audit)
    _verify_recovery(recovery, audit)
    expected_negatives = [
        {"scenario": "wrong-scope", "status": 403, "code": "scope_mismatch"},
        {"scenario": "stale-generation", "status": 409, "code": "stale_core"},
        {"scenario": "tampered-search-cursor", "status": 409, "code": "invalid_cursor"},
        {"scenario": "tampered-locate-target", "status": 409, "code": "invalid_cursor"},
        {"scenario": "tampered-location-cursor", "status": 409, "code": "invalid_cursor"},
    ]
    if result.get("negative_requests") != expected_negatives:
        raise RuntimeError("Swift search probe omitted required actual HTTP rejections")
    counts = audit.get("request_counts", {})
    if (counts.get("/ios04/history-search:403", 0) < 1
            or counts.get("/ios04/history-search:409", 0) < 2
            or counts.get("/ios04/history-locate:409", 0) < 2):
        raise RuntimeError("Search/locate negative requests did not reach the actual bridge")
    return {"traversals": reports, "sqlite_matches_swift": True}


@contextmanager
def search_bridge(output):
    """Fourth Core UI bridge; existing normal/drop/history fixtures stay intact."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    bridge = CoreBridge(output_directory=output)
    seeds, oracle = [], None
    interrupted = False
    report = {"source": "independent-m0-host-core", "adapter": "mock", "status": "running"}
    try:
        with bridge:
            seeds = seed_search(bridge)
            (output / "seeds.json").write_text(json.dumps(seeds, indent=2) + "\n")
            try:
                yield {"AETHERIA_CORE_SEARCH_CONFIG": json.dumps(bridge.launch_configuration(), ensure_ascii=True)}
            finally:
                oracle = capture_search_oracle(bridge, output / "search-oracle.json")
    except BaseException:
        interrupted = True
        raise
    finally:
        report.update(seed_operations=len(seeds), expected_new_operations=EXPECTED_NEW_OPERATIONS,
                      audit="audit.json", seeds="seeds.json", oracle="search-oracle.json",
                      native_receipts="require XCResult export and reconciliation")
        try:
            audit = bridge.audit()
            verify_search_fixture(audit, seeds, oracle or {})
            report.update(status="failed" if interrupted else "passed", evidence_verified=not interrupted,
                          cleanup_verified=True, operation_count=audit["operation_count"],
                          history_rows=len(audit["history"]))
        except (RuntimeError, KeyError, OSError, TypeError) as error:
            report.update(status="failed", evidence_verified=False, reason=str(error))
            if not interrupted:
                raise
        finally:
            (output / "summary.json").write_text(json.dumps(report, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description="Join IOS-06 native search receipts to their own UI SQLite")
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--seeds", type=Path, required=True)
    parser.add_argument("--oracle", type=Path, required=True)
    parser.add_argument("--receipts", type=Path, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = verify_search_native_receipts(
        [json.loads(path.read_text()) for path in args.receipts],
        json.loads(args.audit.read_text()), json.loads(args.seeds.read_text()), json.loads(args.oracle.read_text())
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"status": "passed", "source": "UI XCResult to its own SQLite",
                                      **report}, indent=2, ensure_ascii=False) + "\n")
    print("IOS-06 native search receipts match their UI-stage SQLite audit")


if __name__ == "__main__":
    main()
