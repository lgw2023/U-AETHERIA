"""One native workspace across chat, history, memory and persona, with a durable join."""

from contextlib import closing, contextmanager
from hashlib import sha256
import json
import sqlite3
import time
from uuid import uuid4

from core_test_support import CoreBridge, verify_core_audit
from core_bridge import BridgeError
from core_bridge.memory_center import ROUTES as MEMORY_ROUTES, SEARCH
from core_bridge.persona_center import ROUTES as PERSONA_ROUTES, CONTROL, OUTCOME
from history_test_support import bridge_request
from persona_test_support import check_point, read_db
from purpose_oracle import counts, file_sha256, read_purpose, require_profile, require_unchanged, verify_audit
from reset_test_support import ENVELOPE, load, require, save

TEST_NAME = "PreviewSmokeTests/testCoreIntegratedWorkspace()"
MESSAGE = "ios14 original turn"
DRAFT = "ios14 unsent draft"
HISTORY_ROUTES = {"/ios04/history", "/ios04/history-search", "/ios04/history-locate"}


class WorkspaceFixture(CoreBridge):
    def __init__(self, output):
        super().__init__(output_directory=output, multi_conversation=True, role_selection=True,
                         memory_center=True, persona_center=True, drop_persona_response=True,
                         context_reset=True, conversation_management=True)
        self.recording = False
        self.sequence = 0
        self.outcome_unavailable = True

    def _handle(self, path, value):
        if not self.recording or path not in MEMORY_ROUTES | PERSONA_ROUTES | HISTORY_ROUTES | {"/ios04/submit"}:
            return super()._handle(path, value)
        with self._lock:
            self.sequence += 1
            point = self.output_directory / f"point-{self.sequence:03}.sqlite"
            entry = dict(path=path, body=value, sqlite=point.name)
            try:
                if path == OUTCOME and self.outcome_unavailable:
                    # The first automatic lookup cannot resolve the lost
                    # confirmation. Home and explicit recovery use the same key.
                    self._check_body(path, value)
                    self.outcome_unavailable = False
                    raise BridgeError("core_unavailable")
                reply, dropped = super()._handle(path, value)
                entry.update(reply=reply, dropped=dropped)
                return reply, dropped
            except BridgeError as error:
                entry["error"] = error.code
                raise
            finally:
                self.copy_sqlite(point)
                entry["sqlite_sha256"] = file_sha256(point)
                with (self.output_directory / "http.jsonl").open("a") as log:
                    log.write(json.dumps(entry, ensure_ascii=False) + "\n")


def active_settings(scope):
    return dict(owner_id=scope["owner_id"], character_id=scope["character_id"],
                version=4, enabled=1, frequency="rare", quiet_start=60, quiet_end=120,
                paused_until=4102444700000, next_due=4102444800000,
                content_mode="local", grant_id=None, adaptive_pacing=1)


@contextmanager
def workspace_native_bridge(output):
    output.mkdir(mode=0o700, parents=True)
    with WorkspaceFixture(output) as bridge:
        config = bridge.launch_configuration()
        session = bridge_request(config, "/ios04/session")
        anchor = {key: session[key] for key in ENVELOPE}
        seed = dict(anchor, operation=uuid4().hex)
        reply = bridge_request(config, "/ios04/submit", dict(seed, text="我喜欢咖啡"))
        deadline = time.monotonic() + 10
        while reply["operation"]["turn_state"] != "completed":
            require(time.monotonic() < deadline, "Workspace memory seed did not complete")
            time.sleep(.025)
            reply = bridge_request(config, "/ios04/snapshot", seed)
        history = bridge_request(config, "/ios04/history", dict(anchor, cursor=None))
        source = next(row["source_event_id"] for row in history["history"]["items"] if row["kind"] == "user")
        scope = dict(bridge._scope)
        candidate = bridge._rpc("memory_extract", owner_id=scope["owner_id"],
                                character_id=scope["character_id"], source_event_id=source, allow=True)
        approved = bridge._rpc("memory_review", character_id=scope["character_id"],
                               target_id=candidate["candidate_id"], request_key="ios14-seed-memory",
                               change=dict(action="accept", expected_version=1))
        # A preexisting local schedule exercises real non-default values, with
        # no timer due and no model recipient. No iOS request creates this row.
        with closing(sqlite3.connect(bridge._state / "core.sqlite")) as db, db:
            db.execute("""INSERT INTO proactive_settings
                (owner_id,character_id,version,enabled,frequency,quiet_start,quiet_end,
                 paused_until,next_due,content_mode,grant_id,adaptive_pacing)
                VALUES (:owner_id,:character_id,:version,:enabled,:frequency,:quiet_start,:quiet_end,
                        :paused_until,:next_due,:content_mode,:grant_id,:adaptive_pacing)""", active_settings(scope))
        baseline = output / "before.sqlite"
        bridge.copy_sqlite(baseline)
        fixture = dict(anchor=anchor, owner=scope["owner_id"], scope=scope, seed=seed["operation"],
                       memory_id=approved["memory_id"], memory_version=approved["memory_version"],
                       baseline_sha256=file_sha256(baseline))
        save(output / "fixture.json", fixture)
        bridge.recording = True
        yield {"AETHERIA_CORE_WORKSPACE_CONFIG": json.dumps(config),
               "AETHERIA_CORE_WORKSPACE_FIXTURE": json.dumps(fixture)}


def observed(events, routes):
    return [dict(route=e["path"].split("/")[-1], body=e["body"], reply=e["reply"])
            for e in events if e["path"] in routes and "reply" in e and not e["dropped"]]


def verify_workspace(output, attachments):
    entries = [item for test in load(attachments / "manifest.json") if test["testIdentifier"] == TEST_NAME
               for item in test["attachments"] if item["suggestedHumanReadableName"].startswith("workspace-native_")]
    require(len(entries) == 1, "Missing unique workspace native attachment")
    record = load(attachments / entries[0]["exportedFileName"])
    fixture, audit = load(output / "fixture.json"), load(output / "audit.json")
    require(record["bridge_id"] == fixture["anchor"]["bridge_id"] == audit["bridge_id"], "Mixed workspace bridges")
    verify_core_audit(audit, expected_submissions=2)
    baseline = read_purpose(output / "before.sqlite", digest=fixture["baseline_sha256"])
    require_profile(baseline, settings=[active_settings(fixture["scope"])])
    require_unchanged(verify_audit(output, audit), baseline)

    events = [json.loads(line) for line in (output / "http.jsonl").read_text().splitlines()]
    for index, event in enumerate(events, start=1):
        require(event["sqlite"] == f"point-{index:03}.sqlite", "Workspace snapshot sequence changed")
        point = output / event["sqlite"]
        require_unchanged(read_purpose(point, digest=event["sqlite_sha256"]), baseline)
        if event["path"] in PERSONA_ROUTES:
            with read_db(point) as db:
                check_point(db, event, fixture)
    require(record["memory"] == observed(events, MEMORY_ROUTES), "Memory UI evidence differs from HTTP")
    require(record["persona"] == observed(events, PERSONA_ROUTES), "Persona UI evidence differs from HTTP")
    submit, = [e for e in events if e["path"] == "/ios04/submit"]
    command, = [e for e in events if e["path"] == CONTROL]
    unavailable, outcome = [e for e in events if e["path"] == OUTCOME]
    key = command["body"]["request_key"]
    require(command["dropped"] and unavailable["error"] == "core_unavailable"
            and unavailable["body"] == outcome["body"] == command["body"]
            and outcome["reply"]["outcome"] == "committed" and audit["persona_receipts_match_ledger"],
            "Original persona request was not reconciled through its historical outcome")
    require(all(e["body"][k] == v for e in events for k, v in fixture["anchor"].items()),
            "Workspace route changed scope")
    operation = submit["body"]["operation"]
    seed_operation = fixture["seed"]
    require(record["operation"] == operation and record["draft"] == DRAFT and record["submission_count"] == 1,
            "Draft or explicit operation changed during navigation")
    require(set(audit["submissions_per_operation"]) == {operation, seed_operation}, "Unexpected submitted operation")
    require(submit["body"]["text"] == MESSAGE, "Unexpected original input")
    with read_db(output / "purpose-final.sqlite") as db:
        scope = tuple(fixture["scope"][k] for k in ("owner_id", "character_id", "conversation_id"))
        original, = db.execute("""SELECT h.seq,e.message_id,h.content,h.operation,ct.id AS turn_id
            FROM conversation_history h JOIN conversation_turns ct ON h.operation=ct.operation
            JOIN experience_sources e ON e.history_seq=h.seq
            WHERE (ct.owner_id,ct.character_id,ct.conversation_id)=(?,?,?)
              AND h.operation=? AND h.kind='user'""", (*scope, operation)).fetchall()
        require(record["original"] == dict(original) and record["turn_id"] == original["turn_id"],
                "Native original-message identity differs from SQL history")
        row, = db.execute("""SELECT content,version FROM memory_versions
            WHERE (owner_id,character_id,memory_id,version)=(?,?,?,?)""",
            (*scope[:2], fixture["memory_id"], fixture["memory_version"])).fetchall()
        require(record["memory_version"] == row["version"] and record["memory_content"] == row["content"]
                and any(e["path"] == SEARCH for e in events), "Native memory evidence differs from SQL version")
    report = dict(status="passed", bridge_id=audit["bridge_id"], schema=baseline["schema"],
                  purpose_rows=counts(baseline), settings=baseline["settings"], points=len(events),
                  explicit_submissions=1, seeded_submissions=1, operation=operation, persona_key=key,
                  persona_outcome="committed", persona_version=outcome["reply"]["receipt"]["version"],
                  memory_version=fixture["memory_version"], cleanup=audit["cleanup"],
                  attachment_sha256=sha256((attachments / entries[0]["exportedFileName"]).read_bytes()).hexdigest())
    save(output / "joined.json", report)
    return report
