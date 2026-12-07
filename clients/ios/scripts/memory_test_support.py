"""Independent IOS-11 network/native profiles, per-request SQLite snapshots and joins."""

from contextlib import closing, contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import signal
import sqlite3
import tempfile
import time
import uuid

from core_test_support import CoreBridge, verify_core_audit
from core_bridge import BridgeError
from core_bridge.memory_center import ROUTES, REVIEW, OUTCOME, SEARCH, EVIDENCE, QUEUE, INSPECT, digest
from purpose_oracle import counts, file_sha256, read_purpose, require_profile, verify_audit
from core_bridge.role_selection import CHARACTERS, CONVERSATIONS, SESSION
from history_test_support import bridge_request
from reset_test_support import ENVELOPE, load, require, save
from aetheria_m0.history import build
from aetheria_m0.store import Store, VERSION


class MemoryFixture(CoreBridge):
    def __init__(self, output):
        super().__init__(
            output_directory=output,
            multi_conversation=True,
            role_selection=True,
            memory_center=True,
            context_reset=True,
            conversation_management=True,
            drop_memory_response=True,
        )
        self.events = []
        self.conflict_source = None
        self.undelivered = None
        self.retire_on_query = False

    def snapshot(self, index):
        path = self.output_directory / f"point-{index:03}.sqlite"
        self.copy_sqlite(path)
        return path.name

    def _handle(self, path, value):
        if path not in ROUTES:
            return super()._handle(path, value)
        with self._lock:
            entry = {"path": path, "body": value}
            try:
                if path == REVIEW and value.get("target_id") == self.undelivered:
                    # A deterministic loss before the real Core receives the write.
                    self._check_body(path, value)
                    raise BridgeError("core_unavailable")
                if path == OUTCOME and self.retire_on_query and value.get("target_id") == self.undelivered:
                    role = self._rpc("character_get", character_id=value["character_id"])
                    self._rpc(
                        "character_archive",
                        character_id=value["character_id"],
                        expected_version=role["version"],
                    )
                    self.retire_on_query = False
                reply, dropped = super()._handle(path, value)
                entry.update(reply=reply, dropped=dropped)
                if path == REVIEW and value["change"]["action"] == "accept" and self.conflict_source:
                    self.extract(self.conflict_source)
                    self.conflict_source = None
                if (
                    path == OUTCOME
                    and value["target_id"] == self.undelivered
                    and reply["outcome"] == "unknown"
                ):
                    self.retire_on_query = True
                if path == SEARCH:
                    entry["projection"] = self._rpc(
                        "memory_project",
                        **self._request_scope(value),
                        subject_actor_id=self._rpc("owner")["actor_id"],
                        permission_version=reply["permission_version"],
                    )
                if path == REVIEW and dropped:
                    prior = self._status()
                    os.kill(prior["core_pid"], signal.SIGKILL)
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        try:
                            if self._status()["generation"] != prior["generation"]:
                                break
                        except BridgeError:
                            pass
                        time.sleep(0.04)
                    else:
                        raise BridgeError("core_restart_failed")
                return reply, dropped
            except BridgeError as error:
                entry.update(error=error.code, status=error.status)
                raise
            finally:
                entry["sqlite"] = self.snapshot(len(self.events))
                entry["sqlite_sha256"] = file_sha256(self.output_directory / entry["sqlite"])
                self.events.append(entry)
                with (self.output_directory / "http.jsonl").open("a") as stream:
                    stream.write(json.dumps(entry) + "\n")

    def extract(self, source):
        return self._rpc(
            "memory_extract",
            owner_id=self._scope["owner_id"],
            character_id=self._scope["character_id"],
            source_event_id=source,
            allow=True,
        )["candidate_id"]


@contextmanager
def memory_fixture(output):
    output.mkdir(mode=0o700, parents=True)
    with MemoryFixture(output) as bridge:
        config = bridge.launch_configuration()
        session = bridge_request(config, "/ios04/session")
        anchor = {k: session[k] for k in ENVELOPE}
        actor = bridge._rpc("owner")["actor_id"]
        secondary = bridge._rpc("conversation_create", character_id=anchor["character_id"])["conversation_id"]
        peer = bridge._rpc("character_create", profile={"display_name": "IOS11 B"})["character_id"]
        other = bridge._rpc("conversation_create", character_id=peer)["conversation_id"]
        roles = bridge_request(config, CHARACTERS, {**anchor, "cursor": None})["characters"]["items"]
        for char, chat in ((anchor["character_id"], secondary), (peer, other)):
            role = next(r for r in roles if r["character_id"] == char)
            fields = {
                **anchor,
                "target_character_id": char,
                "expected_permission_version": role["permission_version"],
                "expected_profile_version": role["profile_version"],
            }
            page = bridge_request(config, CONVERSATIONS, {**fields, "cursor": None})["conversations"]
            target = next(r for r in page["items"] if r["conversation_id"] == chat)
            bridge_request(
                config,
                SESSION,
                {
                    **fields,
                    "target_conversation_id": chat,
                    "expected_version": target["version"],
                    "expected_metadata_revision": target["metadata_revision"],
                },
            )
        seeds = []

        def seed(text, chat):
            scope = {**anchor, "conversation_id": chat}
            op = uuid.uuid4().hex
            body = {**scope, "operation": op}
            result = bridge_request(config, "/ios04/submit", {**body, "text": text})
            deadline = time.monotonic() + 8
            while result["operation"]["turn_state"] != "completed":
                require(time.monotonic() < deadline, "Seed turn timed out")
                time.sleep(0.025)
                result = bridge_request(config, "/ios04/snapshot", body)
            history = bridge_request(config, "/ios04/history", {**scope, "cursor": None})["history"]["items"]
            source = next(
                r["source_event_id"] for r in history if r["operation"] == op and r["kind"] == "user"
            )
            seeds.append({"operation": op, "source": source, "conversation": chat, "text": text})
            return source

        copies = [
            bridge.extract(seed("我喜欢咖啡", secondary if i % 2 else anchor["conversation_id"]))
            for i in range(11)
        ]
        require(len(set(copies)) == 1, "Expected one candidate with eleven sources")
        bridge.conflict_source = seed("我现在喜欢绿茶", anchor["conversation_id"])
        reject = bridge.extract(seed("我的工作日是周五", anchor["conversation_id"]))
        bridge.undelivered = bridge.extract(seed("我们完成了散步", anchor["conversation_id"]))
        fixture = dict(
            anchor=anchor,
            owner=session["owner_id"],
            actor=actor,
            secondary=secondary,
            peer=peer,
            other=other,
            candidate=copies[0],
            reject=reject,
            undelivered=bridge.undelivered,
            seeds=seeds,
        )
        save(output / "fixture.json", fixture)
        try:
            yield bridge, fixture
        finally:
            bridge.snapshot(len(bridge.events))


@contextmanager
def memory_native_bridge(output):
    with memory_fixture(output) as (bridge, fixture):
        yield {
            "AETHERIA_CORE_MEMORY_CONFIG": json.dumps(bridge.launch_configuration()),
            "AETHERIA_CORE_MEMORY_FIXTURE": json.dumps(fixture),
        }


def join_client(record, fixture, expected):
    require(record["bridge_id"] == fixture["anchor"]["bridge_id"], "Mixed memory client fixture")
    require(
        json.dumps(record["observations"], sort_keys=True) == json.dumps(expected, sort_keys=True),
        "Memory client observations differ from HTTP",
    )
    actual = []
    for page in record["history"]:
        require(
            page["owner_id"] == fixture["owner"]
            and page["character_id"] == fixture["anchor"]["character_id"],
            "Wrong original history scope",
        )
        actual.extend(
            (r["operation"], r["source_event_id"], page["conversation_id"], r["content"])
            for r in page["items"]
            if r["kind"] == "user"
        )
    require(
        sorted(actual)
        == sorted((s["operation"], s["source"], s["conversation"], s["text"]) for s in fixture["seeds"]),
        "Missing or substituted original history",
    )


def rejection_checks(record, fixture, expected):
    # Apply single-field mutations to independently decoded client evidence.
    for key in ("scope", "version", "evidence", "receipt", "operation", "fixture"):
        bad = deepcopy(record)
        rows = bad["observations"]
        if key == "scope":
            rows[0]["reply"]["conversation_id"] = fixture["other"]
        elif key == "version":
            next(r for r in rows if r["route"] == "inspect")["reply"]["candidate"]["version"] += 1
        elif key == "evidence":
            next(r for r in rows if r["route"] == "evidence")["reply"]["items"][0]["evidence_id"] = "forged"
        elif key == "receipt":
            next(r for r in rows if r["route"] == "review")["reply"]["receipt"]["version"] += 1
        elif key == "operation":
            items = bad["history"][0]["items"]
            items.remove(next(r for r in items if r["kind"] == "user"))
        else:
            bad["bridge_id"] = "another-bridge"
        try:
            join_client(bad, fixture, expected)
        except ValueError:
            continue
        raise ValueError("Accepted altered memory evidence: " + key)


def verify(output, record, native):
    fixture, audit = load(output / "fixture.json"), load(output / "audit.json")
    bridge = fixture["anchor"]["bridge_id"]
    require(record["bridge_id"] == bridge == audit["bridge_id"], "Mixed memory fixture")
    verify_core_audit(audit, expected_submissions=len(fixture["seeds"]))
    ops = {r["operation"] for r in fixture["seeds"]}
    require(len(ops) == 14 and ops == set(audit["submissions_per_operation"]), "Missing source operation")
    events = [json.loads(s) for s in (output / "http.jsonl").read_text().splitlines()]
    expected = [
        {"route": e["path"].split("/")[-1], "body": e["body"], "reply": e["reply"]}
        for e in events
        if "reply" in e and not e["dropped"]
    ]
    join_client(record, fixture, expected)
    rejection_checks(record, fixture, expected)
    require(
        audit["history_reads_match_ledger"] and not audit["history_reads_truncated"],
        "Unreconciled history pages",
    )
    require(
        audit["memory_receipts_match_ledger"]
        and not audit["memory_reads_truncated"]
        and not audit["memory_replies_truncated"],
        "Unreconciled memory ledger",
    )
    committed = next(
        e for e in events if e["path"] == OUTCOME and e.get("reply", {}).get("outcome") == "committed"
    )
    lost = next(e for e in events if e.get("dropped"))
    require(
        lost["body"]["request_key"] == committed["body"]["request_key"]
        and lost["body"]["core_generation"] != committed["body"]["core_generation"],
        "Missing restart recovery",
    )
    final_purpose = verify_audit(output, audit)
    require_profile(final_purpose)
    require_profile(read_purpose(output / f"point-{len(events):03}.sqlite"))
    actions, outcomes, evidence_pages, seen_versions = [], [], [], set()
    for event in events:
        body, reply, path = event["body"], event.get("reply"), event["path"]
        point = output / event["sqlite"]
        require_profile(read_purpose(point, digest=event["sqlite_sha256"]))
        with closing(sqlite3.connect(point.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            if reply is None:
                continue
            role = body["character_id"]
            require(
                reply["owner_id"] == fixture["owner"] and all(reply[k] == body[k] for k in ENVELOPE),
                "Wrong scope",
            )
            if path in (QUEUE, INSPECT):
                rows = reply["items"] if path == QUEUE else [reply["candidate"]]
                for candidate in rows:
                    current = db.execute(
                        "SELECT * FROM memory_candidates WHERE owner_id=? AND character_id=? AND id=?",
                        (fixture["owner"], role, candidate["id"]),
                    ).fetchone()
                    require(
                        current
                        and all(
                            candidate[k] == current[k]
                            for k in (
                                "status",
                                "version",
                                "subject_actor_id",
                                "permission_version",
                                "topic",
                                "memory_type",
                            )
                        ),
                        "Wrong candidate identity, subject or version",
                    )
                    visible = (
                        current["status"] == "pending"
                        and current["permission_version"] == reply["permission_version"]
                        and current["sensitivity"] == "ordinary"
                        and not candidate["blocks"]
                    )
                    require(
                        candidate["content"] == (current["content"] if visible else None),
                        "Wrong candidate text",
                    )
                    for conflict in candidate.get("conflicts", []):
                        if "memory_id" in conflict:
                            require(
                                db.execute(
                                    "SELECT 1 FROM memory_versions WHERE character_id=? AND memory_id=? AND version=? AND status='active'",
                                    (role, conflict["memory_id"], conflict["version"]),
                                ).fetchone(),
                                "Wrong conflict version",
                            )
            if path in (REVIEW, OUTCOME):
                row = db.execute(
                    "SELECT * FROM memory_reviews WHERE (owner_id,character_id,request_key)=(?,?,?)",
                    (fixture["owner"], role, body["request_key"]),
                ).fetchone()
                if row:
                    proof = digest(
                        [
                            "memory-review-guarded-v1",
                            [fixture["owner"], role, body["conversation_id"]],
                            body["request_key"],
                            body["expected_permission_version"],
                            digest([body["target_id"], body["change"]]),
                        ]
                    )
                    require(row["request_hash"] == proof, "Wrong review hash")
                    result = json.loads(row["result"])
                if path == REVIEW:
                    require(row and result == reply["receipt"], "Wrong durable receipt")
                    actions.append(row["action"])
                else:
                    actual = db.execute(
                        "SELECT permission_version FROM characters WHERE id=?", (role,)
                    ).fetchone()[0]
                    status = (
                        "committed"
                        if row
                        else ("not_committed" if actual > body["expected_permission_version"] else "unknown")
                    )
                    require(status == reply["outcome"], "Wrong historical outcome")
                    if row:
                        minimal = {
                            k: v for k, v in result.items() if k in ("version", "status", "memory_version")
                        }
                        require(
                            reply["receipt"] == dict(minimal, action=row["action"]),
                            "Historical outcome is not minimal",
                        )
                    else:
                        require("receipt" not in reply, "Unexpected historical content")
                    outcomes.append(status)
            if path == EVIDENCE:
                refs = reply["items"]
                for r in refs:
                    source = db.execute(
                        """SELECT x.source_event_id,x.conversation_id,x.turn_id,x.message_id,x.actor_id,
                        x.history_seq,h.kind source_kind,e.permission_version FROM memory_evidence e JOIN experience_sources x
                        USING(source_event_id) JOIN conversation_history h ON h.seq=x.history_seq WHERE e.id=? AND e.character_id=?""",
                        (r["evidence_id"], role),
                    ).fetchone()
                    require(
                        source and dict(source) == {k: v for k, v in r.items() if k != "evidence_id"},
                        "Forged source",
                    )
                    if body["target_kind"] == "memory":
                        require(
                            db.execute(
                                "SELECT 1 FROM memory_source_links WHERE (memory_id,version,evidence_id)=(?,?,?)",
                                (body["target_id"], body["version"], r["evidence_id"]),
                            ).fetchone(),
                            "Wrong memory source link",
                        )
                    else:
                        require(
                            db.execute(
                                "SELECT 1 FROM candidate_sources WHERE candidate_id=? AND evidence_id=?",
                                (body["target_id"], r["evidence_id"]),
                            ).fetchone(),
                            "Wrong candidate source link",
                        )
                if body["target_id"] == fixture["candidate"]:
                    evidence_pages.append(len(refs))
            if path == SEARCH:
                for r in reply["items"]:
                    row = db.execute(
                        "SELECT * FROM memory_versions WHERE character_id=? AND memory_id=? AND version=?",
                        (role, r["id"], r["version"]),
                    ).fetchone()
                    require(
                        row and row["content"] == r["content"] and row["status"] == "active",
                        "Wrong active version",
                    )
                    item = db.execute(
                        "SELECT * FROM memory_items WHERE id=? AND owner_id=? AND character_id=?",
                        (r["id"], fixture["owner"], role),
                    ).fetchone()
                    require(
                        item and all(item[k] == r[k] for k in ("topic", "subject_actor_id", "memory_type")),
                        "Wrong memory item",
                    )
                    require(
                        not db.execute(
                            "SELECT 1 FROM memory_tombstones WHERE memory_id=?", (r["id"],)
                        ).fetchone(),
                        "Suppressed version",
                    )
                    seen_versions.add(r["version"])
                if body["query"] == {"keyword": "", "memory_type": None, "subject_actor_id": None}:
                    require(
                        [(r["id"], r["version"], r["content"]) for r in reply["items"]]
                        == [
                            (r["memory_id"], r["version"], r["content"]) for r in event["projection"]["items"]
                        ],
                        "Core projection differs",
                    )
    searches = [e for e in events if e["path"] == SEARCH and "reply" in e]
    require(
        not searches[0]["reply"]["items"] and not searches[-1]["reply"]["items"],
        "Invalid initial or final search",
    )
    require(
        any(e["body"]["character_id"] == fixture["peer"] and not e["reply"]["items"] for e in searches)
        and any(
            e["body"]["conversation_id"] == fixture["secondary"] and e["reply"]["items"] for e in searches
        ),
        "Missing role and anchor comparison",
    )
    require(actions == ["accept", "edit", "update", "correct", "forget", "reject"], "Missing review action")
    require(
        set(outcomes) == {"committed", "not_committed", "unknown"}
        and evidence_pages[:2] == [10, 1]
        and seen_versions == {1, 2, 3},
        "Missing historical outcome, evidence page or current version",
    )
    with closing(sqlite3.connect((output / events[-1]["sqlite"]).as_uri() + "?mode=ro", uri=True)) as db:
        require(
            db.execute("SELECT count(*) FROM memory_tombstones").fetchone()[0] == 1
            and db.execute("SELECT count(*) FROM memory_invalidations WHERE reason='forgotten'").fetchone()[0]
            == 3,
            "Missing suppression",
        )
        require(
            db.execute("SELECT count(*) FROM memory_items").fetchone()[0] == 1
            and db.execute("SELECT count(*) FROM memory_versions").fetchone()[0] == 3
            and db.execute("SELECT count(*) FROM memory_reviews").fetchone()[0] == 6,
            "Unaccounted memory mutation",
        )
        links = db.execute("""SELECT l.version,e.source_event_id FROM memory_source_links l
                              JOIN memory_evidence e ON l.evidence_id=e.id ORDER BY l.version""").fetchall()
        sources = [s["source"] for s in fixture["seeds"]]
        require(
            sorted(links) == sorted([(1, s) for s in sources[:11]] + [(2, sources[11]), (3, sources[11])]),
            "Versioned source chain differs from original turns",
        )
        suppressed = db.execute("""SELECT e.source_event_id FROM memory_suppressed_sources s
                                   JOIN memory_evidence e ON e.id=s.evidence_id""").fetchall()
        require(sorted(r[0] for r in suppressed) == sorted(sources[:12]), "Wrong suppressed sources")
        require(
            db.execute("SELECT version, reason FROM memory_invalidations ORDER BY seq").fetchall()
            == [(1, "superseded"), (2, "superseded"), (1, "forgotten"), (2, "forgotten"), (3, "forgotten")],
            "Wrong version invalidation chain",
        )
        for s in fixture["seeds"]:
            require(
                db.execute(
                    "SELECT 1 FROM conversation_history WHERE operation=? AND kind='user' AND content=?",
                    (s["operation"], s["text"]),
                ).fetchone(),
                "Missing original history",
            )
    # Build actual Core context on a disposable copy of the instant immediately following forget.
    forgotten = next(e for e in events if e["path"] == REVIEW and e["body"]["change"]["action"] == "forget")
    with tempfile.TemporaryDirectory() as temp:
        import shutil

        copy = Path(temp) / "core.sqlite"
        shutil.copyfile(output / forgotten["sqlite"], copy)
        store = Store(copy)
        try:
            for chat in (fixture["secondary"], fixture["anchor"]["conversation_id"]):
                scope = store.conversations.scope(fixture["anchor"]["character_id"], chat)
                document, metadata = build(store, scope)
                save(output / f"context-{chat}.json", {"document": document, "metadata": metadata})
                turns = document["turns"]
                require(
                    all(s["text"] in str(turns) for s in fixture["seeds"][12:] if s["conversation"] == chat),
                    "Unrelated original context disappeared",
                )
                require(
                    all(s["text"] not in str(turns) for s in fixture["seeds"][:12]),
                    "Suppressed source in context",
                )
        finally:
            store.close()
    summary = dict(
        status="passed",
        native=native,
        schema=VERSION,
        bridge_id=bridge,
        actions=actions,
        outcomes=outcomes,
        evidence_pages=evidence_pages,
        operations=len(ops),
        observations=len(expected),
        zero=counts(final_purpose),
    )
    save(output / "joined.json", summary)
    return summary


def verify_native(output, exported, independent):
    entries = [
        a
        for test in load(exported / "manifest.json")
        for a in test["attachments"]
        if a["suggestedHumanReadableName"].startswith("memory-native_")
        and test["testIdentifier"] == "PreviewSmokeTests/testCoreMemoryReviewVersionsSourcesAndHistoricalOutcome()"
    ]
    require(len(entries) == 1, "Missing unique memory-native XCResult attachment")
    record = load(exported / entries[0]["exportedFileName"])
    require(
        independent and independent["bridge_id"] != record["bridge_id"],
        "Missing independent memory network fixture",
    )
    return verify(output, record, True)
