"""Independent IOS-08 UI fixture. Each HTTP observation has its own read-only SQLite snapshot."""
from contextlib import closing, contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3

from conversation_test_support import ORACLE_SQL, _view, seed_conversations
from history_test_support import verify_history_pages
from core_test_support import CoreBridge, verify_core_audit
from core_bridge import BridgeError
from core_bridge.management import ITEM_FIELDS, WRITES
from management_invariants import ZERO_COUNTERS, valid_management_profile


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


class NativeManagementBridge(CoreBridge):
    conflict_target = None
    drop_target = None
    external_keys = None

    def snapshot(self):
        with closing(sqlite3.connect((self._state / "core.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            rows = [dict(r) for r in db.execute(ORACLE_SQL)]
            return {"rows": rows, "schema": db.execute("PRAGMA user_version").fetchone()[0],
                    "live_admissions": db.execute("SELECT count(*) FROM live_admissions").fetchone()[0],
                    "proactive_attempts": db.execute("SELECT count(*) FROM proactive_attempts").fetchone()[0],
                    "proactive_grants": db.execute("SELECT count(*) FROM proactive_grants").fetchone()[0],
                    "proactive_idle_uses": db.execute("SELECT count(*) FROM proactive_idle_use").fetchone()[0],
                    "receipt_keys": [r[0] for r in db.execute("SELECT request_key FROM conversation_receipts ORDER BY rowid")]}

    def external_rename(self, target, key, title):
        scope = {**self._scope, "conversation_id": target}
        row = self._rpc("conversation_manage_get", **scope)
        parent = self._rpc("character_get", character_id=scope["character_id"])
        self._rpc("conversation_rename_receipted", **scope, request_key=key, title=title,
                  expected_permission_version=parent["permission_version"], expected_metadata_revision=row["metadata_revision"])
        self.external_keys.append(key)

    def _handle(self, path, value):
        if not (path.startswith("/ios08/") or path.startswith("/ios07/")):
            return super()._handle(path, value)
        with self._lock:
            target = value.get("target_id")
            if path == "/ios08/rename" and target == self.conflict_target:
                self.external_rename(target, "fixture-external-conflict", "external edit")
                self.conflict_target = None
            if path == "/ios08/rename" and target == self.drop_target:
                self._drop_management_response = True
            event = {"route": path, "request": value}
            try:
                result, dropped = super()._handle(path, value)
                event.update(reply=result, dropped=dropped, status=200)
                return result, dropped
            except BridgeError as error:
                event.update(status=error.status, error=error.code)
                raise
            finally:
                event["sqlite"] = self.snapshot()
                with self.journal.open("a") as stream:
                    stream.write(json.dumps(event, ensure_ascii=False) + "\n")
                if event.get("dropped") and path == "/ios08/rename":
                    self.external_rename(target, "fixture-external-after-loss", "later authority")


@contextmanager
def management_bridge(output):
    output.mkdir(parents=True, exist_ok=True)
    bridge = NativeManagementBridge(output_directory=output, multi_conversation=True, conversation_management=True)
    bridge.journal = output / "observations.jsonl"
    bridge.external_keys = []
    with bridge:
        fixture, seeds = seed_conversations(bridge)
        initial = bridge.snapshot()
        ids = [r["conversation_id"] for r in initial["rows"] if r["state"] == "active"
               and r["character_id"] == fixture["character_id"]
               and r["conversation_id"] not in (fixture["conversation_a_id"], fixture["conversation_b_id"])]
        bridge.conflict_target, bridge.drop_target = ids[:2]
        fixture.update(conflict_id=bridge.conflict_target, drop_id=bridge.drop_target)
        save(output / "initial.json", initial)
        save(output / "fixture.json", fixture)
        save(output / "seeds.json", seeds)
        try:
            yield {"AETHERIA_CORE_MANAGEMENT_CONFIG": json.dumps(bridge.launch_configuration()),
                   "AETHERIA_CORE_MANAGEMENT_FIXTURE": json.dumps(fixture)}
        finally:
            save(output / "final.json", bridge.snapshot())
            save(output / "external-keys.json", bridge.external_keys)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_projection(event):
    sql = event["sqlite"]
    require(valid_management_profile(sql, schema_key="schema"),
            "Unexpected schema, live admission or proactive activity")
    if event["status"] != 200:
        return
    reply, request = event["reply"], event["request"]
    rows = [r for r in sql["rows"] if r["owner_id"] == reply["owner_id"] and r["character_id"] == reply["character_id"]]
    anchor = next(r for r in rows if r["conversation_id"] == reply["conversation_id"])
    if event["route"] == "/ios07/session":
        require(anchor["state"] == "active" and reply["display_name"] == anchor["display_name"],
                "Selected conversation was unavailable at its observation")

    if "conversations" in reply:
        page = reply["conversations"]
        state = request.get("filter_state", "active")
        after = (request["cursor"] or {}).get("after", "")
        eligible = [r for r in rows if r["state"] == state and r["conversation_id"] > after]
        expected = [{k: row[k] for k in ITEM_FIELDS} for row in eligible[:16]]
        require(page["items"] == expected and page["parent"] == {"state": anchor["character_state"],
                "display_name": anchor["display_name"], "permission_version": anchor["permission_version"]},
                "Directory differs from its contemporaneous SQL rows or parent")
        cursor = page["next_cursor"]
        require((cursor is not None) == (len(eligible) > 16), "Incorrect continuation")
        if cursor is not None:
            require(cursor == {"after": expected[-1]["conversation_id"], "filter_state": state,
                    "character_id": anchor["character_id"], "owner_id": anchor["owner_id"],
                    "permission_version": anchor["permission_version"]}, "Wrong directory continuation")
    for field in ("target", "current"):
        if field in reply:
            identifier = request.get("target_id") or reply["receipt"]["conversation_id"]
            row = next(r for r in rows if r["conversation_id"] == identifier)
            require(reply[field] == {k: row[k] for k in ITEM_FIELDS}, "Actual target/current differs from SQLite")
            if field == "target":
                require(reply["permission_version"] == row["permission_version"], "Wrong target permission")


def verify_native(runtime, exported, output):
    load = lambda name: json.loads((runtime / name).read_text())
    audit, fixture = load("audit.json"), load("fixture.json")
    events = [json.loads(line) for line in (runtime / "observations.jsonl").read_text().splitlines()]
    for event in events:
        check_projection(event)
    verify_core_audit(audit, expected_submissions=3)
    scenarios = {"management-normal", "management-recovery", "management-conflict"}
    found, observed = {}, []
    for path in exported.glob("*"):
        if not path.is_file() or path.stat().st_size > 2_000_000:
            continue
        try:
            raw = path.read_bytes()
            item = json.loads(raw)
        except (ValueError, UnicodeError):
            continue
        scenario = item.get("scenario") if isinstance(item, dict) else None
        if scenario not in scenarios:
            continue
        require(scenario not in found, "Duplicate native attachment")
        found[scenario] = {"source": path.name, "sha256": hashlib.sha256(raw).hexdigest()}
        (output / (scenario + ".json")).write_bytes(raw)
        checks = item["observations"]
        outcomes = [r for r in checks if r["kind"] in ("result", "conflict")]
        expected = {"management-normal": ["create", "rename", "rename", "archive", "restore"],
                    "management-conflict": ["rename", "rename"], "management-recovery": ["rename"]}
        require([r["command"]["action"] for r in outcomes] == expected[scenario], "Incomplete native action sequence")
        require(all(r["explicit_sends"] == int(scenario == "management-conflict") for r in checks),
                "Unexpected explicit UI send")
        if scenario == "management-normal":
            before, after = (item["checks"][name] for name in ("history_before", "history_after"))
            require(before["items"] and before["items"] == after["items"], "Restored history differs")
            verify_history_pages([before, after], _view(audit, fixture["conversation_b_id"]))
            require((item["checks"]["draft_a"], item["checks"]["draft_b"]) ==
                    ("management draft A", "management draft B"), "Draft recovery mismatch")
        elif scenario == "management-conflict":
            require(outcomes[0]["kind"] == "conflict" and
                    outcomes[0]["command"]["request_key"] != outcomes[1]["command"]["request_key"] and
                    outcomes[0]["command"]["payload"]["expected_metadata_revision"] <
                    outcomes[1]["command"]["payload"]["expected_metadata_revision"], "Missing reconfirmation after conflict")
            op = item["checks"]["original_operation"]
            require(any(r["id"] == op and r["turn_state"] == "cancelled" for r in audit["operations"]),
                    "Chat cancellation differs from ledger")
        else:
            pending = [r for r in checks if r["kind"] == "pending"]
            require(len(pending) == 3 and all(r["command"] == outcomes[0]["command"] for r in pending)
                    and outcomes[0]["receipt"]["metadata_revision"] < outcomes[0]["current"]["metadata_revision"]
                    and outcomes[0]["current"]["title"] == "later authority", "Recovery replaced the original command or current")
        for rec in checks:
            require(rec["bridge_id"] == audit["bridge_id"] and rec["core_generation"] in audit["core_generations"]
                    and rec["owner_id"] == fixture["owner_id"] and rec["character_id"] == fixture["character_id"]
                    and rec["conversation_id"] == fixture["conversation_a_id"], "Native authority/binding mismatch")
            candidates = [e for e in events if e["request"].get("conversation_id") == rec["conversation_id"]]
            if rec["kind"] == "page":
                require(any(e["route"] == "/ios08/conversations" and e["request"]["filter_state"] == rec["filter_state"]
                            and e.get("reply", {}).get("conversations") == rec["page"] for e in candidates), "UI page mismatch")
            elif rec["kind"] == "target":
                require(any(e["route"] == "/ios08/target" and e["reply"]["target"] == rec["target"]
                            and e["reply"]["permission_version"] == rec["permission_version"] for e in candidates),
                        "UI target mismatch")
            else:
                command = rec["command"]
                key, action, payload = command["request_key"], command["action"], command["payload"]
                matches = [e for e in candidates if e["route"] == "/ios08/" + action and e["request"]["request_key"] == key]
                require(matches and all({k: v for k, v in e["request"].items() if k not in
                        ("bridge_id", "core_generation", "character_id", "conversation_id", "request_key")} == payload
                        for e in matches), "Original native command differs from actual HTTP payload")
                if rec["kind"] == "pending":
                    require(rec["pending"] and matches[0].get("dropped"), "Missing genuine response loss")
                elif rec["kind"] == "conflict":
                    require(not rec["pending"] and rec["error"] == "version_conflict" and len(matches) == 1
                            and matches[0]["status"] == 409, "Missing Core rejection")
                    observed.append(key)
                else:
                    require(rec["kind"] == "result" and rec["result_key"] == key and not rec["pending"] and
                            any(not e.get("dropped", True) and e["reply"]["receipt"] == rec["receipt"] and
                                e["reply"]["current"] == rec["current"] for e in matches), "Swift receipt/current mismatch")
                    observed.append(key)
    require(set(found) == scenarios, "Missing formal native management attachment")
    writes = [e for e in events if e["route"] in WRITES]
    attempts = audit["management_attempts"]
    require(len(attempts) == len(writes) == 9 and len(set(observed)) == len(observed) == 8, "Unexpected write attempts")
    for attempt, e in zip(attempts, writes, strict=True):
        request = dict(e["request"])
        key = request.pop("request_key")
        for k in ("core_generation", "conversation_id", "bridge_id"):
            del request[k]
        request["owner_id"] = fixture["owner_id"]
        if "target_id" in request:
            request["conversation_id"] = request.pop("target_id")
        digest = hashlib.sha256(json.dumps(request, separators=(",", ":"), sort_keys=True).encode()).hexdigest()
        require(key in observed and (key, WRITES[e["route"]], digest) ==
                (attempt["request_key"], attempt["method"], attempt["payload_sha256"]), "Attempt key/method/digest mismatch")
    durable = {r["request_key"]: r for r in audit["management_receipts"]}
    for e in writes:
        key = e["request"]["request_key"]
        require((key in durable) == (e["status"] == 200), "Unexpected durable outcome")
        if key in durable:
            require(e["reply"]["receipt"] == durable[key]["result"], "Immutable receipt mismatch")
    initial, final = load("initial.json"), load("final.json")
    require(valid_management_profile(audit, schema_key="schema_version")
            and all(valid_management_profile(snapshot, schema_key="schema") for snapshot in (initial, final)),
            "Unexpected schema or activity in management profile snapshots")
    require(set(final["receipt_keys"]) - set(initial["receipt_keys"]) == set(durable) | set(load("external-keys.json")),
            "Unaccounted durable management receipt")
    require(len(durable) == 7 and audit["management_writes_match_ledger"] and not audit["requests_truncated"]
            and not audit["management_writes_truncated"] and all(audit["cleanup"].values()), "Incomplete bridge audit")
    require(audit["operation_count"] == 3 and len(audit["admissions"]) == 3
            and set(audit["submissions_per_operation"].values()) == {1}, "Unexpected or duplicate chat admission")
    save(output / "management-joined.json", {"status": "passed", "attachments": found, "schema": final["schema"],
         **{key: final[key] for key in ZERO_COUNTERS},
         "operations": audit["operation_count"], "ui_receipt_keys": sorted(durable), "attempts": attempts,
         "fixture_seed_receipts": len(initial["receipt_keys"]), "external_receipts": load("external-keys.json"),
         "total_durable_receipts": len(final["receipt_keys"]), "http_observations": len(events)})


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("runtime", "exported", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    verify_native(args.runtime, args.exported, args.output)
