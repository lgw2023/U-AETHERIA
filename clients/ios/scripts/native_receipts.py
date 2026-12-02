"""Reconcile the existing IOS-04 through IOS-07 XCResult attachments."""

from hashlib import sha256
import json

from core_test_support import verify_core_audit
from conversation_test_support import NATIVE_SCENARIOS, verify_conversation_native_receipt
from history_test_support import verify_history_native_receipts
from search_test_support import verify_search_native_receipts


CORE_CASES = {
    "core-default-persistent-receipt": ("normal", "completed", "ios04 native persistent operation"),
    "core-cancel-persistent-receipt": ("normal", "cancelled", "hold"),
    "core-home-original-operation": ("normal", "cancelled", "hold"),
    "core-lost-response-original-operation": ("dropped-response", "completed",
                                             "ios04 submitted despite lost HTTP response"),
}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify_core(runtime, receipts):
    audits = {name: load(runtime / name / "audit.json") for name in ("normal", "dropped-response")}
    for name, audit in audits.items():
        dropped = name == "dropped-response"
        verify_core_audit(audit, expected_submissions=1 if dropped else 3, dropped=dropped)
        if not audit["history_operations_in_ledger"]:
            raise ValueError("Core history differs from the operation ledger")
    operations = set()
    for name, (fixture, state, text) in CORE_CASES.items():
        fields = dict(line.split("=", 1) for line in receipts[name].decode().splitlines())
        audit = audits[fixture]
        operation = fields["operation"]
        row = next((r for r in audit["operations"] if r["id"] == operation), None)
        response = sha256(b"mock reply").hexdigest() if state == "completed" else None
        if (not row or operation in operations or row["turn_id"] != fields["turn"]
                or audit["core_generations"] != [fields["core_generation"]]
                or any(fields[k] != v or row[k] != v for k, v in audit["scope"].items())
                or audit["submissions_per_operation"][operation] != 1
                or fields["local_explicit_submission_count"] != "1"
                or row["turn_state"] != state or row["input_sha256"] != sha256(text.encode()).hexdigest()
                or row["response_sha256"] != response
                or audit["messages_per_operation"][operation] != {"user": 1, "assistant": int(response is not None)}):
            raise ValueError(f"Core native receipt differs from its ledger: {name}")
        if name == "core-home-original-operation" and not (
                0 < int(fields["lease_before_reconnect"]) < int(fields["lease_after_reconnect"])
                < int(fields["applied_response_lease"])):
            raise ValueError("Core did not apply a fresh operation lease after Home")
        operations.add(operation)


def verify_existing(runtime, exported):
    history = ["history-native-paging", "history-native-active"]
    search = ["search-native-paging", "search-native-active"]
    names = [*CORE_CASES, *history, *search, *NATIVE_SCENARIOS]
    manifest = load(exported / "manifest.json")
    index, raw = {}, {}
    for name in names:
        matches = [(test, item) for test in manifest for item in test["attachments"]
                   if item["suggestedHumanReadableName"].startswith(name + "_")]
        if len(matches) != 1:
            raise ValueError(f"Expected one formal native attachment: {name}")
        test, item = matches[0]
        data = (exported / item["exportedFileName"]).read_bytes()
        if len(data) > 2_000_000:
            raise ValueError(f"Oversized native attachment: {name}")
        raw[name] = data
        index[name] = {"test": test["testIdentifier"], "source": item["exportedFileName"],
                       "sha256": sha256(data).hexdigest()}
    verify_core(runtime / "core-runtime", raw)
    hist = runtime / "history-runtime"
    hist_join = verify_history_native_receipts([json.loads(raw[name]) for name in history],
                                               load(hist / "audit.json"), load(hist / "seeds.json"))
    searches = runtime / "search-runtime"
    search_join = verify_search_native_receipts([json.loads(raw[name]) for name in search],
        load(searches / "audit.json"), load(searches / "seeds.json"), load(searches / "search-oracle.json"))
    conversations = []
    for name, fixture in NATIVE_SCENARIOS.items():
        folder = runtime / "conversation-runtime" / fixture
        conversations.append(verify_conversation_native_receipt(json.loads(raw[name]),
            load(folder / "audit.json"), load(folder / "fixture.json"), load(folder / "seeds.json"),
            load(folder / "conversation-oracle.json")))
    return {"attachments": index, "history": hist_join, "search": search_join, "conversations": conversations}
