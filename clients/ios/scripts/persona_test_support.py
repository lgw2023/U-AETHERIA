"""Isolated IOS-12 fixtures. Snapshots contain only generated test data."""
import asyncio
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from core_test_support import CoreBridge, IOS_ROOT
from core_bridge import BridgeError
from core_bridge.memory_center import ZERO
from core_bridge.persona_center import ROUTES, STATUS, CURRENT, CONTROL, OUTCOME, INSPECT, VERSION as DETAIL, VERSIONS, CANDIDATES
from history_test_support import bridge_request
from reset_test_support import load, require, save, ENVELOPE
from aetheria_m0.core import Core, valid_id
from aetheria_m0.persona_control_authority import digest, fingerprint
from aetheria_m0.store import Store, VERSION
from aetheria_m0.live import PERSONA_CATEGORIES
from m0.tests.live_integration import configure
from m0.tests.provider import provider

TEST_NAME = "PreviewSmokeTests/testCorePersonaControlAndHistoricalOutcome()"


class PersonaFixture(CoreBridge):
    def __init__(self, output):
        super().__init__(output_directory=output, persona_center=True, multi_conversation=True,
                         role_selection=True, memory_center=True, context_reset=True, conversation_management=True)
        self.sequence = 0
        self.lock_count = 0
        self.missing = None
        self.fence_next = False
        self.forget = None

    def snapshot(self, filename):
        with closing(sqlite3.connect((self._state / "core.sqlite").as_uri() + "?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(self.output_directory / filename)) as dst:
                src.backup(dst)

    def restart_owned_core(self):
        prior = self._status()
        os.kill(prior["core_pid"], signal.SIGKILL)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                if self._status()["generation"] != prior["generation"]:
                    return
            except BridgeError:
                pass
            time.sleep(0.04)
        raise RuntimeError("Owned Core did not restart")

    def _handle(self, path, value):
        if path not in ROUTES:
            return super()._handle(path, value)
        with self._lock:
            self.sequence += 1
            entry = dict(path=path, body=value, sqlite=f"point-{self.sequence:03}.sqlite", started_ns=time.time_ns())
            try:
                change = value.get("change", {})
                if path == CONTROL:
                    if change.get("action") == "pause" and change["paused"]:
                        self._drop_persona_response = True
                    if change.get("action") == "lock" and change["locked"]:
                        self.lock_count += 1
                        if self.lock_count == 2:
                            self._check_body(path, value)
                            self.missing = value["request_key"]
                            raise BridgeError("core_unavailable")
                if path == OUTCOME and self.fence_next and value["request_key"] == self.missing:
                    self.fence_next = False
                    character = value["character_id"]
                    for method in ("character_archive", "character_restore"):
                        version = self._rpc("character_get", character_id=character)["version"]
                        self._rpc(method, character_id=character, expected_version=version)
                reply, dropped = super()._handle(path, value)
                entry.update(reply=reply, dropped=dropped)
                if path == OUTCOME and reply["outcome"] == "unknown":
                    self.fence_next = True
                return reply, dropped
            except BridgeError as error:
                entry.update(error=error.code, status=error.status)
                raise
            finally:
                self.snapshot(entry["sqlite"])
                entry["finished_ns"] = time.time_ns()
                with (self.output_directory / "http.jsonl").open("a") as stream:
                    stream.write(json.dumps(entry) + "\n")
                if entry.get("dropped"):
                    self.restart_owned_core()
                if path == CONTROL and change.get("action") == "edit" and change["value"] is None and self.forget:
                    self._rpc("memory_review", character_id=value["character_id"], target_id=self.forget,
                              request_key="fixture-forget", change=dict(action="forget", expected_version=1))
                    self.forget = None


def fixture_dsh():
    if configured := os.environ.get("AETHERIA_IOS_TEST_DSH"):
        return Path(configured).resolve(strict=True)
    relative = Path("m0/runtime/node_modules/@deepseek-ai/dsh/lib/bin.js")
    checkout = IOS_ROOT.parents[1]
    common = Path(subprocess.check_output(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=checkout, text=True).strip())
    for parent in (checkout, common.parent):
        if (parent / relative).is_file():
            return (parent / relative).resolve()
    raise RuntimeError("Install the locked m0/runtime dependencies, or set AETHERIA_IOS_TEST_DSH.")


async def reflected_seed(store, scope, refs, output, database):
    # Only the isolated seeding process can authorize this synthetic loopback recipient.
    # The mock Host that serves iOS never gets a model route or credentials.
    with tempfile.TemporaryDirectory(prefix="ios12-reflection-") as folder, provider() as receiver:
        root = Path(folder).resolve()
        (root / "core.sqlite").symlink_to(database)
        route = configure(root, receiver, calls=1, categories=PERSONA_CATEGORIES)
        config = SimpleNamespace(adapter="live", state=root, node=shutil.which("node"), dsh=fixture_dsh(),
                                 provider_port=None, fixture_faults=False)
        with patch.dict(os.environ, {route["credential_ref"]: receiver.key}):
            core = Core(config, store)
            core.runtime_state = "ready"
            def call(method, **fields):
                return core.reflection.command(scope, method, dict(scope._asdict(), **fields), valid_id)
            selection = [{k: r[k] for k in ("memory_id", "memory_version", "evidence_id")} for r in refs]
            request = dict(field_id="expression_style", selection=selection, renderer_pid=os.getpid(), request_key=uuid4().hex)
            plan = call("reflection_preview", **request)
            call("reflection_authorize", **request, review=plan["review"], max_calls=1)
            plan = call("reflection_preview", **request)
            proposal = dict(kind="suggestion",field="expression_style",value="先概括",scene="说明时",
                            reason="前两份观察描述了概括和说明。",evidence=[1,2])
            receiver.responder = lambda text, _: json.dumps(proposal, ensure_ascii=False)
            call("reflection_confirm", **request, preview=plan["preview"])
            await asyncio.wait_for(core.reflection.task, 32)
            receipt = call("reflection_receipt", request_key=request["request_key"])
            require(receipt["status"] == "candidate" and receipt["sent_at"] is not None, "A26 did not persist its result")
            require(len(receiver.requests) == 1 and not receiver.discovery_requests, "Unexpected A26 request count")
            body, = receiver.requests
            require(body["messages"] == [dict(role="user",content=[dict(type="text",text=plan["text"])])]
                    and all(r["text"] in plan["text"] for r in refs), "Actual model input differs from four reviewed sources")
            call("reflection_disable")
            save(output / "a26-seed.json", dict(selection=selection, body=body, receipt=receipt, response=proposal))
            return receipt["candidate_id"]


def seed(bridge, anchor, secondary):
    """Create eligible and subsequently forgotten dependencies through the actual domain."""
    config = bridge.launch_configuration()
    char = anchor["character_id"]

    def turn(scope, text):
        operation = uuid4().hex
        fields = {**scope, "operation": operation}
        result = bridge_request(config, "/ios04/submit", {**fields, "text": text})
        deadline = time.monotonic() + 12
        while result["operation"]["turn_state"] != "completed":
            require(time.monotonic() < deadline, "Synthetic seed turn timed out")
            time.sleep(.025)
            result = bridge_request(config, "/ios04/snapshot", fields)
        rows = bridge_request(config, "/ios04/history", {**scope, "cursor": None})["history"]["items"]
        return next(r["source_event_id"] for r in rows if r["operation"] == operation and r["kind"] == "user")

    with closing(Store(bridge._state / "core.sqlite")) as store:
        scope = store.conversations.scope(char, anchor["conversation_id"])
        other = {**anchor, "conversation_id": secondary}
        for i in range(11):
            text = ("我们完成了散步", "我们完成了读书计划")[i % 2]
            for envelope in (anchor, other):
                sid = turn(envelope, text)
                cid = store.memory.extract(char, sid)["candidate_id"]
            accepted = store.memory.review(char, cid, uuid4().hex, dict(action="update" if i else "accept", expected_version=1))
            key = f"-seed-{i:02}"
            with patch("aetheria_m0.persona.new_id", return_value=key):
                candidate = store.persona.evaluate(char, accepted["memory_id"], accepted["memory_version"], 1, 1)["candidate_id"]
            require(candidate == key, "A11 candidate seed failed")

        core = Core(SimpleNamespace(state=bridge._state, adapter="mock"), store)
        field = "expression_style"
        for index, (topic, quote) in enumerate((
                ("summary","这次你先概括了重点。"), ("explanation","你刚才用例子解释了结论。"),
                ("structure","你刚才分段说明了重点。"), ("analogy","你刚才用比喻解释了例子。"))):
            envelope = (anchor, other)[index % 2]
            sid = turn(envelope, quote)
            source_scope = store.conversations.scope(char, envelope["conversation_id"])
            args = dict(source_scope._asdict(), source_event_id=sid)
            review = core.assisted.command(source_scope, "observation_source", args, valid_id)
            cid = core.assisted.command(source_scope, "observation_record",
                dict(args, confirmed=True, review=review["review"], start=0, end=len(quote),
                     topic="observation." + field + "." + topic), valid_id)["candidate_id"]
            store.memory.review(char, cid, uuid4().hex, dict(action="accept", expected_version=1))
        refs = core.reflection.sources(scope, field, 0)["items"]
        require(len(refs) == 4 and len({r["memory_id"] for r in refs}) == 4, "Incomplete A26 sources")
        suggestion = asyncio.run(reflected_seed(store, scope, refs, bridge.output_directory, bridge._state / "core.sqlite"))
        bridge.forget = refs[-1]["memory_id"]
        return dict(reject=key, suggestion=suggestion, refs=refs)


def legacy_controls(bridge, scope):
    """Exercise the pre-IOS-12 Host request and its original SQLite digest."""
    records = []
    for action in ("lock", "pause"):
        stamp = bridge._rpc("persona_control_stamp", **scope)
        expected = {"expected_" + k: v for k, v in stamp.items() if k != "persona_version"}
        for toggle in (True, False):
            key = f"legacy-{action}-{toggle}"
            change = dict(action=action, expected_persona_version=stamp["persona_version"])
            change.update(dict(field_id="interest", locked=toggle) if action == "lock" else dict(paused=toggle))
            args = dict(character_id=scope["character_id"], request_key=key, change=change)
            reply = bridge._rpc("persona_control", **args)
            require(bridge._rpc("persona_control", **args) == reply, "Old Mac replay changed")
            with read_db(bridge._state / "core.sqlite") as db:
                row = db.execute("SELECT request_hash,result FROM persona_reviews WHERE request_key=?", (key,)).fetchone()
                require(row["request_hash"] == digest(change) and json.loads(row["result"]) == reply, "Old Mac receipt changed")
            try:
                bridge._rpc("persona_control_outcome", **scope, **expected, request_key=key, payload_sha256=digest(change))
            except BridgeError as err:
                require(err.code == "id_conflict", "Legacy hash accepted as guarded receipt")
            else:
                raise ValueError("Legacy outcome must be rejected")
            records.append(dict(request=args, reply=reply, hash=row["request_hash"]))
        try:
            bridge._rpc("persona_control_guarded", **scope, **expected, request_key="old-" + action, change=change)
        except BridgeError as err:
            require(err.code == "version_conflict", "ABA did not retire original stamp")
        else:
            raise ValueError("Stale control survived ABA")
    save(bridge.output_directory / "legacy-rpc.json", records)


@contextmanager
def persona_fixture(output):
    output.mkdir(parents=True, mode=0o700)
    with PersonaFixture(output) as bridge:
        config = bridge.launch_configuration()
        initial = bridge_request(config, "/ios04/session")
        anchor = {k: initial[k] for k in ENVELOPE}
        char = anchor["character_id"]
        secondary = bridge._rpc("conversation_create", character_id=char)["conversation_id"]
        peer = bridge._rpc("character_create", profile={"display_name":"IOS12 B"})["character_id"]
        other = bridge._rpc("conversation_create", character_id=peer)["conversation_id"]
        from core_bridge.role_selection import CHARACTERS, CONVERSATIONS, SESSION
        roles = bridge_request(config, CHARACTERS, {**anchor, "cursor":None})["characters"]["items"]
        for c, chat in ((char, secondary), (peer, other)):
            r = next(r for r in roles if r["character_id"] == c)
            body = dict(anchor, target_character_id=c, expected_permission_version=r["permission_version"],
                        expected_profile_version=r["profile_version"])
            items = bridge_request(config, CONVERSATIONS, dict(body, cursor=None))["conversations"]["items"]
            item = next(it for it in items if it["conversation_id"] == chat)
            bridge_request(config, SESSION, dict(body, target_conversation_id=chat, expected_version=item["version"],
                                                 expected_metadata_revision=item["metadata_revision"]))
        legacy_controls(bridge, dict(bridge._scope))
        bridge.snapshot("ordinary.sqlite")
        seeds = seed(bridge, anchor, secondary)
        fixture = dict(anchor=anchor, owner=initial["owner_id"], secondary=secondary, peer=peer, other=other, **seeds)
        save(output / "fixture.json", fixture)
        bridge.snapshot("seed.sqlite")
        try:
            yield bridge, fixture
        finally:
            bridge.snapshot("final.sqlite")


@contextmanager
def persona_native_bridge(output):
    with persona_fixture(output) as (bridge, fixture):
        yield {"AETHERIA_CORE_PERSONA_CONFIG": json.dumps(bridge.launch_configuration()),
               "AETHERIA_CORE_PERSONA_FIXTURE": json.dumps(fixture)}



def read_db(path):
    db = sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return closing(db)


def counts(db):
    return {t: db.execute("SELECT count(*) FROM " + t).fetchone()[0] for t in ZERO}


def check_point(db, entry, fixture):
    body = entry["body"]
    reply = entry.get("reply")
    path = entry["path"]
    owner, char, chat = fixture["owner"], body["character_id"], body["conversation_id"]
    scope = (owner, char)
    permission, anchor = db.execute("""SELECT c.permission_version,d.version FROM characters c
        JOIN conversations d ON d.character_id=c.id AND d.owner_id=c.owner_id
        WHERE (d.owner_id,d.character_id,d.id)=(?,?,?)""", (*scope, chat)).fetchone()
    def maximum(table, column):
        return db.execute(f"SELECT coalesce(max({column}),0) FROM {table} WHERE (owner_id,character_id)=(?,?)", scope).fetchone()[0]
    stamp = dict(permission_version=permission, anchor_version=anchor, persona_version=maximum("persona_versions","version"),
                 control_revision=maximum("persona_reviews","seq"), memory_revision=maximum("memory_reviews","seq"))
    if path in (CONTROL, OUTCOME):
        old = body["stamp"]
        key, change = body["request_key"], body["change"]
        row = db.execute("SELECT * FROM persona_reviews WHERE (owner_id,character_id,request_key)=(?,?,?)", (*scope,key)).fetchone()
        if row:
            proof = fingerprint((*scope,chat), key, old["permission_version"], old["anchor_version"],
                                old["control_revision"], old["memory_revision"],digest(change))
            require(proof == row["request_hash"] and row["action"] == change["action"], "Wrong persisted command")
        if reply:
            if path == OUTCOME:
                expected = "committed" if row else ("not_committed" if permission > old["permission_version"] or anchor > old["anchor_version"] else "unknown")
                require(reply["outcome"] == expected, "Incorrect historical conclusion")
            if row:
                raw = json.loads(row["result"])
                receipt = dict(action=row["action"],version=raw["version"],control_revision=row["seq"])
                for k in ("status","candidate_version"):
                    if k in raw:
                        receipt[k] = raw[k]
                require(receipt == reply["receipt"], "Receipt differs from SQLite")
        return
    if not reply:
        return
    require(reply["stamp"] == stamp, "Live stamp differs from SQLite")
    if path in (CURRENT, DETAIL):
        doc = reply["persona"]
        version = body.get("version",stamp["persona_version"])
        require(doc["version"] == version, "Incorrect version target")
        rows = db.execute("""SELECT f.field_id,f.value,f.origin_version,v.candidate_id FROM persona_field_values f
            JOIN persona_versions v ON (v.owner_id,v.character_id,v.version)=(f.owner_id,f.character_id,f.origin_version)
            WHERE (f.owner_id,f.character_id,f.version)=(?,?,?)""", (*scope,version))
        fields, origins = {}, {}
        for field, value, origin, candidate in rows:
            if candidate and db.execute("""SELECT 1 FROM evolution_evidence e JOIN memory_versions v
                 ON (e.memory_id,e.memory_version)=(v.memory_id,v.version) WHERE e.candidate_id=? AND
                 (v.status!='active' OR v.permission_version!=? OR EXISTS (SELECT 1 FROM memory_tombstones t WHERE t.memory_id=e.memory_id))""",
                 (candidate,permission)).fetchone():
                continue
            fields[field], origins[field] = json.loads(value), origin
        require((doc["fields"],doc["field_origins"]) == (fields,origins), "Projected values or origins differ")
        paused = db.execute("SELECT paused FROM personas WHERE (owner_id,character_id)=(?,?)", scope).fetchone()[0]
        require(doc["paused"] == bool(paused), "Incorrect pause control")
        locks = dict(db.execute("SELECT field_id,locked FROM persona_locks WHERE (owner_id,character_id)=(?,?)", scope))
        schema = {r["id"]: r for r in db.execute("SELECT * FROM persona_fields")}
        require(set(schema) == {r["id"] for r in doc["field_schema"]}, "Missing schema")
        for field in doc["field_schema"]:
            original = schema[field["id"]]
            require(field["mutability"] == original["mutability"] and field["field_group"] == original["field_group"]
                    and field["locked"] == bool(locks.get(field["id"])), "Field schema mismatch")
    if path == INSPECT:
        candidate = reply["candidate"]
        if candidate["extractor"] == "persona_reflection" and candidate["evidence_state"] == "valid":
            refs = {r["evidence_id"]:r for r in candidate["evidence_refs"]}
            rows = db.execute("""SELECT r.evidence_id,r.preview_number,r.model_cited,o.quote,v.content
                FROM reflection_evidence_review r JOIN role_observations o USING(evidence_id)
                JOIN evolution_evidence e USING(candidate_id,evidence_id)
                JOIN memory_versions v ON (v.memory_id,v.version)=(e.memory_id,e.memory_version) WHERE r.candidate_id=?""",(candidate["id"],)).fetchall()
            require(len(rows) == len(refs) == 4 and sum(r["model_cited"] for r in rows) == 2, "A26 dependencies incomplete")
            for row in rows:
                require(all(refs[row["evidence_id"]][k] == row[k] for k in row.keys()), "A26 evidence mismatch")
    if path == VERSIONS:
        after = (body["cursor"] or {}).get("after",0)
        expected = db.execute("SELECT version FROM persona_versions WHERE (owner_id,character_id)=(?,?) AND version>? ORDER BY version LIMIT 10", (*scope,after))
        require([r[0] for r in expected] == [r["version"] for r in reply["items"]], "Version page differs")


def verify(output, record, native):
    fixture, audit = load(output/"fixture.json"), load(output/"audit.json")
    require(audit["bridge_id"] == fixture["anchor"]["bridge_id"] == record["bridge_id"], "Mixed persona fixtures")
    require(all(audit["cleanup"].values()) and audit["persona_receipts_match_ledger"], "Unreconciled receipt or process")
    with read_db(output/"ordinary.sqlite") as db:
        require(not any(counts(db).values()), "Ordinary fixture has purpose rows")
    with read_db(output/"seed.sqlite") as db:
        seed = load(output/"a26-seed.json")
        attempt, = db.execute("SELECT * FROM reflection_attempts").fetchall()
        require(attempt["candidate_id"] == fixture["suggestion"] == seed["receipt"]["candidate_id"]
                and attempt["status"] == "candidate" and attempt["sent_at"] is not None
                and json.loads(attempt["selection"]) == seed["selection"], "Missing authorized A26 seed attempt")
        require(db.execute("SELECT count(*) FROM reflection_grants WHERE enabled = 1").fetchone()[0] == 0,
                "A26 seed grant still active")
        baseline = counts(db)
        require(baseline == {t:{"role_observations":4,"reflection_evidence_review":4,"reflection_grants":1,"reflection_attempts":1}.get(t,0) for t in ZERO},
                "Unexpected A26 preseed")
    events = [json.loads(s) for s in (output/"http.jsonl").read_text().splitlines()]
    require(len(load(output/"legacy-rpc.json")) == 4, "Missing old Mac controls")
    workspaces = {(e["body"]["character_id"],e["body"]["conversation_id"]) for e in events if e["path"] == CURRENT and "reply" in e}
    char = fixture["anchor"]["character_id"]
    require(workspaces == {(char,fixture["anchor"]["conversation_id"]),(char,fixture["secondary"]),(fixture["peer"],fixture["other"])}, "Incomplete workspace observations")
    expected = []
    actions, outcomes = [], []
    for event in events:
        with read_db(output/event["sqlite"]) as db:
            require(db.execute("PRAGMA user_version").fetchone()[0] == VERSION and not db.execute("PRAGMA foreign_key_check").fetchone(), "Invalid schema")
            require(counts(db) == baseline, "Purpose access changed during persona management")
            check_point(db,event,fixture)
        if "reply" in event:
            if event["path"] == CONTROL:
                actions.append(event["body"]["change"]["action"])
            if event["path"] == OUTCOME:
                outcomes.append(event["reply"]["outcome"])
            if not event["dropped"]:
                expected.append(dict(route=event["path"].split("/")[-1],body=event["body"],reply=event["reply"]))
    require(expected == record["observations"], "Client observations differ from HTTP")
    require(set(actions) == {"pause","lock","edit","reject","edit_candidate","accept","rollback"}, "Missing persona action")
    require(set(outcomes) == {"committed","unknown","not_committed"}, "Missing recovery outcome")
    require(any(e["path"] == CANDIDATES and not e["reply"]["items"] and e["reply"]["next_cursor"] for e in events if "reply" in e), "Missing empty page continuation")
    require(len({e["body"]["core_generation"] for e in events}) == 2, "Missing process restart")
    report = dict(status="passed", native=native, bridge_id=record["bridge_id"], schema=VERSION, points=len(events),
                  observations=len(expected), actions=actions, outcomes=outcomes, purpose_rows=baseline,cleanup=audit["cleanup"])
    save(output/"joined.json",report)
    return report


def verify_native(output, exported, independent):
    entries = [a for test in load(exported/"manifest.json") if test["testIdentifier"] == TEST_NAME
               for a in test["attachments"] if a["suggestedHumanReadableName"].startswith("persona-native_")]
    require(len(entries) == 1,"Missing unique persona XCResult attachment")
    record = load(exported/entries[0]["exportedFileName"])
    require(independent and record["bridge_id"] != independent["bridge_id"], "Independent persona bridge required")
    return verify(output,record,True)


def verify_ordinary_profiles(output):
    profiles = {}
    for path in sorted(output.glob("*-runtime/**/audit.json")):
        audit = load(path)
        location = str(path.parent.relative_to(output))
        expected = {t: 0 for t in ZERO}
        if location == "persona-runtime":
            expected.update(role_observations=4, reflection_evidence_review=4, reflection_grants=1, reflection_attempts=1)
        require(audit["store_schema"] == VERSION and audit["purpose_rows"] == expected,
                "Schema or purpose ledger mismatch in " + location)
        require(all(audit["cleanup"].values()), "Incomplete cleanup in " + location)
        profiles[location] = dict(bridge_id=audit["bridge_id"], purpose_rows=expected, schema=VERSION)
    require(len(profiles) == len({p["bridge_id"] for p in profiles.values()}) == 11, "Expected eleven independent native profiles")
    save(output/"native-purpose-ledgers.json", profiles)
