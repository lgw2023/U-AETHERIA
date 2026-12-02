"""IOS-10 independent, synthetic network and native authorities."""
from contextlib import closing, contextmanager
import json
import os
import signal
import sqlite3
import time
import uuid

from core_test_support import CoreBridge, verify_core_audit
from core_bridge import BridgeError
from core_bridge.role_selection import CHARACTERS, CONVERSATIONS, SESSION, ROUTES
from history_test_support import bridge_request, digest
from conversation_test_support import _view
from search_test_support import build_search_oracle, verify_search_records, verify_location_records
from reset_test_support import ENVELOPE, require, save, load
from aetheria_m0.store import VERSION

ZERO = ("live_admissions", "proactive_attempts", "proactive_grants", "proactive_idle_use", "social_use")
TABLES = ("characters", "character_profiles", "conversations", "conversation_turns", "conversation_history",
          "conversation_receipts", "identity_receipts", *ZERO)


class RoleFixture(CoreBridge):
    def __init__(self, output):
        super().__init__(output_directory=output, multi_conversation=True, role_selection=True,
                         conversation_management=True, context_reset=True, drop_reset_response=True, drop_management_response=True)
        self.events = []
        self.client_started = False
        self.conflict_target = None

    def snapshot(self):
        with closing(sqlite3.connect((self._state / "core.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            roles = [dict(r) for r in db.execute("""
                SELECT c.owner_id,c.id character_id,c.state,c.permission_version,p.version profile_version,p.display_name
                FROM characters c JOIN character_profiles p ON (p.owner_id,p.character_id)=(c.owner_id,c.id)
                ORDER BY c.id""")]
            chats = [dict(r) for r in db.execute("""
                SELECT owner_id,character_id,id conversation_id,rowid number,state,version,metadata_revision,title,created_at
                FROM conversations ORDER BY id""")]
            return {"roles": roles, "conversations": chats, "schema": db.execute("PRAGMA user_version").fetchone()[0],
                    "counts": {table: db.execute("SELECT count(*) FROM " + table).fetchone()[0] for table in TABLES}}

    def _handle(self, path, value):
        with self._lock:
            if path not in ROUTES:
                result, dropped = super()._handle(path, value)
                if path == "/ios09/reset" and dropped:
                    prior = self._status()
                    os.kill(prior["core_pid"], signal.SIGKILL)
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        try:
                            if self._status()["generation"] != prior["generation"]:
                                break
                        except BridgeError:
                            pass
                        time.sleep(.04)
                    else:
                        raise BridgeError("core_restart_failed")
                return result, dropped
            if path == SESSION and self.conflict_target and value.get("target_conversation_id") == self.conflict_target:
                self._check_body(path, value)
                if value["core_generation"] != self._status()["generation"]:
                    raise BridgeError("stale_core", 409)
                self._rpc("conversation_rename_receipted", owner_id=self._scope["owner_id"],
                          character_id=value["target_character_id"], conversation_id=self.conflict_target,
                          expected_permission_version=value["expected_permission_version"],
                          expected_metadata_revision=value["expected_metadata_revision"],
                          request_key=uuid.uuid4().hex, title="Updated B")
                self.conflict_target = None
            before = self.snapshot()
            event = {"route": path, "request": value, "client": self.client_started, "sqlite": before}
            try:
                reply, dropped = super()._handle(path, value)
                event["reply"] = reply
                return reply, dropped
            except BridgeError as error:
                event.update(error=error.code, status=error.status)
                raise
            finally:
                event["after"] = self.snapshot()
                self.events.append(event)
                with (self.output_directory / "observations.jsonl").open("a") as stream:
                    stream.write(json.dumps(event) + "\n")


def project(event):
    snap, request, path = event["sqlite"], event["request"], event["route"]
    owner = event["reply"]["owner_id"]
    roles = [r for r in snap["roles"] if r["owner_id"] == owner and r["state"] == "active"]
    cursor = request.get("cursor")
    after = cursor["after"] if cursor else ""
    if path == CHARACTERS:
        items = [r for r in roles if r["character_id"] > after]
        following = {"owner_id": owner, "after": items[15]["character_id"]} if len(items) > 16 else None
        return {"characters": {"items": items[:16], "next_cursor": following}}
    role = next(r for r in roles if r["character_id"] == request["target_character_id"])
    require(role["permission_version"] == request["expected_permission_version"] and
            role["profile_version"] == request["expected_profile_version"], "SQLite character stamp differs")
    chats = [{k: v for k, v in row.items() if k not in ("owner_id", "character_id")}
             for row in snap["conversations"] if row["owner_id"] == owner and row["character_id"] == role["character_id"]
             and row["state"] == "active" and row["conversation_id"] > after]
    if path == CONVERSATIONS:
        parent = {k: role[k] for k in ("display_name", "state", "permission_version")}
        following = None if len(chats) <= 16 else {"owner_id": owner, "character_id": role["character_id"],
            "filter_state": "active", "permission_version": role["permission_version"], "after": chats[15]["conversation_id"]}
        return {"character": role, "conversations": {"parent": parent, "items": chats[:16], "next_cursor": following}}
    row = next(c for c in chats if c["conversation_id"] == request["target_conversation_id"])
    require(row["version"] == request["expected_version"] and row["metadata_revision"] == request["expected_metadata_revision"],
            "SQLite conversation stamp differs")
    return {"selection": {"owner_id": owner, "character_id": role["character_id"], "conversation_id": row["conversation_id"],
                          "character": role, "conversation": {k: v for k, v in row.items() if k != "created_at"}}}


@contextmanager
def role_fixture(output):
    output.mkdir(parents=True, exist_ok=True)
    with RoleFixture(output) as bridge:
        cfg = bridge.launch_configuration()
        a = bridge_request(cfg, "/ios04/session")
        source = {k: a[k] for k in ENVELOPE}
        def create(name):
            return bridge._rpc("character_create", profile={"display_name": name})["character_id"]
        b = create(a["display_name"])
        empty = create("Empty")
        for index in range(15):
            create(f"Fixture {index + 1}")
        b1, b2 = [bridge._rpc("conversation_create", character_id=b)["conversation_id"] for _ in range(2)]
        # Seed B using the same private HTTP selection contract as a real client.
        cursor = None
        while True:
            page = bridge_request(cfg, CHARACTERS, {**source, "cursor": cursor})["characters"]
            role = next((r for r in page["items"] if r["character_id"] == b), None)
            if role:
                break
            cursor = page["next_cursor"]
            require(cursor is not None, "Seed role missing")
        target = {**source, "target_character_id": b, "expected_permission_version": role["permission_version"],
                  "expected_profile_version": role["profile_version"]}
        page = bridge_request(cfg, CONVERSATIONS, {**target, "cursor": None})["conversations"]
        row = next(r for r in page["items"] if r["conversation_id"] == b1)
        bridge_request(cfg, SESSION, {**target, "target_conversation_id": b1, "expected_version": row["version"],
                                      "expected_metadata_revision": row["metadata_revision"]})
        seeds = []
        for character, chat, text in [(a["character_id"], a["conversation_id"], "role alpha history"),
                                      (b, b1, "role bravo history")]:
            operation = uuid.uuid4().hex
            body = {**source, "character_id": character, "conversation_id": chat, "operation": operation}
            reply = bridge_request(cfg, "/ios04/submit", {**body, "text": text})
            deadline = time.monotonic() + 10
            while reply["operation"]["turn_state"] != "completed":
                require(time.monotonic() < deadline, "Seed failed")
                time.sleep(.04)
                reply = bridge_request(cfg, "/ios04/snapshot", body)
            seeds.append(operation)
        info = {"bridge_id": bridge.bridge_id, "owner": a["owner_id"], "a": a["character_id"], "a1": a["conversation_id"],
                "b": b, "b1": b1, "b2": b2, "empty": empty, "seeds": seeds}
        save(output / "fixture.json", info)
        bridge.client_started = True
        bridge.conflict_target = b1
        try:
            yield bridge, info
        finally:
            with closing(sqlite3.connect((bridge._state / "core.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
                with closing(sqlite3.connect(output / "final.sqlite")) as dest:
                    db.backup(dest)


@contextmanager
def role_native_bridge(output):
    with role_fixture(output) as (bridge, fixture):
        yield {"AETHERIA_CORE_ROLES_CONFIG": json.dumps(bridge.launch_configuration()),
               "AETHERIA_CORE_ROLES_FIXTURE": json.dumps(fixture)}


def equivalent(left, right):
    # Python's True == 1 must not admit a forged version in a JSON receipt.
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def join_observations(info, record, events):
    observed = []
    selected_chats = [info["a1"]]
    anchor = (info["a"], info["a1"])
    for event in events:
        snap = event["sqlite"]
        require(snap == event["after"], "Role read modified SQLite")
        require(snap["schema"] == VERSION and all(snap["counts"][k] == 0 for k in ZERO), "Unexpected profile")
        if "reply" not in event:
            continue
        reply = event["reply"]
        envelope = {k: reply[k] for k in (*ENVELOPE, "owner_id", "protocol")}
        require(envelope["owner_id"] == info["owner"] and envelope["bridge_id"] == info["bridge_id"] and
                all(envelope[k] == event["request"][k] for k in ENVELOPE), "Source envelope mismatch")
        require(equivalent(reply, {**envelope, **project(event)}), "Reply differs from observation-time SQLite")
        if event["client"]:
            require((reply["character_id"], reply["conversation_id"]) == anchor, "Unconfirmed source")
            observed.append(reply)
            if event["route"] == SESSION:
                selected = reply["selection"]
                anchor = (selected["character_id"], selected["conversation_id"])
                selected_chats.append(anchor[1])
    require(equivalent(record["observations"], observed) and observed, "Client and HTTP projections differ")
    require(selected_chats == record["bindings"], "Missing or unexpected adopted handshake")
    require(any(e["request"].get("cursor") for e in events if e["client"] and e["route"] == CHARACTERS),
            "Missing client pagination")
    require(any(e.get("error") == "version_conflict" and e["route"] == SESSION for e in events), "Missing stale selection")
    require(any(r.get("character", {}).get("character_id") == info["empty"] and not r["conversations"]["items"]
                for r in observed), "Missing empty role")
    return len(observed)


def verify_operations(info, record, audit):
    require(len(set(info["seeds"])) == 2 and record["operation"] not in info["seeds"]
            and {*info["seeds"], record["operation"]} == {r["id"] for r in audit["operations"]},
            "Missing or extra operation")
    require(record["bridge_id"] == info["bridge_id"] == audit["bridge_id"], "Mixed fixture")


def verify(output, record, native):
    info = load(output / "fixture.json")
    audit = load(output / "audit.json")
    verify_core_audit(audit, expected_submissions=3)
    verify_operations(info, record, audit)
    require(audit["role_grants_match_ledger"] and not audit["role_observations_truncated"], "Incomplete bridge ledger")
    require(record["bindings"] == [info["a1"], info["b1"], info["b2"], info["b1"], info["a1"]], "Incorrect accepted workspaces")
    receipt, = audit["context_reset_receipts"]
    first, replay = audit["context_reset_attempts"]
    require(first == replay and first["request_key"] == receipt["request_key"] == record["reset_key"]
            and first["payload_sha256"] == receipt["digest"] and receipt["character_id"] == info["b"]
            and receipt["conversation_id"] == info["b2"] and len(audit["core_generations"]) == 2
            and audit["context_reset_response_dropped"] and audit["context_reset_matches_ledger"], "Reset replay mismatch")
    operation = next(row for row in audit["operations"] if row["id"] == record["operation"])
    require(operation["character_id"] == info["b"] and operation["conversation_id"] == info["b1"] and
            operation["turn_state"] == ("cancelled" if native else "completed"), "Foreign operation receipt")
    if native:
        require(record["reset_before"]["payload"] == record["reset_after"]["payload"] and
                record["reset_after"]["result_key"] == receipt["request_key"], "Native reset params differ")
        require(record["search"]["conversation_id"] == record["original"]["conversation_id"] == info["a1"] and
                record["search"]["character_id"] == record["original"]["character_id"] == info["a"], "Foreign search")
        require(record["reset_before"]["character_id"] == record["reset_after"]["character_id"] == info["b"] and
                record["reset_before"]["conversation_id"] == record["reset_after"]["conversation_id"] == info["b2"] and
                record["reset_before"]["core_generation"] != record["reset_after"]["core_generation"], "Native restart binding")
        view = _view(audit, info["a1"])
        query = record["search"]["query"]
        with closing(sqlite3.connect((output / "final.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            oracle = build_search_oracle(db, view["scope"], view["search_reads"], {digest(query): query},
                                         bridge_id=info["bridge_id"], generations=audit["core_generations"])
        save(output / "search-joined.json", {"search": verify_search_records([record["search"]], view, oracle),
                                             "location": verify_location_records([record["original"]], view)})
        management = record["management"]
        require(management[-1]["result_key"] == management[-2]["command"]["request_key"]
                and management[-1]["receipt"]["conversation_id"] == info["b2"]
                and len(audit["management_writes"]) == 2 and audit["management_writes_match_ledger"]
                and audit["management_writes"][-1]["request_key"] == management[-1]["result_key"]
                and equivalent(audit["management_writes"][-1]["receipt"], management[-1]["receipt"]),
                "Foreign management receipt")
    events = [json.loads(line) for line in (output / "observations.jsonl").read_text().splitlines()]
    require(audit["search_reads_match_ledger"] and audit["location_reads_match_ledger"] and audit["history_reads_match_ledger"], "History evidence differs")
    count = join_observations(info, record, events)
    require(len([e for e in events if "reply" in e]) == len(audit["role_observations"]), "Incomplete HTTP trace")
    summary = {"status": "passed", "native": native, "observations": count, "http_sqlite": len(events),
               "schema": VERSION, "zero": {k: audit["role_" + k] for k in ZERO}, "operations": audit["operation_count"]}
    save(output / "joined.json", summary)
    return summary


def verify_native(output, exported, independent):
    matches = [a for test in load(exported / "manifest.json") for a in test["attachments"]
               if a["suggestedHumanReadableName"].startswith("roles-native_")]
    require(len(matches) == 1, "Missing unique roles-native attachment")
    record = load(exported / matches[0]["exportedFileName"])
    require(independent and independent["bridge_id"] != record["bridge_id"], "Missing independent role authority")
    return verify(output, record, True)
