"""Isolated IOS-09 fixtures and HTTP, Swift, SQLite and Core context evidence."""
from collections import Counter
from contextlib import closing, contextmanager
from copy import deepcopy
from hashlib import sha256
import json
import os
import signal
import sqlite3
import time
import uuid

from core_test_support import CoreBridge, verify_core_audit
from history_test_support import bridge_request, verify_history_pages
from search_test_support import capture_search_oracle, verify_location_records, verify_search_records
from conversation_test_support import _view
from management_invariants import valid_management_profile, ZERO_COUNTERS
from core_bridge import BridgeError
from core_bridge.context_reset import CURRENT_FIELDS, FIELDS, METHOD, PREVIEW, RESET, SCOPE, digest
from core_bridge.management import WRITES

ENVELOPE = ("bridge_id", "core_generation", "character_id", "conversation_id")
MARKER_A = "ios09 legacy alpha"
MARKER_B = "ios09 isolated bravo"
NEW_TEXT = "ios09 new generation"
OBSERVE = {PREVIEW, RESET, "/ios04/session", "/ios07/session", "/ios04/history",
           "/ios04/history-search", "/ios04/history-locate", *WRITES}


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def require(condition, message):
    if not condition:
        raise ValueError(message)


class ResetFixture(CoreBridge):
    def __init__(self, output, native):
        super().__init__(output_directory=output, multi_conversation=True, context_reset=True,
                         conversation_management=True, drop_management_response=native)
        self.events = []
        self.external = {}
        self.scenario_ready = False
        self.induce_conflict = True
        self.initial = None
        self.expected_dropped_generation = None

    def export_database(self, path):
        source = (self._state / "core.sqlite").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(source, uri=True)) as db, closing(sqlite3.connect(path)) as export:
            db.backup(export)

    def snapshot(self):
        with closing(sqlite3.connect((self._state / "core.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")

            def rows(sql):
                return [dict(row) for row in db.execute(sql)]

            conversations = rows("""
                SELECT d.id AS conversation_id,d.owner_id,d.character_id,d.rowid AS number,
                       d.state,d.version,d.title,d.metadata_revision,d.context_generation,d.context_boundary,
                       c.state AS character_state,c.permission_version,p.display_name
                FROM conversations d JOIN characters c ON (c.owner_id,c.id)=(d.owner_id,d.character_id)
                JOIN character_profiles p ON (p.owner_id,p.character_id)=(c.owner_id,c.id)
                ORDER BY number
            """)
            turns = rows("""
                SELECT q.operation,q.conversation_id,q.context_generation,q.withdrawn_at,
                       coalesce(t.state,'queued') AS state,b.metadata AS context
                FROM conversation_turns q LEFT JOIN turns t ON t.operation=q.operation
                LEFT JOIN context_builds b ON b.session=q.context_session ORDER BY q.rowid
            """)
            for turn in turns:
                turn["context"] = json.loads(turn["context"]) if turn["context"] else None
            receipts = rows("""
                SELECT owner_id,character_id,conversation_id,request_key,method,digest,result
                FROM conversation_receipts ORDER BY rowid
            """)
            for receipt in receipts:
                receipt["result"] = json.loads(receipt["result"])
            return {"schema": db.execute("PRAGMA user_version").fetchone()[0],
                    **{key: db.execute("SELECT count(*) FROM " + table).fetchone()[0] for key, table in (
                        ("live_admissions", "live_admissions"), ("proactive_attempts", "proactive_attempts"),
                        ("proactive_grants", "proactive_grants"), ("proactive_idle_uses", "proactive_idle_use"),
                        ("social_uses", "social_use"))},
                    "conversations": conversations, "turns": turns, "receipts": receipts,
                    "history": rows("SELECT seq,operation,kind,content,state FROM conversation_history ORDER BY seq"),
                    "foreign_key_errors": rows("PRAGMA foreign_key_check")}

    def seed(self, conversation_id, text):
        config = self.launch_configuration()
        session = bridge_request(config, "/ios04/session")
        operation = "ios09-fixture-" + uuid.uuid4().hex
        body = {**{key: session[key] for key in ENVELOPE}, "conversation_id": conversation_id,
                "operation": operation}
        reply = bridge_request(config, "/ios04/submit", {**body, "text": text})
        deadline = time.monotonic() + 8
        while reply["operation"]["turn_state"] != "completed":
            require(time.monotonic() < deadline, "Could not settle synthetic seed")
            time.sleep(0.03)
            reply = bridge_request(config, "/ios04/snapshot", body)
        return operation

    def _handle(self, path, value):
        if path not in OBSERVE:
            return super()._handle(path, value)
        # Faults are conditional on a valid, in-scope, current-generation request.
        # External activity uses a separate HTTP connection, before the write lock.
        if path == RESET and self.scenario_ready:
            with self._lock:
                self._check_body(path, value)
                owned = value["conversation_id"] == self._scope["conversation_id"]
                fresh = owned and value["core_generation"] == self._status()["generation"]
                conflict = fresh and self.induce_conflict
                if conflict:
                    self.induce_conflict = False
                if fresh and value["expected_context_generation"] == self.expected_dropped_generation:
                    self._drop_reset_response = True
            if conflict:
                self.external["watermark_operation"] = self.seed(self._scope["conversation_id"], "ios09 advanced watermark")
        event = {"route": path, "request": value}
        with self._lock:
            try:
                reply, drop = super()._handle(path, value)
                event.update(status=200, reply=reply, dropped=drop)
                if path == RESET:
                    event["context_window"] = self._rpc("conversation_context_window", **self._request_scope(value))
            except BridgeError as error:
                event.update(status=error.status, error=error.code)
                raise
            finally:
                event["sqlite"] = self.snapshot()
                event["index"] = len(self.events)
                self.events.append(event)
                with (self.output_directory / "observations.jsonl").open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(event, ensure_ascii=False) + "\n")
        if path == RESET and drop:
            self.advance_after_loss()
        return reply, drop

    def advance_after_loss(self):
        scope = self._scope
        self.external["later_operation"] = self.seed(scope["conversation_id"], "ios09 external after loss")
        preview = self._rpc("conversation_reset_preview", **scope)
        self.external["reset_key"] = "fixture-reset-after-loss-" + uuid.uuid4().hex
        self._rpc(METHOD, **scope, request_key=self.external["reset_key"], **{key: preview[key] for key in FIELDS})
        active = self._rpc("conversation_manage_get", **scope)
        self.external["archive_key"] = "fixture-archive-" + uuid.uuid4().hex
        self._rpc("conversation_archive_receipted", **scope, request_key=self.external["archive_key"],
                  expected_version=active["version"], expected_permission_version=preview["expected_permission_version"])
        old = self._status()
        os.kill(old["core_pid"], signal.SIGKILL)
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            try:
                new = self._status()
                if new["generation"] != old["generation"]:
                    self.external["generation_before"] = old["generation"]
                    self.external["generation_after"] = new["generation"]
                    return
            except BridgeError:
                pass
            time.sleep(0.04)
        raise BridgeError("core_restart_failed")


@contextmanager
def reset_fixture(output, *, native):
    output.mkdir(parents=True, exist_ok=True)
    bridge = ResetFixture(output, native)
    with bridge:
        scope = bridge._scope
        a = scope["conversation_id"]
        b = bridge._rpc("conversation_create", character_id=scope["character_id"])["conversation_id"]
        seed_a = bridge.seed(a, MARKER_A)
        seed_b = bridge.seed(b, MARKER_B)
        bridge.initial = bridge.snapshot()
        info = {**scope, "bridge_id": bridge.bridge_id, "conversation_a_id": a, "conversation_b_id": b,
                "seed_a": seed_a, "seed_b": seed_b,
                "initial_generation": next(r["context_generation"] for r in bridge.initial["conversations"]
                                           if r["conversation_id"] == a)}
        bridge.expected_dropped_generation = info["initial_generation"] + 1
        bridge.scenario_ready = True
        save(output / "fixture.json", info)
        save(output / "initial.json", bridge.initial)
        bridge.export_database(output / "initial.sqlite")
        try:
            yield bridge, info
        finally:
            if bridge._search_reads:
                capture_search_oracle(bridge, output / "search-oracle.json")
            save(output / "final.json", bridge.snapshot())
            bridge.export_database(output / "final.sqlite")
            save(output / "external.json", bridge.external)


@contextmanager
def reset_native_bridge(output):
    with reset_fixture(output, native=True) as (bridge, info):
        yield {"AETHERIA_CORE_RESET_CONFIG": json.dumps(bridge.launch_configuration()),
               "AETHERIA_CORE_RESET_FIXTURE": json.dumps(info)}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def profile(record, *, audit=False):
    keys = (*ZERO_COUNTERS, "social_uses")
    if audit:
        record = {key: record.get("context_reset_" + key) for key in (*keys, "schema")}
    return (valid_management_profile(record, schema_key="schema")
            and type(record.get("social_uses")) is int and record["social_uses"] == 0
            and (audit or record.get("foreign_key_errors") == []))


def row_for(snapshot, conversation):
    rows = [row for row in snapshot["conversations"] if row["conversation_id"] == conversation]
    require(len(rows) == 1, "Missing SQLite conversation")
    return rows[0]


def user_sequence(snapshot, conversation):
    operations = {row["operation"] for row in snapshot["turns"] if row["conversation_id"] == conversation}
    return max((row["seq"] for row in snapshot["history"] if row["operation"] in operations
                and row["kind"] == "user"), default=0)


def reset_receipts(snapshot):
    return {row["request_key"]: row for row in snapshot["receipts"] if row["method"] == METHOD}


def verify_http(events, info):
    for index, event in enumerate(events):
        snapshot = event["sqlite"]
        require(event["index"] == index and profile(snapshot), "Invalid SQLite observation")
        request = event["request"]
        route = event["route"]
        if event["status"] != 200:
            continue
        reply = event["reply"]
        require(reply["bridge_id"] == info["bridge_id"] and reply["owner_id"] == info["owner_id"]
                and reply["character_id"] == info["character_id"], "Mixed HTTP authority")
        if route not in (PREVIEW, RESET):
            continue
        require(all(request[k] == reply[k] for k in ENVELOPE), "HTTP scope or Core generation differs")
        row = row_for(snapshot, reply["conversation_id"])
        if route == PREVIEW:
            pending = Counter(turn["state"] for turn in snapshot["turns"]
                              if turn["conversation_id"] == row["conversation_id"]
                              and turn["context_generation"] == row["context_generation"]
                              and turn["withdrawn_at"] is None
                              and turn["state"] in ("queued", "dispatching", "running", "cancelling", "unknown"))
            expected = {**{key: row[key] for key in SCOPE | {"number", "title"}}, "pending": dict(pending),
                        "character_name": row["display_name"], "expected_version": row["version"],
                        "expected_permission_version": row["permission_version"],
                        "expected_context_generation": row["context_generation"],
                        "expected_user_seq": user_sequence(snapshot, row["conversation_id"])}
            require(reply["preview"] == expected, "Preview differs from SQLite watermark, counts or scope")
        else:
            key = request["request_key"]
            receipt = reset_receipts(snapshot).get(key)
            payload = {**{k: reply[k] for k in SCOPE}, **{k: request[k] for k in FIELDS}}
            require(receipt and reply["request_key"] == key and receipt["digest"] == digest(payload)
                    and receipt["result"] == reply["receipt"]
                    and all(receipt[k] == reply[k] for k in SCOPE), "HTTP reset does not match SQL receipt and CAS")
            require(reply["receipt"]["context_boundary"] == request["expected_user_seq"]
                    and reply["receipt"]["context_generation"] == request["expected_context_generation"] + 1
                    and reply["receipt"]["version"] == request["expected_version"],
                    "Durable observation has the wrong boundary, lifecycle or generation")
            require(reply["current"] == {k: row[k] for k in CURRENT_FIELDS},
                    "HTTP current differs from contemporaneous SQLite")
            window = event["context_window"]
            require(window["items"] == [], "Current Core window contains pre-reset turns")


def verify_reset(runtime, record, *, native):
    info, initial, final, audit, external = (load(runtime / (name + ".json"))
        for name in ("fixture", "initial", "final", "audit", "external"))
    events = [json.loads(line) for line in (runtime / "observations.jsonl").read_text().splitlines()]
    verify_http(events, info)
    require(profile(initial) and profile(final) and profile(audit, audit=True), "Wrong schema or extended activity")
    require(all(audit[key] is False for key in ("context_reset_previews_truncated", "context_reset_replies_truncated"))
            and audit["context_reset_matches_ledger"] is True and audit["context_reset_response_dropped"] is True,
            "Incomplete reset bridge evidence")
    require(audit["bridge_id"] == info["bridge_id"]
            and all(audit["scope"][k] == info[k] for k in SCOPE), "Mixed SQLite authority")
    require(record["scenario"] == ("reset-native" if native else "reset-network"), "Wrong evidence stage")
    a, b = info["conversation_a_id"], info["conversation_b_id"]
    observations = record["observations"]
    expected = ["cancel-preview", "cancelled", "conflict-preview", "conflict", "normal-preview", "normal",
                "loss-preview", "unknown", "offline", "reconnected"]
    if native:
        expected.append("home")
    expected.append("recovered")
    require([step["kind"] for step in observations] == expected, "Missing or reordered reset operation")
    previews = iter([e for e in events if e["route"] == PREVIEW and e["status"] == 200])
    writes = [e for e in events if e["route"] == RESET]
    # Native interaction submits exactly four POSTs. The network probe also tests
    # stale process credentials, wrong permission and an altered payload.
    require([e["status"] for e in writes] == ([409, 200, 200, 200] if native
            else [409, 409, 200, 200, 409, 200, 409]), "Missing or unexpected actual reset POST")
    conflict, normal, loss, recovered = (writes if native else [writes[i] for i in (0, 2, 3, 5)])
    for step in observations:
        kind = step["kind"]
        require(all(step[k] == info[k] for k in ("bridge_id", *SCOPE))
                and step["core_generation"] in audit["core_generations"], "Mixed fixture or wrong Swift authority")
        if kind.endswith("-preview"):
            event = next(previews, None)
            require(event is not None and event["reply"]["preview"] == step["preview"]
                    and event["reply"]["core_generation"] == step["core_generation"], "Swift preview differs from its HTTP")
            if kind == "conflict-preview":
                require(not reset_receipts(event["sqlite"]), "Cancelling the preview wrote a reset")
            continue
        if kind == "cancelled":
            require(step["pending"] is False and "request_key" not in step and "preview" not in step, "Cancel allocated a command")
            continue
        event = {"conflict": conflict, "normal": normal, "recovered": recovered}.get(kind, loss)
        body = event["request"]
        require(step["request_key"] == body["request_key"] and step["payload"] == {k: body[k] for k in FIELDS},
                "Wrong reset key or modified CAS payload")
        if kind == "conflict":
            require(step.get("error") == event["error"] == "version_conflict" and step["pending"] is False
                    and step["request_key"] not in reset_receipts(event["sqlite"]), "Conflict incorrectly recorded as a write")
        elif kind in ("normal", "recovered"):
            require(step["result_key"] == step["request_key"] and step["pending"] is False and not event["dropped"]
                    and step["core_generation"] == event["reply"]["core_generation"]
                    and step["receipt"] == event["reply"]["receipt"] and step["current"] == event["reply"]["current"],
                    "Incorrect Swift receipt or current projection")
        else:
            require(step["pending"] is True and step.get("error") == "reset_unknown" and loss["dropped"]
                    and step["result_key"] == normal["request"]["request_key"],
                    "An unresolved write replaced the last known result or lost its original identity")
    require(next(previews, None) is None, "Unobserved preview")
    observed = {step["kind"]: step for step in observations}
    for preview_kind, write in (("conflict-preview", conflict), ("normal-preview", normal), ("loss-preview", loss)):
        preview = observed[preview_kind]["preview"]
        require(all(write["request"][field] == preview[field] for field in FIELDS),
                "Confirmation silently replaced the preview CAS")
    require(user_sequence(conflict["sqlite"], a) > conflict["request"]["expected_user_seq"],
            "The conflict did not come from a newer user watermark")
    require(observed["reconnected"]["core_generation"] == external["generation_after"]
            and observed["unknown"]["core_generation"] == external["generation_before"]
            and external["generation_before"] != external["generation_after"]
            and (not native or observed["home"]["core_generation"] == external["generation_after"]),
            "Missing handshake after actual Core restart")
    require(len({e["request"]["request_key"] for e in (conflict, normal, loss)}) == 3
            and {k: loss["request"][k] for k in FIELDS | {"request_key"}} ==
                {k: recovered["request"][k] for k in FIELDS | {"request_key"}}, "Incorrect confirmation/recovery keys")
    old, current = recovered["reply"]["receipt"], recovered["reply"]["current"]
    require(old == loss["reply"]["receipt"] and current["context_generation"] == old["context_generation"] + 1
            and current["context_boundary"] > old["context_boundary"] and current["state"] == "archived",
            "Old receipt replaced latest reset, boundary or archive projection")
    durable = reset_receipts(final)
    require(set(durable) == {normal["request"]["request_key"], loss["request"]["request_key"], external["reset_key"]}
            and {r["request_key"] for r in audit["context_reset_receipts"]} ==
                {normal["request"]["request_key"], loss["request"]["request_key"]},
            "Unexpected durable reset keys")
    for item in audit["context_reset_receipts"]:
        require(durable[item["request_key"]] == item, "Final SQL receipt and Core bridge audit differ")
    require(row_for(initial, b) == row_for(final, b), "B conversation projection changed")
    b_ops = {t["operation"] for t in initial["turns"] if t["conversation_id"] == b}
    require(b_ops == {info["seed_b"]} and [t for t in initial["turns"] if t["conversation_id"] == b] ==
            [t for t in final["turns"] if t["conversation_id"] == b]
            and [h for h in initial["history"] if h["operation"] in b_ops] ==
                [h for h in final["history"] if h["operation"] in b_ops], "B history or operations changed")
    final_history = {item["seq"]: item for item in final["history"]}
    require(all(final_history.get(item["seq"]) == item for item in initial["history"]), "Original history erased or changed")
    checks = record["checks"]
    new = checks["new_operation"]
    expected_ops = {info["seed_a"], info["seed_b"], external["watermark_operation"], external["later_operation"], new}
    if native:
        expected_ops.add(checks["original_operation"])
    require(len(expected_ops) == (6 if native else 5), "Operation missing or duplicate")
    require({t["operation"] for t in final["turns"]} == expected_ops, "Incomplete SQLite operation evidence")
    verify_core_audit(audit, expected_submissions=len(expected_ops))
    new_turn = next(t for t in final["turns"] if t["operation"] == new)
    prior = next(t for t in final["turns"] if t["operation"] == external["watermark_operation"])
    require(prior["context"]["included_turns"] >= 1
            and prior["context"]["context_generation"] == info["initial_generation"],
            "The synthetic old marker never reached a prior Core build")
    context = new_turn["context"]
    first = normal["reply"]["receipt"]
    require(new_turn["conversation_id"] == a and new_turn["context_generation"] == first["context_generation"]
            and context["scope"]["conversation_id"] == a and context["context_generation"] == first["context_generation"]
            and context["context_boundary"] == first["context_boundary"] and context["included_turns"] == 0
            and context["omitted_turns"] == 0 and len(context["hash"]) == 64
            and any(h["operation"] == new and h["content"] == NEW_TEXT for h in final["history"]),
            "New turn did not build actual Core context at the reset boundary")
    if native:
        require(observed["normal"]["previous_operation"] == checks["original_operation"]
                and observed["recovered"]["is_archived"] is True
                and checks["draft_a"] == "retained draft alpha" and checks["draft_b"] == "isolate draft bravo"
                and checks["draft_before_normal"] == checks["draft_after_normal"] == NEW_TEXT,
                "Native workspace, draft or archive isolation failed")
        original = next(t for t in final["turns"] if t["operation"] == checks["original_operation"])
        require(original["conversation_id"] == a and original["state"] == "cancelled"
                and original["context_generation"] == info["initial_generation"]
                and observed["recovered"]["previous_operation"] == new
                and observed["recovered"]["explicit_sends"] == 2
                and observed["normal"]["explicit_sends"] == 1, "Missing original or new explicit chat receipt")
        management = [e for e in events if e["route"] in WRITES]
        require(len(management) == 2 and management[0]["dropped"] and not management[1]["dropped"]
                and management[0]["request"] == management[1]["request"], "IOS-08 pending write was not reconciled once")
        histories = [verify_history_pages([checks[key]], _view(audit, conversation))
                     for key, conversation in (("history_a", a), ("history_b", b))]
        require(all(histories), "Missing complete history observations")
        scoped = _view(audit, a)
        verify_search_records([checks["search"]], scoped, load(runtime / "search-oracle.json"))
        verify_location_records([checks["location"]], scoped)
        located = checks["location"]["location"]["page"]["items"]
        require(any(row["operation"] == info["seed_a"] and row["content"] == MARKER_A for row in located),
                "Old original was not read")
    else:
        require([writes[i]["error"] for i in (1, 4, 6)] == ["version_conflict", "stale_core", "id_conflict"],
                "Missing HTTP permission, process-generation or altered-payload rejection")
        rejected_previews = [e["error"] for e in events if e["route"] == PREVIEW and e["status"] != 200]
        require(rejected_previews == [checks["foreign_role"], checks["archived_preview"]]
                == ["scope_mismatch", "archived"], "Missing archived or foreign scope negative")
        for key, target in (("history_a", a), ("history_b", b)):
            require(any(e["route"] == "/ios04/history" and e["status"] == 200
                        and e["reply"]["conversation_id"] == target
                        and [item["seq"] for item in e["reply"]["history"]["items"]] == checks[key]
                        for e in events), "Swift full history differs from its HTTP and SQLite authority")
    return {"status": "passed", "bridge_id": info["bridge_id"], "schema": final["schema"],
            **{key: final[key] for key in (*ZERO_COUNTERS, "social_uses")},
            "operations": len(expected_ops), "observations": len(events), "swift_observations": len(observations),
            "reset_writes": len(writes), "durable_reset_keys": sorted(durable), "context_build": context,
            "historical_receipt": old, "latest_current": current, "normal_receipt": first}


def verify_negative_cases(runtime, accepted, independent):
    """Use the real native evidence and an independently executed network observation."""
    variants = {}
    for name in ("wrong-key", "wrong-boundary", "wrong-generation", "missing-operation",
                 "historical-receipt-as-current", "mixed-fixture"):
        record = deepcopy(accepted)
        recovered = record["observations"][-1]
        if name == "wrong-key":
            recovered["request_key"] += "-wrong"
        elif name == "wrong-boundary":
            recovered["receipt"]["context_boundary"] += 1
        elif name == "wrong-generation":
            recovered["receipt"]["context_generation"] += 1
        elif name == "missing-operation":
            record["checks"]["new_operation"] = "missing-operation"
        elif name == "historical-receipt-as-current":
            recovered["current"].update({k: recovered["receipt"][k] for k in
                                         ("context_generation", "context_boundary", "version", "state")})
        else:
            record["observations"][0] = independent["observations"][0]
        try:
            verify_reset(runtime, record, native=True)
        except (RuntimeError, ValueError) as error:
            variants[name] = str(error)
        else:
            raise ValueError(f"Native evidence accepted corruption: {name}")
    return variants


def verify_native(runtime, exported, independent=None):
    manifest = load(exported / "manifest.json")
    matches = [(test, item) for test in manifest for item in test["attachments"]
               if item["suggestedHumanReadableName"].startswith("reset-native_")]
    require(len(matches) == 1, "Expected one formal IOS-09 native attachment")
    test, item = matches[0]
    require("testCoreContextReset" in test["testIdentifier"], "Wrong native attachment origin")
    raw = (exported / item["exportedFileName"]).read_bytes()
    require(len(raw) <= 2_000_000, "Oversized native evidence")
    record = json.loads(raw)
    joined = verify_reset(runtime, record, native=True)
    if independent is not None:
        require(independent["scenario"] == "reset-network"
                and independent["observations"][0]["bridge_id"] != joined["bridge_id"],
                "Network and native fixtures are not independent")
        save(runtime / "reset-negative-evidence.json", verify_negative_cases(runtime, record, independent))
    (runtime / "reset-native.json").write_bytes(raw)
    joined["attachment"] = {"sha256": sha256(raw).hexdigest(), "source": item["exportedFileName"],
                            "test": test["testIdentifier"]}
    save(runtime / "reset-joined.json", joined)
