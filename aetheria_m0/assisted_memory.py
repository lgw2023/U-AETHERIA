"""One explicitly reviewed source, one durable admission and one bounded inference."""
import asyncio
from contextlib import nullcontext
from dataclasses import asdict
from hashlib import sha256
import json
import os
import shutil

from . import assisted_claim as policy, memory_extraction_v3 as v3, typed_memory
from .adapters import DSHAdapter
from .schema_pipeline import MEMORY_INSTRUCTION, MEMORY_SCHEMA
from .identity import Rejected, Scope, new_id, now_ms
from .memory import VISIBILITY, digest
from .wire import ProtocolError

FIELDS = {
    "observation_source": ("source_event_id",),
    "observation_record": ("source_event_id", "start", "end", "topic", "review", "confirmed"),
    "assisted_source": ("source_event_id",),
    "assisted_preview": ("source_event_id", "start", "end", "renderer_pid", "request_key"),
    "assisted_update_preview": ("source_event_id", "start", "end", "renderer_pid", "request_key",
                                "memory_id", "memory_version"),
    "assisted_authorize": ("review", "max_calls"),
    "assisted_disable": (),
    "assisted_confirm": ("source_event_id", "start", "end", "renderer_pid", "preview", "request_key"),
    "assisted_receipt": ("request_key",),
    "assisted_cancel": ("request_key",),
    "assisted_recall_review": ("memory_id", "memory_version"),
    "assisted_recall_set": ("memory_id", "memory_version", "review", "allow"),
}


def hash_text(text):
    return sha256(text.encode()).hexdigest()


class AssistedMemory:
    transport = "extraction"
    bridge_name = "Extraction"
    result_table = "assisted_results"
    attempt_table = "extraction_attempts"

    def __init__(self, core):
        self.core = core
        self.db = core.store.db
        self.memory = core.store.memory
        self.task = None
        self.active = None
        self.clock = now_ms
        self.pid = None

    @property
    def root(self):
        return self.core.config.state / "extraction-runtime"

    def recover(self):
        with self.db:
            self.db.execute("UPDATE extraction_attempts SET status='unknown' WHERE status='admitted'")
        if self.root.is_dir() and not self.root.is_symlink():
            for path in self.root.iterdir():
                if (not path.is_symlink() and path.is_dir() and self.db.execute(
                        "SELECT 1 FROM extraction_attempts WHERE attempt_id=?", (path.name,)).fetchone()):
                    shutil.rmtree(path)
        self.refresh()

    def binding(self, scope, *, recall=False, ready=True):
        review, budget, binding = self.core.generation_driver.binding(
            scope, require_ready=ready, purpose="text_chat_memory" if recall else "memory_extraction")
        if self.core.schema and not recall:
            binding = {**binding, "discovery_rules": MEMORY_SCHEMA}
            route = self.core.live.public
            if (self.attempt_table == "extraction_attempts" and self.core.schema_v2
                    and route.get("role_schema") == v3.ROLE_SCHEMA):
                if not self.core.gateway or not self.memory.typed or route["thinking"] != "enabled":
                    raise Rejected("live_unavailable")
                binding.update(v3.controls(route["max_output_tokens"]))
            review = digest(binding)
        return review, budget, binding

    def revoke_service(self):
        with self.db:
            self.db.execute("UPDATE extraction_grants SET enabled=0 WHERE enabled=1")
            self.db.execute("UPDATE assisted_recall SET enabled=0 WHERE enabled=1")

    def refresh(self):
        for recall, table in ((False, "extraction_grants"), (True, "assisted_recall")):
            query = ("SELECT r.rowid AS row_id,v.owner_id,v.character_id,r.binding_hash FROM assisted_recall r "
                     "JOIN assisted_versions v USING(memory_id,version) WHERE enabled=1" if recall else
                     "SELECT rowid AS row_id,* FROM extraction_grants WHERE enabled=1")
            for row in self.db.execute(query).fetchall():
                try:
                    current = self.binding(Scope(row["owner_id"],row["character_id"],None), recall=recall, ready=False)[0]
                except Rejected:
                    current = None
                if current != row["binding_hash"]:
                    with self.db:
                        self.db.execute(f"UPDATE {table} SET enabled=0 WHERE rowid=?", (row["row_id"],))

    def source(self, scope, event):
        _, permission = self.memory.access(scope.character_id)
        raw = self.memory.collect_source(scope[:2], event)
        conv = self.core.store.conversations.get(scope)
        completed = self.db.execute("""
            SELECT 1 FROM turns t JOIN conversation_turns q USING(operation)
            WHERE t.operation=? AND t.state='completed' AND q.withdrawn_at IS NULL
        """, (raw["operation"],)).fetchone()
        if (not completed or raw["conversation_id"] != scope.conversation_id or conv["state"] != "active"
                or raw["kind"] != "user" or raw["actor_kind"] != "owner" or raw["actor_id"] != self.memory.owner_actor()):
            raise Rejected("evidence_unavailable")
        evidence = self.db.execute(f"""
            SELECT e.id,e.permission_version,x.candidate_id,r.attempt_id FROM memory_evidence e
            LEFT JOIN memory_extractions x ON x.evidence_id=e.id LEFT JOIN {self.memory.result_table} r ON r.evidence_id=e.id
            WHERE e.source_event_id=?
        """, (event,)).fetchone()
        if evidence and self.memory.observations and self.db.execute(
                "SELECT 1 FROM role_observations WHERE evidence_id=?", (evidence["id"],)).fetchone():
            raise Rejected("source_already_reviewed")
        if evidence and (evidence["permission_version"] != permission or evidence["candidate_id"] or evidence["attempt_id"]):
            raise Rejected("source_already_reviewed")
        return raw, (permission, conv["version"], conv["context_generation"]), evidence

    def spent(self, budget):
        return self.db.execute("""SELECT count(*) FROM extraction_attempts a JOIN extraction_grants g
                                  ON g.id=a.grant_id WHERE g.budget_id=?""", (budget,)).fetchone()[0]

    def authorization_review(self, scope, binding):
        last = self.db.execute("""SELECT id,enabled FROM extraction_grants WHERE owner_id=? AND character_id=?
                               ORDER BY rowid DESC LIMIT 1""",scope[:2]).fetchone()
        return digest([binding, tuple(last) if last else None])

    def plan(self, scope, req):
        pid = req["renderer_pid"]
        if type(pid) is not int or not 1 < pid < 2**31:
            raise Rejected("invalid_request")
        try:
            os.kill(pid, 0)
        except OSError:
            raise Rejected("surface_lost") from None
        if self.memory.batch and self.db.execute(
                "SELECT 1 FROM memory_inbox WHERE source_event_id=?", (req["source_event_id"],)).fetchone():
            raise Rejected("source_already_reviewed")
        raw, stamp, _ = self.source(scope, req["source_event_id"])
        if self.core.schema:
            from .full_message_claim import structured_source
            text = raw["content"]
            if (type(req["start"]) is not int or type(req["end"]) is not int
                    or (req["start"], req["end"]) != (0, len(text)) or not structured_source(text)):
                raise Rejected("invalid_selection")
            instruction = MEMORY_INSTRUCTION
        else:
            text = policy.selection(raw["content"], req["start"], req["end"])
            instruction = policy.INSTRUCTION
        review, budget, binding = self.binding(scope)
        grant = self.db.execute("""SELECT id,max_calls FROM extraction_grants
            WHERE owner_id=? AND character_id=? AND enabled=1 AND binding_hash=?""", (*scope[:2], review)).fetchone()
        target = None
        if binding.get("discovery_rules") == v3.SCHEMA:
            instruction = v3.INSTRUCTION
            # Only the local preview carries the selected chain. Reconstruct
            # it from the durable receipt on each validation, never the prompt.
            if "memory_id" in req.keys():
                target = (req["memory_id"], req["memory_version"])
            elif "preview" in req.keys() and isinstance(req["preview"], str) and "." in req["preview"]:
                try:
                    _, mid, version = req["preview"].split(".")
                    target = (mid, int(version))
                except ValueError:
                    raise Rejected("invalid_request") from None
            if target:
                typed_memory.closure(self.memory, scope[:2], stamp[0], *target)
        elif "memory_id" in req.keys():
            raise Rejected("invalid_request")
        source_hash = hash_text(raw["content"])
        input_hash = hash_text(instruction + "\0" + text)
        frozen = [*scope, req["source_event_id"], req["start"], req["end"], source_hash, input_hash, pid,
                  *stamp, grant["id"] if grant else None, review]
        preview = (digest([req["request_key"], frozen, target]) + ".%s.%d" % target if target
                   else digest([req["request_key"], frozen]))
        return dict(text=text, instruction=instruction, review=self.authorization_review(scope,review), used=self.spent(budget),
                    max_calls=grant["max_calls"] if grant else 0, authorized=bool(grant), preview=preview, **({"target": target} if target else {}),
                    **{k:v for k,v in binding.items() if k != "credential_tag"}), frozen

    def receipt(self, scope, key):
        row = self.db.execute("""SELECT a.request_key,a.attempt_id,a.status,a.sent_at,r.candidate_id FROM extraction_attempts a
            LEFT JOIN assisted_results r USING(attempt_id) WHERE (a.owner_id,a.character_id,a.conversation_id,a.request_key)
            =(?,?,?,?)""", (*scope, key)).fetchone()
        if not row:
            raise Rejected("not_found")
        return dict(row)

    def command(self, scope, method, req, valid_id):
        if req.get("owner_id") != scope.owner_id or scope.conversation_id is None:
            raise Rejected("stale_binding")
        keys = FIELDS[method]
        if any(k not in req for k in keys) or any(not valid_id(req[k]) for k in keys
                if k in {"source_event_id", "request_key", "memory_id"}):
            raise Rejected("invalid_request")
        if method.startswith("observation_"):
            from .role_observation import command
            return command(self, scope, method, req)
        if method == "assisted_receipt":
            return self.receipt(scope, req["request_key"])
        if method == "assisted_cancel":
            row = self.receipt(scope, req["request_key"])
            if row["status"] == "admitted":
                self.end(req["request_key"], "cancelled")
                if self.core.gateway:
                    self.core.gateway.cancel(row["attempt_id"])
            return self.receipt(scope, req["request_key"])
        if method == "assisted_disable":
            with self.db:
                self.db.execute("UPDATE extraction_grants SET enabled=0 WHERE owner_id=? AND character_id=?", scope[:2])
            return {"enabled": False}
        if method.startswith("assisted_recall_"):
            return self.recall(scope, method, req)
        if method == "assisted_source":
            return {"text": self.source(scope, req["source_event_id"])[0]["content"]}
        if method == "assisted_authorize":
            review, budget, binding = self.binding(scope)
            maximum = req["max_calls"]
            if req["review"] != self.authorization_review(scope,review) or type(maximum) is not int or not max(1,self.spent(budget)) <= maximum <= 8:
                raise Rejected("invalid_request")
            with self.db:
                self.db.execute("UPDATE extraction_grants SET enabled=0 WHERE owner_id=? AND character_id=?", scope[:2])
                self.db.execute("INSERT INTO extraction_grants VALUES (?,?,?,?,?,?,?,1)",
                                (new_id(), *scope[:2], review, json.dumps(binding), budget, maximum))
            return {"authorized": True}
        if method in ("assisted_preview", "assisted_update_preview"):
            return self.plan(scope, req)[0]
        key = req["request_key"]
        prior = self.db.execute("SELECT * FROM extraction_attempts WHERE request_key=?", (key,)).fetchone()
        if prior:
            if any(prior[k] != req[k] for k in ("preview","source_event_id","start","end","renderer_pid")):
                raise Rejected("id_conflict")
            return self.receipt(scope, key)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            plan, frozen = self.plan(scope, req)
            if self.active or self.core.active or self.core.store.queued():
                raise Rejected("busy")
            if plan["preview"] != req["preview"] or not plan["authorized"]:
                raise Rejected("authorization_changed")
            if plan["used"] >= plan["max_calls"]:
                raise Rejected("budget_exhausted")
            sent = self.db.execute("SELECT sent_at,status FROM continuous_attempts WHERE source_event_id=?", (req["source_event_id"],)).fetchone()
            if sent and sent["sent_at"] is not None and sent["status"]=="admitted":
                raise Rejected("busy")
            previous_task = self.reserve_resource("owner_extraction")
            attempt = new_id()
            self.db.execute("""INSERT INTO extraction_attempts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'admitted',?,NULL)""",
                            (key, attempt, frozen[-2], *frozen[:-2], plan["preview"], now_ms()))
        self.active = key
        self.task = asyncio.create_task(self.run(scope, key, previous_task))
        return self.receipt(scope, key)

    def reserve_resource(self, reason):
        if self.core.assisted.active or self.core.reflection.active or self.core.active or self.core.store.queued():
            raise Rejected("busy")
        # Only supersede an unfinished model generation that has not submitted fetch.
        driver = self.core.generation_driver
        pending = self.db.execute("""SELECT a.event_id,a.sent_at FROM proactive_attempts a
            JOIN proactive_events e USING(event_id) WHERE e.status='pending' AND e.content_mode='model'
            AND a.generation IN ('admitted','generating')""").fetchone()
        previous_task = driver.task
        if pending and pending["sent_at"] is not None:
            raise Rejected("busy")
        if pending:
            event = driver.policy.open_event()
            if not event or event["event_id"] != pending["event_id"]:
                raise Rejected("busy")
            driver.policy.end(event, driver.policy.clock(), "suppressed", reason)
            driver.finish(event["event_id"], reason)
        return self.core.continuous.preempt(reason) or previous_task

    def recall(self, scope, method, req, *, join=False):
        if join and (not self.db.in_transaction or req.get("allow") is not True):
            raise Rejected("invalid_request")
        mid, version = req["memory_id"], req["memory_version"]
        if type(version) is not int or not self.memory.assisted_version(mid, version):
            raise Rejected("evidence_unavailable")
        _, permission = self.memory.access(scope.character_id)
        typed = typed_memory.version_kind(self.memory, scope[:2], mid, version)
        if not typed:
            self.core.store.memory_projection.approved(scope[:2], permission, self.memory.owner_actor(), mid, version)
        row = self.db.execute("SELECT * FROM assisted_recall WHERE memory_id=? AND version=?", (mid,version)).fetchone()
        if method.endswith("_set") and req["allow"] is False:
            with self.db:
                if self.memory.category_policy:
                    self.db.execute("UPDATE memory_version_policy SET denied=1 WHERE memory_id=? AND version=?",
                                    (mid, version))
                if typed:
                    typed_memory.revoke(self.db, scope[:2], mid, version)
                else:
                    self.db.execute("UPDATE assisted_recall SET enabled=0 WHERE memory_id=? AND version=?", (mid,version))
            self.core.wake.set()
            return {"enabled":False}
        binding_id, _, binding = self.binding(scope, recall=True)
        if not self.core.live.memory_enabled:
            raise Rejected("memory_category_unapproved")
        recipient = digest(asdict(self.core.effective_recipient))
        review = digest([binding_id, mid, version, recipient, row["receipt"] if row else None, bool(row and row["enabled"])])
        if typed:
            group = typed_memory.closure(self.memory, scope[:2], permission, mid, version, at=self.clock())
            receipts = []
            for key in sorted(group.keys() - {(mid, version)}):
                approved = self.db.execute("""SELECT receipt FROM eligible_assisted_recall
                    WHERE (memory_id,version,recipient,binding_hash,permission_version)=(?,?,?,?,?)""",
                                           (*key, recipient, binding_id, permission)).fetchone()
                if not approved:
                    raise Rejected("evidence_unavailable")
                receipts.append((*key, approved["receipt"]))
            review = digest([review, group[mid, version]["stamp"], receipts])
        if method.endswith("_review"):
            return dict(review=review, enabled=bool(row and row["enabled"] and row["binding_hash"] == binding_id),
                        messages_url=binding["messages_url"], model=binding["model"])
        if req["allow"] is not True or review != req["review"]:
            raise Rejected("authorization_changed")
        with (nullcontext() if join else self.db):
            if typed:
                typed_memory.revoke(self.db, scope[:2], mid, version)
            if self.memory.category_policy:
                self.db.execute("UPDATE memory_version_policy SET denied=0,chat_receipt=NULL WHERE memory_id=? AND version=?",
                                (mid, version))
            self.db.execute("""INSERT OR REPLACE INTO assisted_recall VALUES (?,?,?,?,?,?,1)""",
                            (mid,version,new_id(),recipient,binding_id,permission))
        return {"enabled":True}

    def end(self, key, status):
        with self.db:
            self.db.execute("UPDATE extraction_attempts SET status=? WHERE request_key=? AND status='admitted'", (status,key))

    def validate(self, scope, key):
        row = self.db.execute("SELECT * FROM extraction_attempts WHERE request_key=?", (key,)).fetchone()
        if row["status"] != "admitted" or self.active != key or self.core.active or self.core.store.queued():
            raise Rejected("invalidated")
        plan, _ = self.plan(scope, row)
        if plan["preview"] != row["preview"] or not plan["authorized"] or plan["used"] > plan["max_calls"]:
            raise Rejected("authorization_changed")
        return row, plan

    async def run(self, scope, key, previous_task=None):
        directory = None
        outcome = "unknown"
        try:
            if previous_task and not previous_task.done():
                await asyncio.shield(previous_task)
            row, plan = self.validate(scope, key)
            attempt = row["attempt_id"]
            if self.core.gateway:
                async with asyncio.timeout(25):
                    proposal = self.parse_result(await self.gateway_result(scope, key, row, plan), plan)
            else:
                if plan.get("discovery_rules") == v3.SCHEMA:
                    raise Rejected("live_unavailable")
                self.root.mkdir(mode=0o700, exist_ok=True)
                directory = self.root / attempt
                directory.mkdir(mode=0o700)
                async with asyncio.timeout(25), DSHAdapter.open(self.core.config, attempt, **{self.transport: (key, directory)}) as adapter:
                    self.pid = adapter.pid
                    await adapter.bridge.call("watch" + self.bridge_name)
                    self.validate(scope,key)
                    await adapter.bridge.call("admit" + self.bridge_name, dict(text=plan["text"], instruction=plan["instruction"],
                                                                      deadline=self.fetch_deadline(scope, row)))
                    self.validate(scope,key)
                    message = await adapter.prompt(plan["text"])
                    event = asyncio.create_task(adapter.next_event())
                    try:
                        while True:
                            self.validate(scope,key)
                            done, _ = await asyncio.wait({event},timeout=0.2)
                            if not done:
                                continue
                            frame = event.result()
                            if frame.get("messageId") != message or frame.get("sessionId") != attempt:
                                raise Rejected("invalid_output")
                            if frame["event"] == "terminal":
                                if frame["kind"] != "completed" or len(frame["messages"]) != 1:
                                    raise Rejected("generation_failed")
                                proposal = self.parse_result(frame["messages"][0]["text"], plan)
                                break
                            if frame["event"] not in ("turn","attempt","delta"):
                                raise Rejected("invalid_output")
                            event = asyncio.create_task(adapter.next_event())
                    finally:
                        event.cancel()
                        await asyncio.gather(event, return_exceptions=True)
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                if self.core.gateway:
                    self.core.check_text_database()
                    self.core.check_text_credential()
                row, plan = self.validate(scope,key)
                if row["sent_at"] is None:
                    raise Rejected("unknown")
                outcome = self.save_result(scope, row, plan, proposal)
        except Rejected as exc:
            outcome = str(exc)
        except TimeoutError:
            outcome = "timeout"
        except (EOFError, ProtocolError, OSError):
            outcome = "generation_failed"
        finally:
            if directory and directory.is_dir():
                shutil.rmtree(directory)
            self.end(key,outcome)
            self.active = self.pid = None

    def send_guard(self, scope, key, row, plan, binding):
        def validate():
            current, fresh = self.validate(scope, key)
            grant = self.db.execute(f"SELECT binding FROM {self.transport}_grants WHERE id=? AND enabled=1",
                                    (current["grant_id"],)).fetchone()
            if (not grant or json.loads(grant["binding"]) != binding or current["attempt_id"] != row["attempt_id"]
                    or fresh["text"] != plan["text"] or fresh["instruction"] != plan["instruction"]
                    or hash_text(plan["instruction"] + "\0" + plan["text"]) != current["input_hash"]):
                raise Rejected("authorization_changed")
            active = fresh["binding"] if "binding" in fresh else self.binding(scope)[2]
            if active != binding:
                raise Rejected("authorization_changed")

        return self.core.background_send(self.attempt_table, row["attempt_id"],
                                         self.fetch_deadline(scope, row), validate, self.clock)

    async def gateway_result(self, scope, key, row, plan):
        binding = self.binding(scope)[2]
        guard = self.send_guard(scope, key, row, plan, binding)
        task = asyncio.create_task(self.core.gateway.messages(
            row["attempt_id"], binding, plan["instruction"], plan["text"], guard))
        try:
            while not task.done():
                await asyncio.wait({task}, timeout=0.2)
                self.validate(scope, key)
            return task.result()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def fetch_deadline(self, scope, row):
        return now_ms()+2000

    def parse_result(self, raw, plan):
        if plan.get("discovery_rules") == v3.SCHEMA:
            result = v3.parse(raw, plan["text"])
            if isinstance(result, dict):
                # Manual and continuous extraction share this model boundary.
                # Only the specified literal field must survive summarization.
                field = {"event": "object", "relation": "relation", "open_loop": "commitment"}.get(result["kind"])
                if field and field in result and (result[field] not in plan["text"] or result[field] not in result["content"]):
                    raise Rejected("invalid_output")
            if plan.get("target") and not isinstance(result, dict):
                raise Rejected("unrepresented")
            return result
        if self.core.schema:
            from .full_message_claim import structured_result
            fact = structured_result(raw, plan["text"])
            return (fact.claim, fact.qualifiers) if fact else None
        return policy.result(raw, plan["text"])

    def save_result(self, scope, row, plan, proposal, *, local_span=None, rules=policy.RULES):
        if self.core.schema:
            rules = MEMORY_SCHEMA
        attempt, key = row["attempt_id"], row["request_key"]
        raw, stamp, evidence = self.source(scope,row["source_event_id"])
        eid = evidence["id"] if evidence else new_id()
        if not evidence:
            self.db.execute("INSERT INTO memory_evidence VALUES (?,?,?,?,?,?,?,?)",
                            (eid,*scope[:2],row["source_event_id"],stamp[0],VISIBILITY,self.memory.owner_actor(),now_ms()))
        cid = quote = content = qualifiers = None
        if plan.get("discovery_rules") == v3.SCHEMA:
            rules = v3.SCHEMA
        if isinstance(proposal, dict) and rules == v3.SCHEMA:
            cid = typed_memory.propose(self.memory, scope[:2], stamp[0], raw, eid, proposal, plan.get("target"))
            quote, content, qualifiers = plan["text"], proposal["content"], json.dumps([proposal["modality"]])
        elif proposal:
            claim, quals = proposal
            content = claim.content
            qualifiers = json.dumps(quals)
            quote = local_span.quote if local_span else plan["text"]
            current = None
            if local_span:
                current = self.memory.current_for(scope[:2], self.memory.owner_actor(), claim.memory_type, claim.topic)
            if not current or current["content"] != claim.content:
                cid = self.memory.propose(scope[:2],stamp[0],raw,claim,creator="memory_extraction")
            if local_span and cid:
                prior = self.memory.candidate(scope[:2], cid)
                if prior["status"] != "pending" or prior["created_by"] != "memory_extraction":
                    cid = None
        self.db.execute(f"INSERT INTO {self.result_table} VALUES (?,?,?,?,?,?,?,?)",
                        (eid,attempt,cid,plan["model"],rules,quote,content,qualifiers))
        if local_span:
            self.db.execute("INSERT INTO local_discovery_spans VALUES (?,?,?)", (eid, local_span.start, local_span.end))
        outcome = "candidate" if cid else "no_candidate"
        self.db.execute(f"UPDATE {self.attempt_table} SET status=? WHERE request_key=?", (outcome,key))
        return outcome

    def yield_to_chat(self):
        # Revoke the admission synchronously. A late transport can finish cleanup
        # but validate() will never let it publish, even if cancellation is slow.
        if self.active and self.task and not self.task.done():
            self.end(self.active, "cancelled")
            key = self.active
            self.task.cancel()

            def release(_):
                if self.active == key:
                    self.active = None
            self.task.add_done_callback(release)

    async def stop(self):
        if self.task and not self.task.done():
            self.end(self.active, "cancelled")
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.active = self.pid = None
