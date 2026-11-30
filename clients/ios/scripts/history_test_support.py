"""Independent IOS-05 history fixtures and response-to-SQLite reconciliation."""

import argparse
from contextlib import contextmanager
import hashlib
import http.client
import json
from pathlib import Path
import time
from urllib.parse import urlsplit
import uuid

from core_test_support import CoreBridge, verify_core_audit


SEED_OPERATIONS = 23
EXPECTED_NEW_OPERATIONS = 2
MAX_RESPONSE_BYTES = 128 * 1024
SCOPE_FIELDS = ("owner_id", "character_id", "conversation_id")
ITEM_FIELDS = ("seq", "operation", "turn_id", "kind", "state", "source_event_id", "message_id")
PAGE_FIELDS = (*SCOPE_FIELDS, "bridge_id", "core_generation", "version", "as_of", "lifecycle",
               "permission", "has_older", "has_newer")


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest() if value is not None else None


def bridge_request(configuration, path, body=None):
    """Fixture-only HTTP client: no redirects, ambient proxy, or URL credentials."""
    url = urlsplit(configuration["base_url"])
    if url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port:
        raise RuntimeError("Invalid private history fixture endpoint")
    connection = http.client.HTTPConnection("127.0.0.1", url.port, timeout=6)
    headers = {"Authorization": "Bearer " + configuration["token"], "Accept": "application/json"}
    data = None if body is None else json.dumps(body, ensure_ascii=True, allow_nan=False).encode("ascii")
    if data is not None:
        headers["Content-Type"] = "application/json"
    try:
        connection.request("GET" if body is None else "POST", path, body=data, headers=headers)
        response = connection.getresponse()
        payload = response.read(MAX_RESPONSE_BYTES + 1)
        if len(payload) > MAX_RESPONSE_BYTES or response.status != 200:
            raise RuntimeError(f"History fixture HTTP failed: status {response.status}")
        return json.loads(payload)
    finally:
        connection.close()


def seed_history(bridge, count=SEED_OPERATIONS):
    """Admit every seed through the real HTTP route; never write SQLite directly."""
    if type(count) is not int or not 1 <= count <= SEED_OPERATIONS:
        raise ValueError("Invalid history seed count")
    configuration = bridge.launch_configuration()
    session = bridge_request(configuration, "/ios04/session")
    body = {key: session[key] for key in ("bridge_id", "core_generation", "character_id", "conversation_id")}
    records = []
    for index in range(count):
        operation = f"ios05-seed-{index:02d}-{uuid.uuid4().hex}"
        text = f"ios05 synthetic history {index:02d} · 合成历史🙂"
        operation_body = {**body, "operation": operation}
        reply = bridge_request(configuration, "/ios04/submit", {**operation_body, "text": text})
        deadline = time.monotonic() + 12
        while reply["operation"]["turn_state"] not in ("completed", "cancelled", "failed", "unknown"):
            if time.monotonic() >= deadline:
                raise RuntimeError("History fixture seed did not settle")
            time.sleep(0.025)
            reply = bridge_request(configuration, "/ios04/snapshot", operation_body)
        row = reply["operation"]
        if row["turn_state"] != "completed" or row["response"] != "mock reply":
            raise RuntimeError("History fixture seed did not complete through Core")
        records.append({"operation": operation, "turn_id": row["turn_id"],
                        "input_sha256": digest(text), "response_sha256": digest("mock reply")})
    return records


def verify_history_fixture(audit, seeds, *, expected_new=EXPECTED_NEW_OPERATIONS):
    verify_core_audit(audit, expected_submissions=len(seeds) + expected_new)
    if (audit.get("history_reads_truncated") is not False
            or audit.get("history_reads_match_ledger") is not True
            or not audit.get("history_reads")):
        raise RuntimeError("History read evidence is missing, truncated, or differs from SQLite")
    rows = {row["id"]: row for row in audit["operations"]}
    seed_ids = {seed["operation"] for seed in seeds}
    if len(seed_ids) != SEED_OPERATIONS:
        raise RuntimeError("History fixture requires 23 distinct completed seed operations")
    for seed in seeds:
        row = rows.get(seed["operation"], {})
        if (row.get("turn_state") != "completed"
                or any(row.get(key) != seed[key] for key in ("turn_id", "input_sha256", "response_sha256"))):
            raise RuntimeError("History seed differs from its Core operation")
    added = [row for key, row in rows.items() if key not in seed_ids]
    if expected_new == 2 and sorted(row["turn_state"] for row in added) != ["cancelled", "completed"]:
        raise RuntimeError("History scenarios require one completed and one cancelled new operation")
    # Terminal rows are part of real Core history. Do not pretend that the
    # history contains exactly two chat messages per completed operation.
    for row in audit["operations"]:
        terminal = [entry for entry in audit["history"]
                    if entry["operation"] == row["id"] and entry["kind"] == "terminal"]
        if len(terminal) != 1 or terminal[0]["state"] != row["turn_state"]:
            raise RuntimeError("History terminal row does not match Core final state")


def _normalized_item(item):
    if not isinstance(item, dict) or any(key not in item for key in ITEM_FIELDS):
        raise RuntimeError("History receipt is missing message identity fields")
    if type(item["seq"]) is not int or item["seq"] <= 0:
        raise RuntimeError("History receipt has invalid sequence")
    if "content_omitted" not in item or type(item["content_omitted"]) not in (bool, int):
        raise RuntimeError("History receipt is missing content omission state")
    if item["content_omitted"] not in (False, True, 0, 1):
        raise RuntimeError("History receipt has invalid content omission state")
    if "content" in item:
        content = item["content"]
        if content is not None and not isinstance(content, str):
            raise RuntimeError("Invalid history receipt content")
        content_digest = digest(content)
        if "content_sha256" in item and item["content_sha256"] != content_digest:
            raise RuntimeError("History receipt content hash does not match its text")
    elif "content_sha256" in item:
        content_digest = item["content_sha256"]
    else:
        raise RuntimeError("History receipt has no independently observed content")
    return {**{key: item[key] for key in ITEM_FIELDS},
            "content_omitted": bool(item["content_omitted"]), "content_sha256": content_digest}


def _normalized_page(page):
    return {**{key: page[key] for key in PAGE_FIELDS},
            "items": [_normalized_item(item) for item in page["items"]]}


def verify_history_pages(records, audit):
    """Join Swift/native pages to this stage's bridge reads and raw SQLite audit."""
    if not isinstance(records, list) or not records:
        raise RuntimeError("No independently observed history pages")
    if audit.get("history_reads_truncated") is not False or audit.get("history_reads_match_ledger") is not True:
        raise RuntimeError("History authority read audit is incomplete")
    ledger = {entry["seq"]: entry for entry in audit["history"]}
    if len(ledger) != len(audit["history"]):
        raise RuntimeError("Duplicate SQLite history sequence")
    operations = {row["id"]: row for row in audit["operations"]}
    joined = []
    for record in records:
        if not isinstance(record, dict):
            raise RuntimeError("Invalid history page receipt")
        if (record.get("bridge_id") != audit["bridge_id"]
                or record.get("core_generation") not in audit["core_generations"]
                or any(record.get(key) != audit["scope"][key] for key in SCOPE_FIELDS)):
            raise RuntimeError("History receipt authority does not match this stage's SQLite")
        for key in ("as_of", "lifecycle", "permission"):
            if type(record.get(key)) is not int or record[key] < (0 if key == "as_of" else 1):
                raise RuntimeError("Invalid history snapshot or authority version")
        if type(record.get("version")) is not int or record["version"] != 1:
            raise RuntimeError("Invalid history window version")
        for key in ("has_older", "has_newer"):
            if type(record.get(key)) is not bool:
                raise RuntimeError("History receipt is missing pagination availability")
        items = record.get("items")
        if not isinstance(items, list) or len(items) > 20:
            raise RuntimeError("History page exceeds the bounded row count")
        normalized = [_normalized_item(item) for item in items]
        seqs = [item["seq"] for item in normalized]
        if seqs != sorted(set(seqs)) or any(seq > record["as_of"] for seq in seqs):
            raise RuntimeError("History page is duplicated, out of order, or outside its snapshot")
        for item in normalized:
            actual = ledger.get(item["seq"])
            operation = operations.get(item["operation"])
            if actual is None or operation is None:
                raise RuntimeError("History page references a missing SQLite record")
            if (any(actual.get(key) != item[key] for key in ITEM_FIELDS)
                    or operation["turn_id"] != item["turn_id"]):
                raise RuntimeError("History page identity differs from SQLite")
            if not item["content_omitted"] and actual["content_sha256"] != item["content_sha256"]:
                raise RuntimeError("History page body differs from SQLite")
            if item["content_omitted"] and item["content_sha256"] is not None:
                raise RuntimeError("Omitted history body must not be presented as content")
        eligible = sorted(seq for seq in ledger if seq <= record["as_of"])
        if normalized:
            first, last = eligible.index(seqs[0]), eligible.index(seqs[-1])
            if eligible[first:last + 1] != seqs:
                raise RuntimeError("History page skipped an in-snapshot record")
            if record["has_older"] != (first > 0) or record["has_newer"] != (last < len(eligible) - 1):
                raise RuntimeError("History pagination flags differ from SQLite")
        elif eligible or record["has_older"] or record["has_newer"]:
            raise RuntimeError("Empty history page hides existing records")
        comparable = _normalized_page(record)
        matching = [read for read in audit["history_reads"]
                    if read.get("route") == "/ios04/history"
                    and all(read.get(key) == value for key, value in comparable.items() if key != "items")
                    and [_normalized_item(item) for item in read.get("items", [])] == normalized]
        if not matching:
            raise RuntimeError("History receipt does not match a response from this stage's bridge")
        joined.append({"scenario": record.get("scenario"), "as_of": record["as_of"],
                       "sequences": seqs, "item_count": len(seqs), "sqlite_matches": True})
    return joined


def _verify_initial_traversal(pages, audit):
    if len(pages) < 3:
        raise RuntimeError("Initial traversal requires at least three actual history pages")
    original = pages[0]["as_of"]
    original_versions = tuple(pages[0][key] for key in ("version", "lifecycle", "permission"))
    sequences = [[item["seq"] for item in page["items"]] for page in pages]
    flattened = [seq for page in sequences for seq in page]
    expected = sorted(item["seq"] for item in audit["history"] if item["seq"] <= original)
    if (any(page["as_of"] != original for page in pages)
            or any(tuple(page[key] for key in ("version", "lifecycle", "permission")) != original_versions
                   for page in pages)
            or len(flattened) != len(set(flattened)) or sorted(flattened) != expected
            or pages[0]["has_newer"] or pages[-1]["has_older"]
            or any(not page for page in sequences)
            or any(older[-1] >= previous[0] for previous, older in zip(sequences, sequences[1:]))):
        raise RuntimeError("Initial traversal missed, repeated, or reordered fixed-snapshot history")
    return original


def _verify_history_status(audit, page, sequence):
    """Require the new-message observation to have reached this same HTTP/Core authority."""
    fields = (*SCOPE_FIELDS, "bridge_id", "core_generation", "lifecycle")
    if not any(read.get("route") == "/ios04/history-status"
               and read.get("history_seq") == sequence
               and all(read.get(key) == page[key] for key in fields)
               for read in audit["history_reads"]):
        raise RuntimeError("New history status was not observed from this stage's actual bridge")


def verify_history_operations(records, audit, seeds):
    if not isinstance(records, list) or len(records) != 2:
        raise RuntimeError("History probe must record two explicit new operations")
    seed_ids = {seed["operation"] for seed in seeds}
    rows = {row["id"]: row for row in audit["operations"] if row["id"] not in seed_ids}
    if set(rows) != {record.get("operation") for record in records}:
        raise RuntimeError("History scenario operation set differs from SQLite")
    for record in records:
        row = rows[record["operation"]]
        if (record.get("submission_count") != 1 or record.get("turn_id") != row["turn_id"]
                or record.get("core_generation") not in audit["core_generations"]
                or digest(record.get("submitted_text")) != row["input_sha256"]
                or digest(record.get("response")) != row["response_sha256"]
                or record.get("phase") != ("completed" if row["turn_state"] == "completed" else "interrupted")):
            raise RuntimeError("History operation receipt differs from SQLite")


def verify_history_probe(result, audit, seeds):
    if result.get("status") != "passed":
        raise RuntimeError("Swift history probe did not pass")
    verify_history_fixture(audit, seeds)
    pages = result.get("pages", [])
    joined = verify_history_pages(pages, audit)
    verify_history_operations(result.get("operations"), audit, seeds)
    named = {page.get("scenario"): page for page in pages}
    required = {"initial-latest", "return-newer", "frozen-after-completed", "latest-after-completed",
                "older-during-active", "frozen-after-cancel", "latest-after-cancel"}
    if len(named) != len(pages) or not required <= set(named):
        raise RuntimeError("History probe omitted or repeated required scenarios")
    initial_pages = [page for page in pages if page["scenario"].startswith("initial-")]
    original = _verify_initial_traversal(initial_pages, audit)
    for before, after in (("return-newer", "frozen-after-completed"),
                          ("older-during-active", "frozen-after-cancel")):
        if _normalized_page(named[before]) != _normalized_page(named[after]):
            raise RuntimeError("A new operation changed the existing reading page")
    final_seq = max(item["seq"] for item in audit["history"])
    if not original < named["latest-after-completed"]["as_of"] < named["latest-after-cancel"]["as_of"] == final_seq:
        raise RuntimeError("Explicit return to latest did not advance to actual Core history")
    for scenario in ("latest-after-completed", "latest-after-cancel"):
        _verify_history_status(audit, named[scenario], named[scenario]["as_of"])
    expected_negatives = [
        {"scenario": "wrong-scope", "status": 403, "code": "scope_mismatch"},
        {"scenario": "stale-generation", "status": 409, "code": "stale_core"},
        {"scenario": "tampered-cursor", "status": 409, "code": "invalid_cursor"},
    ]
    if result.get("negative_requests") != expected_negatives:
        raise RuntimeError("History transport negative scenarios are incomplete")
    counts = audit.get("request_counts", {})
    if counts.get("/ios04/history:403", 0) < 1 or counts.get("/ios04/history:409", 0) < 2:
        raise RuntimeError("History negative requests did not reach the actual bridge")
    return joined


def verify_history_native_receipts(receipts, audit, seeds):
    """Reconcile both XCResult attachments, including the actual native action order."""
    if (not isinstance(receipts, list) or any(not isinstance(receipt, dict) for receipt in receipts)
            or sorted(receipt.get("scenario", "") for receipt in receipts)
            != ["history-native-active", "history-native-paging"]):
        raise RuntimeError("Expected exactly the two IOS-05 native receipt attachments")
    verify_history_fixture(audit, seeds)
    verify_history_operations([receipt.get("operation", {}) for receipt in receipts], audit, seeds)
    by_scenario = {receipt["scenario"]: receipt for receipt in receipts}
    joined = []
    for receipt in receipts:
        for index, page in enumerate(verify_history_pages(receipt.get("pages"), audit)):
            joined.append({**page, "scenario": receipt["scenario"], "page_index": index})

    paging = by_scenario["history-native-paging"]
    if len(paging["pages"]) < 6:
        raise RuntimeError("Native paging receipt omitted traversal or explicit latest evidence")
    initial, (returned, preserved, latest) = paging["pages"][:-3], paging["pages"][-3:]
    original = _verify_initial_traversal(initial, audit)
    if (_normalized_page(returned) != _normalized_page(initial[-2])
            or _normalized_page(returned) != _normalized_page(preserved)):
        raise RuntimeError("Native newer navigation or new-message notice changed the old reading page")
    completed = paging["operation"]
    completed_sequences = {row["seq"] for row in audit["history"] if row["operation"] == completed["operation"]}
    if (completed["phase"] != "completed" or min(completed_sequences) <= original
            or latest["as_of"] != max(completed_sequences) or latest["has_newer"]
            or not completed_sequences <= {item["seq"] for item in latest["items"]}):
        raise RuntimeError("Native explicit latest did not include its new completed operation")
    _verify_history_status(audit, latest, latest["as_of"])

    active = by_scenario["history-native-active"]
    if len(active["pages"]) != 4:
        raise RuntimeError("Native active receipt requires before, during, offline, and recovered pages")
    recovery = active.get("recovery_leases")
    recovery_fields = ("before_reconnect", "after_reconnect", "after_home")
    if (not isinstance(recovery, dict) or set(recovery) != set(recovery_fields)
            or any(type(recovery[key]) is not int or not 0 <= recovery[key] < 2 ** 64 for key in recovery_fields)
            or not recovery["before_reconnect"] < recovery["after_reconnect"] < recovery["after_home"]):
        raise RuntimeError("Native recovery did not apply new history responses after reconnect and Home")
    before, during, offline, recovered = active["pages"]
    fixed_fields = (*SCOPE_FIELDS, "bridge_id", "core_generation", "version", "as_of", "lifecycle", "permission")
    eligible = sorted(row["seq"] for row in audit["history"] if row["seq"] <= before["as_of"])
    if (any(before[key] != during[key] for key in fixed_fields)
            or not before["items"] or not during["items"]
            or eligible.index(during["items"][-1]["seq"]) + 1 != eligible.index(before["items"][0]["seq"])
            or _normalized_page(during) != _normalized_page(offline)
            or _normalized_page(during) != _normalized_page(recovered)):
        raise RuntimeError("Native in-flight reading or recovery changed the fixed history page")
    cancelled = active["operation"]
    cancelled_sequences = {row["seq"] for row in audit["history"] if row["operation"] == cancelled["operation"]}
    if cancelled["phase"] != "interrupted" or min(cancelled_sequences) <= before["as_of"]:
        raise RuntimeError("Native active history scenario did not preserve its one new cancelled operation")
    _verify_history_status(audit, during, max(cancelled_sequences))
    return joined


@contextmanager
def history_bridge(output):
    """A third native bridge; the existing normal=3 and dropped=1 remain intact."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    report = {"source": "independent-m0-host-core", "adapter": "mock", "status": "running"}
    bridge = CoreBridge(output_directory=output)
    seeds = []
    interrupted = False
    try:
        with bridge:
            seeds = seed_history(bridge)
            (output / "seeds.json").write_text(json.dumps(seeds, indent=2) + "\n")
            yield {"AETHERIA_CORE_HISTORY_CONFIG": json.dumps(bridge.launch_configuration(), ensure_ascii=True)}
    except BaseException:
        interrupted = True
        raise
    finally:
        report.update(seed_operations=len(seeds), expected_new_operations=EXPECTED_NEW_OPERATIONS,
                      audit="audit.json", seeds="seeds.json", native_receipts="require XCResult export and reconciliation")
        try:
            audit = bridge.audit()
            verify_history_fixture(audit, seeds)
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
    parser = argparse.ArgumentParser(description="Join exported IOS-05 native receipts to their own UI SQLite audit")
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--seeds", type=Path, required=True)
    parser.add_argument("--receipts", type=Path, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    audit = json.loads(args.audit.read_text())
    seeds = json.loads(args.seeds.read_text())
    receipts = [json.loads(path.read_text()) for path in args.receipts]
    joined = verify_history_native_receipts(receipts, audit, seeds)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"status": "passed", "source": "UI XCResult to UI SQLite",
                                      "pages": joined, "operations": 2}, indent=2) + "\n")
    print("IOS-05 native receipts match their UI-stage SQLite audit")


if __name__ == "__main__":
    main()
