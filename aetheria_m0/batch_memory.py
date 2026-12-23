"""Core-owned batch queue. No presence lease or system idle signal."""

import asyncio
from datetime import datetime
import json
import sqlite3

from . import batch_protocol as protocol, full_message_claim, typed_memory
from .assisted_memory import hash_text
from .identity import Rejected, new_id
from .memory import VISIBILITY, digest
from .wire import ProtocolError


def enabled(grant):
    return grant is not None and json.loads(grant["binding"]).get("discovery_rules") == protocol.SCHEMA


def day(now):
    return datetime.fromtimestamp(now / 1000).date().isoformat()


class Scheduler:
    def __init__(self, driver):
        self.driver = driver
        self.db = driver.db
        self.task = None

    def summary(self, grant):
        bound = json.loads(grant["binding"])
        used, sent = self.db.execute(
            """SELECT count(*),count(b.sent_at) FROM memory_batches b
            JOIN continuous_grants g ON g.id=b.grant_id JOIN cognition_scopes s ON s.id=g.scope_id
            JOIN cognition_scopes active ON active.id=?
            WHERE b.budget_day=? AND (s.owner_id,s.character_id)=(active.owner_id,active.character_id)""",
            (grant["scope_id"], day(self.driver.clock())),
        ).fetchone()
        pending = self.db.execute(
            """SELECT count(*) FROM memory_inbox WHERE grant_id=?
            AND state IN ('pending','running')""",
            (grant["id"],),
        ).fetchone()[0]
        return dict(used=used, sent=sent, queued=pending, limit=bound["batch_limit"], categories=bound.get("policy"))

    def moving(self, grant):
        if not enabled(grant):
            return []
        return self.db.execute(
            """SELECT source_event_id,state FROM memory_inbox
            WHERE grant_id=? AND state IN ('pending','running')""",
            (grant["id"],),
        ).fetchall()

    def move(self, rows, grant):
        # Only the same transaction's exact follow-character handoff may
        # carry these rows past the old grant's retirement trigger.
        self.db.executemany(
            "UPDATE memory_inbox SET grant_id=?,state=? WHERE source_event_id=?",
            [(grant["id"], state, event) for event, state in rows],
        )

    def recover(self):
        if not self.driver.memory.batch:
            return
        with self.db:
            for row in self.db.execute("SELECT attempt_id FROM memory_batches WHERE state='running'").fetchall():
                self.end(row[0], "unknown")

    async def stop(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    def end(self, key, state):
        sent = self.db.execute(
            "SELECT sent_at FROM memory_batches WHERE attempt_id=? AND state='running'", (key,)
        ).fetchone()
        if not sent:
            return
        self.db.execute("UPDATE memory_batches SET state=? WHERE attempt_id=?", (state, key))
        if sent[0] is None and state in ("busy", "unknown", "invalidated"):
            self.db.execute(
                """UPDATE memory_inbox SET batch_id=NULL,source_no=NULL,state='pending'
                WHERE batch_id=? AND state='running' AND grant_id IN (SELECT id FROM continuous_grants WHERE enabled=1)""",
                (key,),
            )
        self.db.execute("UPDATE memory_inbox SET state=? WHERE batch_id=? AND state='running'", (state, key))

    def available(self, scope, now):
        core = self.driver.core
        p = core.proactive
        settings = p.settings(scope)
        return (
            not core.retiring
            and core.runtime_state == "ready"
            and not p.context.gate(scope)
            and not p.quiet(settings, p.calendar(now))
            and (settings["paused_until"] or 0) <= now
            and not p.open_event()
        )

    def tick(self, setting, grant, now):
        d = self.driver
        if (
            (self.task and not self.task.done())
            or now < grant["starts_at"]
            or setting["mode"] != "local"
            or d.active
            or d.core.active
            or d.core.store.queued()
            or d.core.assisted.active
            or d.core.reflection.active
            or not self.available(d.scope_of(setting), now)
        ):
            return
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute(
                "UPDATE memory_inbox SET state='expired' WHERE state='pending' AND expires_at>0 AND expires_at<=?", (now,)
            )
            # A fast withdrawal can finish between discovery and digestion.
            # Remove only vetoed rows before forming the next independent batch.
            from .projection_gate import denied
            blocked = denied(self.db, d.scope_of(setting))
            if blocked:
                self.db.execute("""UPDATE memory_inbox SET state='ignored'
                    WHERE grant_id=? AND state='pending' AND source_event_id IN (SELECT value FROM json_each(?))""",
                    (grant["id"], json.dumps(list(blocked))))
            group = self.db.execute(
                """SELECT scope_id FROM memory_inbox WHERE grant_id=? AND state='pending'
                GROUP BY scope_id HAVING count(*)>=4 OR max(quiet_since)<=?
                ORDER BY min(rowid) LIMIT 1""",
                (grant["id"], now - 45000),
            ).fetchone()
            if not group:
                care = getattr(d.core.proactive, "care", None)
                if not care or not care.schedule(d.scope_of(setting), grant, now):
                    d.evolution.schedule(setting, grant, now)
                return
            usage = self.summary(grant)
            if usage["used"] >= usage["limit"]:
                self.db.execute(
                    "UPDATE memory_inbox SET state='budget' WHERE grant_id=? AND state='pending'", (grant["id"],)
                )
                return
            binding = json.loads(grant["binding"])
            key = new_id()
            self.db.execute(
                "INSERT INTO memory_batches VALUES (?,?,?,?,?,?,NULL,'running')",
                (key, grant["id"], grant["binding_hash"], binding["model"], day(now), now),
            )
            rows = self.db.execute(
                """SELECT source_event_id FROM memory_inbox
                WHERE grant_id=? AND scope_id=? AND state='pending' ORDER BY rowid LIMIT 4""",
                (grant["id"], group[0]),
            ).fetchall()
            self.db.executemany(
                "UPDATE memory_inbox SET batch_id=?,source_no=?,state='running' WHERE source_event_id=?",
                [(key, i, row[0]) for i, row in enumerate(rows, 1)],
            )
        self.task = asyncio.create_task(self.run(key, binding))

    def validate(self, key, binding):
        d, now = self.driver, self.driver.clock()
        setting = d.current()
        grant = d.grant(setting)
        if (
            not enabled(grant)
            or setting["mode"] != "local"
            or not grant["starts_at"] <= now
            or not self.available(d.scope_of(setting), now)
            or d.api_binding(ready=False)[1] != binding
            or grant["binding_hash"] != digest(binding)
            or json.loads(grant["binding"]) != binding
        ):
            raise Rejected("authorization_changed")
        sources = []
        rows = self.db.execute(
            """SELECT n.*, b.budget_day FROM memory_inbox n
            JOIN memory_batches b ON b.attempt_id=n.batch_id WHERE n.batch_id=? AND b.state='running'
            ORDER BY n.source_no""",
            (key,),
        ).fetchall()
        from .projection_gate import denied
        blocked = denied(self.db, d.scope_of(setting))
        for row in rows:
            if row["source_event_id"] in blocked:
                raise Rejected("source_ineligible")
            original = self.db.execute("SELECT * FROM cognition_scopes WHERE id=?", (row["scope_id"],)).fetchone()
            scope = d.scope_of(original)
            event = row["source_event_id"]
            raw, stamp, evidence = d.source(scope, event)
            if (
                row["grant_id"] != grant["id"]
                or row["state"] != "running"
                or row["scope_id"] != rows[0]["scope_id"]
                or scope[:2] != d.scope_of(setting)[:2]
                or row["source_no"] != len(sources) + 1
                or (row["expires_at"] and not row["finished_at"] <= now < row["expires_at"])
                or stamp
                != tuple(original[k] for k in ("permission_version", "conversation_version", "context_generation"))
                or hash_text(raw["content"]) != row["source_hash"]
                or evidence
                or not full_message_claim.structured_source(raw["content"])
                or self.db.execute(
                    """SELECT 1 FROM extraction_attempts WHERE source_event_id=?
                        AND (status='admitted' OR sent_at IS NOT NULL)""",
                    (event,),
                ).fetchone()
            ):
                raise Rejected("source_ineligible")
            sources.append(raw)
        if not sources:
            raise Rejected("invalidated")
        return scope[:2], stamp[0], sources

    def revision(self, scope):
        from .hybrid_recall import epoch

        pending = self.db.execute(
            """SELECT id,version FROM memory_candidates
            WHERE owner_id=? AND character_id=? AND status='pending' ORDER BY id""",
            scope,
        )
        return epoch(self.db), [tuple(row) for row in pending]

    async def run(self, key, binding):
        from .batch_match import compare, ledger, match_file

        d = self.driver
        state = "unknown"
        try:
            scope, permission, messages = self.validate(key, binding)
            text = json.dumps(
                [dict(source=i, text=row["content"]) for i, row in enumerate(messages, 1)], ensure_ascii=False
            )
            from . import format_retry
            async with asyncio.timeout(90):
                output = await format_retry.messages(d, key, binding, protocol.INSTRUCTION, text,
                                                     lambda: self.validate(key, binding), "extraction")
            self.validate(key, binding)
            bases = {}
            proposals = protocol.parse(output, messages, bases=bases)
            # Hearsay stays on the independently authorized dialogue lane.
            # No editable candidate, update target or fact receipt can be minted.
            from . import growth_metrics
            for pos, *_ in proposals:
                if bases[pos] == "reported":
                    growth_metrics.event("reported_only")
            proposals = [p for p in proposals if bases[p[0]] != "reported"]
            received = [row["occurred_at"] for row in messages]
            engine = d.core.hybrid_recall
            if engine and engine.warming is not None:
                try:
                    await asyncio.shield(asyncio.wrap_future(engine.warming))
                except (ImportError, OSError, ValueError, RuntimeError):
                    pass
            encoder = engine.worker.encoder if engine else None
            passed, moves, selected = set(), {}, {}
            if binding.get("policy"):
                from . import batch_fidelity, batch_moves, batch_people
                moves, claims = batch_moves.prepare(d, scope, permission, binding, proposals, bases, received)

                def current(day):
                    return batch_moves.options(d, scope, permission, binding, day)

                def validate_moves():
                    if people:
                        if (self.revision(scope) != anchors or
                                batch_people.prepare(d, scope, permission, binding, claims.copy(), ordinary) != people):
                            raise Rejected("authorization_changed")
                    for day, choices in moves.values():
                        if choices and current(day) != choices:
                            raise Rejected("authorization_changed")

                ordinary = [p for p in proposals if p[0] not in moves]
                claims.extend(batch_fidelity.request(ordinary, bases, binding["policy"]))
                people = batch_people.prepare(d, scope, permission, binding, claims, ordinary)
                anchors = self.revision(scope) if people else None
                if claims and encoder is not None:
                    corrections = {}
                    passed = await batch_fidelity.review(
                        self, key, binding, claims, corrections=corrections, selected=selected,
                        validate_moves=validate_moves)
                    proposals = [(pos, n, data, corrections.get(pos, stance), replaces)
                                 for pos, n, data, stance, replaces in proposals]
            local = [p for p in proposals if p[0] not in moves]
            path = self.db.execute("PRAGMA database_list").fetchone()[2]
            # A concurrent review only invalidates the local comparison.
            # Keep the paid response, validate its own sources and compare anew.
            while True:
                self.validate(key, binding)
                revision = self.revision(scope)
                if path:
                    matches = await asyncio.to_thread(
                        match_file, path, scope, permission, d.clock(), local, encoder, received, bases
                    )
                else:
                    snapshot = ledger(d.memory, scope, permission, d.clock())
                    matches = await asyncio.to_thread(compare, local, snapshot, encoder, received, bases)
                with self.db:
                    self.db.execute("BEGIN IMMEDIATE")
                    d.core.check_text_database()
                    d.core.check_text_credential()
                    self.validate(key, binding)
                    if revision != self.revision(scope):
                        continue
                    if not self.db.execute(
                        "SELECT 1 FROM memory_batches WHERE attempt_id=? AND sent_at IS NOT NULL", (key,)
                    ).fetchone():
                        raise Rejected("invalidated")
                    if moves:
                        decisions = dict(zip((p[0] for p in local), matches, strict=True))
                        decisions.update(batch_moves.resolve(moves, selected, current))
                        matches = [decisions[p[0]] for p in proposals]
                    if binding.get("policy") and people:
                        try:
                            validate_moves()
                        except Rejected:
                            passed.difference_update(people)
                    self.save(key, scope, permission, messages, proposals, matches)
                    self.end(key, "done")
                    if binding.get("policy"):
                        from .memory_policy import consider
                        consider(d, key, scope, permission, proposals, bases, passed)
                        if moves and selected:
                            batch_moves.publish(d, key, scope, permission, moves, selected, current)
                    if engine and binding.get("continuity"):
                        asyncio.get_running_loop().call_soon(engine.episodes.idle, d.core, d.scope_of(d.current()))
                    return
        except Rejected as exc:
            state = str(exc)
        except (TimeoutError, OSError, ProtocolError, sqlite3.Error, ValueError):
            state = "failed"
        finally:
            with self.db:
                self.end(key, state)

    def save(self, key, scope, permission, messages, proposals, matches):
        from .batch_match import merge_reschedules

        memory = self.driver.memory
        evidence, candidates = {}, {}
        matches = merge_reschedules(messages, proposals, matches)
        # The model can mention the restatement before the actual change.
        rows = sorted(zip(proposals, matches, strict=True), key=lambda pair: pair[1][0] == "duplicate")
        for (pos, n, data, stance, _), (decision, target, sibling) in rows:
            raw = messages[n - 1]
            if n not in evidence:
                evidence[n] = new_id()
                self.db.execute(
                    "INSERT INTO memory_evidence VALUES (?,?,?,?,?,?,?,?)",
                    (
                        evidence[n],
                        *scope,
                        raw["source_event_id"],
                        permission,
                        VISIBILITY,
                        memory.owner_actor(),
                        self.driver.clock(),
                    ),
                )
            if decision == "duplicate":
                cid = candidates.get(sibling) if isinstance(sibling, int) else sibling
            else:
                cid = typed_memory.propose(
                    memory, scope, permission, raw, evidence[n], data, target if decision == "conflict" else None
                )
            candidates[pos] = cid
            self.db.execute(
                "INSERT INTO memory_batch_items VALUES (?,?,?,?,?,?,?,?,?)",
                (key, pos, n, evidence[n], stance, decision, cid, *(target or (None, None))),
            )
