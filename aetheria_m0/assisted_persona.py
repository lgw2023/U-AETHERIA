"""Explicit personality reflection. Core owns evidence identities and every durable decision."""
from dataclasses import asdict
import asyncio
import json
import os
import shutil

from . import reflection_contract as contract
from .assisted_memory import AssistedMemory, hash_text
from .identity import Rejected, Scope, new_id
from .memory import VISIBILITY, digest
from .role_observation import TOPICS, category, eligible

SELECTION = ("field_id", "selection", "renderer_pid", "request_key")
COMMANDS = {
    "reflection_sources": ("field_id", "after"),
    "reflection_preview": SELECTION,
    "reflection_inbox": ("before",),
    "reflection_defer": (*SELECTION, "preview"),
    "reflection_confirm": (*SELECTION, "preview"),
    "reflection_authorize": (*SELECTION, "review", "max_calls"),
    "reflection_disable": (),
    "reflection_cancel": ("request_key",),
    "reflection_receipt": ("request_key",),
    "reflection_text_review": ("field_id",),
    "reflection_text_set": ("field_id", "review", "allow"),
}


class AssistedPersona(AssistedMemory):
    transport = "reflection"
    attempt_table = "reflection_attempts"
    bridge_name = "Reflection"

    def __init__(self, core):
        super().__init__(core)
        self.idle_key = self.idle_surface = None

    @property
    def root(self):
        return self.core.config.state / "reflection-runtime"

    @property
    def persona(self):
        return self.core.store.persona

    def recover(self):
        with self.db:
            self.db.execute("UPDATE reflection_attempts SET status='unknown' WHERE status='admitted'")
            self.db.execute("UPDATE reflection_attempts SET status='cancelled' WHERE status='waiting_idle'")
            # An observed route/credential change permanently retires the old purpose receipt.
            for table, text in (("reflection_grants",False), ("reflection_text_grants",True)):
                for row in self.db.execute(f"SELECT rowid,* FROM {table} WHERE enabled=1").fetchall():
                    scope = Scope(row["owner_id"],row["character_id"],None)
                    try:
                        identity = self.binding(scope,text=text,ready=False)[0]
                    except Rejected:
                        identity = None
                    if identity != row["binding_hash"]:
                        self.db.execute(f"UPDATE {table} SET enabled=0 WHERE rowid=?", (row["rowid"],))
        if self.root.is_dir() and not self.root.is_symlink():
            for path in self.root.iterdir():
                if path.is_dir() and not path.is_symlink() and self.db.execute(
                        "SELECT 1 FROM reflection_attempts WHERE attempt_id=?", (path.name,)).fetchone():
                    shutil.rmtree(path)

    def revoke_service(self):
        with self.db:
            self.retire_idle()
            self.db.execute("UPDATE reflection_grants SET enabled=0 WHERE enabled=1")
            self.db.execute("UPDATE reflection_text_grants SET enabled=0 WHERE enabled=1")

    def binding(self, scope, *, text=False, ready=True):
        identity, budget, binding = self.core.generation_driver.binding(scope, require_ready=ready,
                purpose="text_chat_reflected_field" if text else "persona_reflection")

        if not text and self.core.schema_v2 and self.core.live.public.get("role_schema"):
            route = self.core.live.public
            if (route.get("thinking") != "enabled" or route.get("thinking_effort") != "low"
                    or binding["model"] != "deepseek-flash"
                    or (route["mode"] != "local_fixture" and
                        binding["messages_url"] != "https://api.deepseek.com/anthropic/v1/messages")):
                raise Rejected("live_unavailable")
            binding.update(thinking="enabled", thinking_effort="low", max_tokens=route["max_output_tokens"],
                           instruction_hash=hash_text(contract.INSTRUCTION))
            identity = digest(binding)
        return identity, budget, binding

    def inbox(self, scope, before):
        if type(before) is not int or not 1 <= before < 2**63:
            raise Rejected("invalid_cursor")
        _, permission = self.persona.access(scope.character_id)
        cv = self.core.store.conversations.get(scope)
        if cv["state"] != "active":
            raise Rejected("archived")
        rows = self.db.execute("""SELECT a.rowid AS cursor,a.candidate_id FROM reflection_attempts a
            JOIN evolution_candidates c ON c.id=a.candidate_id
            WHERE (a.owner_id,a.character_id,a.conversation_id)=(?,?,?) AND a.rowid<?
              AND c.permission_version=? AND c.status='pending' AND a.status='candidate'
              AND NOT EXISTS (SELECT 1 FROM evolution_evidence e JOIN experience_sources x USING(source_event_id)
                    JOIN conversation_turns q USING(operation) WHERE e.candidate_id=c.id
                    AND (x.conversation_id<>? OR q.context_generation<>? OR q.withdrawn_at IS NOT NULL))
            ORDER BY a.rowid DESC LIMIT 13""", (*scope, before, permission, scope.conversation_id,
                                                cv["context_generation"])).fetchall()
        items = []
        for row in rows[:12]:
            item = self.persona.inspect(scope.character_id, row["candidate_id"])
            if item["status"] == "pending" and item["evidence_state"] == "valid":
                items.append({k: item[k] for k in ("id", "version", "field_id", "base_persona_version",
                                                   "before", "after", "reason", "locked")})
        return dict(items=items, next_cursor=rows[11]["cursor"] if len(rows)>12 else None)

    def idle_ready(self, scope):
        driver, policy = self.core.continuous, self.core.proactive
        p = policy.presence
        return (p and p.scope == scope and p.available and not driver.active and not self.core.intent_pending
                and driver.available(scope, driver.clock(), reflecting=True)
                and policy.target(scope)[:2] == (True, p.stamp)
                and not policy.still_quiet(scope, p.stamp, policy.monotonic())
                and (p.surface, p.since) == self.idle_surface)

    def retire_idle(self, scope=None):
        # Join the caller's transaction. Never cancel an unrelated manual run.
        key = self.idle_key
        if not key or (scope and not self.db.execute("""SELECT 1 FROM reflection_attempts
                WHERE request_key=? AND owner_id=? AND character_id=?""", (key, *scope[:2])).fetchone()):
            return
        self.db.execute("""UPDATE reflection_attempts SET status='cancelled'
            WHERE request_key=? AND status IN ('waiting_idle','admitted')""", (key,))
        self.idle_key = self.idle_surface = None
        if self.active == key and self.task and not self.task.done():
            self.task.cancel()

    def idle_finished(self, key, task):
        # Cancellation can predate the coroutine's first instruction.
        if self.task is task and self.active == key:
            self.active = None
        if self.idle_key == key:
            self.idle_key = self.idle_surface = None

    def tick_idle(self):
        if not self.idle_key or self.active:
            return
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            key = self.idle_key
            row = self.db.execute("SELECT * FROM reflection_attempts WHERE request_key=?", (key,)).fetchone()
            if not row or row["status"] != "waiting_idle":
                self.idle_key = self.idle_surface = None
                return
            scope = Scope(*(row[k] for k in Scope._fields))
            setting = self.core.continuous.current(scope)
            p = self.core.proactive.presence
            if (not setting or setting["mode"] != "local" or not p or p.scope != scope
                    or (p.surface, p.since) != self.idle_surface or self.core.proactive.monotonic() >= p.lease_until
                    or not row["admitted_at"] <= self.core.continuous.clock() < row["expires_at"]):
                self.retire_idle()
                return
            if not self.idle_ready(scope):
                return
            self.db.execute("UPDATE reflection_attempts SET status='admitted' WHERE request_key=?", (key,))
        self.active = key
        self.task = asyncio.create_task(self.run(scope, key))
        self.task.add_done_callback(lambda task: self.idle_finished(key, task))

    def evidence_row(self, scope, field, permission, ref):
        if not isinstance(ref, dict) or ref.keys() != {"memory_id", "memory_version", "evidence_id"}:
            raise Rejected("invalid_selection")
        mid, version, eid = ref["memory_id"], ref["memory_version"], ref["evidence_id"]
        if not all(isinstance(v, str) and 1 <= len(v) <= 64 for v in (mid, eid)) or type(version) is not int or not 1 <= version < 2**63:
            raise Rejected("invalid_selection")
        actor = self.memory.identity.get(scope.character_id)["actor_id"]
        item = self.core.store.memory_projection.approved(scope[:2], permission, actor, mid, version)
        topic = category(item["topic"])
        if topic not in TOPICS or TOPICS[topic][0] != field or not eligible(topic, item["content"]):
            raise Rejected("evidence_unavailable")
        row = self.db.execute("""
            SELECT o.quote,x.turn_id,x.source_event_id,x.conversation_id,h.content,o.start,o.end,x.operation,c.version AS source_conversation_version,c.context_generation AS source_generation,
                   EXISTS(SELECT 1 FROM memory_reviews r WHERE r.candidate_id=o.candidate_id AND action='edit') AS edited
            FROM memory_source_links l JOIN role_observations o USING(evidence_id)
            JOIN memory_evidence e ON e.id=l.evidence_id JOIN experience_sources x USING(source_event_id)
            JOIN conversation_history h ON h.seq=x.history_seq JOIN turns t ON t.operation=x.operation
            JOIN conversation_turns q ON q.operation=x.operation JOIN conversations c ON c.id=x.conversation_id
            WHERE (l.owner_id,l.character_id,l.memory_id,l.version,l.evidence_id)=(?,?,?,?,?)
            AND h.kind='user' AND x.actor_id=? AND t.state='completed' AND q.withdrawn_at IS NULL AND c.state='active'
            AND NOT EXISTS(SELECT 1 FROM evolution_evidence v WHERE v.field_id=? AND v.source_event_id=x.source_event_id)
        """, (*scope[:2], mid, version, eid, self.memory.owner_actor(), field)).fetchone()
        if not row or row["content"][row["start"]:row["end"]] != row["quote"]:
            raise Rejected("evidence_unavailable")
        return {**ref, **{k: row[k] for k in ("turn_id","source_event_id","conversation_id","quote",
                                              "source_conversation_version","source_generation")},
                "text": item["content"], "owner_edited": bool(row["edited"] or item["change_reason"] == "user_correction"),
                "expires": item["valid_until"]}

    def sources(self, scope, field, after):
        if type(after) is not int or not 0 <= after < 2**63:
            raise Rejected("invalid_request")
        _, permission = self.memory.access(scope.character_id)
        rows = self.db.execute("""
            SELECT l.rowid AS cursor,l.memory_id,l.version AS memory_version,l.evidence_id FROM role_observations o
            JOIN memory_source_links l USING(evidence_id) JOIN memory_items i ON i.id=l.memory_id
            JOIN memory_versions v ON (v.memory_id,v.version)=(l.memory_id,l.version)
            WHERE (l.owner_id,l.character_id)=(?,?) AND i.topic GLOB ? AND l.rowid>? AND v.status='active'
            ORDER BY l.rowid LIMIT 13
        """, (*scope[:2], "observation."+field+".*", after)).fetchall()
        items = []
        for row in rows[:12]:
            try:
                items.append(self.evidence_row(scope, field, permission, {k:row[k] for k in row.keys() if k!="cursor"}))
            except Rejected:
                continue
        return {"items": items, "next_cursor": rows[11]["cursor"] if len(rows)>12 else None}

    def plan(self, scope, req):
        field, pid, refs = req["field_id"], req["renderer_pid"], req["selection"]
        if field not in contract.FIELDS or type(pid) is not int or not 1 < pid < 2**31:
            raise Rejected("invalid_request")
        try:
            os.kill(pid, 0)
        except OSError:
            raise Rejected("surface_lost") from None
        actual, permission = self.persona.access(scope.character_id)
        cv = self.core.store.conversations.get(scope)
        if actual != scope[:2] or cv["state"] != "active":
            raise Rejected("stale_binding")
        if self.persona.writable(actual, field)["locked"] or self.persona.paused(actual):
            raise Rejected("field_locked")
        if not isinstance(refs, list) or not 2 <= len(refs) <= 4:
            raise Rejected("insufficient_evidence")
        evidence = [self.evidence_row(scope, field, permission, ref) for ref in refs]
        if len({r["turn_id"] for r in evidence}) != len(refs) or len({r["memory_id"] for r in evidence}) != len(refs):
            raise Rejected("duplicate_evidence")
        version = self.persona.current(actual)
        current = self.persona.values(actual, permission, version).get(field)
        text = contract.payload(field, json.loads(current[0]) if current else None, [r["text"] for r in evidence])
        identity, budget, binding = self.binding(scope)
        grant = self.db.execute("""SELECT id,max_calls,enabled,binding_hash FROM reflection_grants
              WHERE owner_id=? AND character_id=? ORDER BY rowid DESC LIMIT 1""", actual).fetchone()
        used = self.db.execute("""SELECT count(*) FROM reflection_attempts a JOIN reflection_grants g
                                  ON a.grant_id=g.id WHERE g.budget_id=?""", (budget,)).fetchone()[0]
        active = bool(grant and grant["enabled"] and grant["binding_hash"] == identity)
        revision = self.db.execute("SELECT max(seq) FROM persona_reviews WHERE owner_id=? AND character_id=?", actual).fetchone()[0]
        review = digest([*scope, field, version, permission, cv["version"], cv["context_generation"], pid,
                         req["request_key"], evidence, text, identity, revision, tuple(grant) if grant else None])
        plan = dict(field=field, persona_version=version, text=text, instruction=contract.INSTRUCTION, evidence=evidence,
                    review=review, preview=digest([review, active]), authorized=active, used=used,
                    max_calls=grant["max_calls"] if active else 0, **{k:v for k,v in binding.items() if k!="credential_tag"})
        return plan, (identity, budget, binding, grant)

    def receipt(self, scope, key):
        row = self.db.execute("""SELECT request_key,attempt_id,status,sent_at,candidate_id FROM reflection_attempts
                          WHERE (owner_id,character_id,conversation_id,request_key)=(?,?,?,?)""", (*scope,key)).fetchone()
        if not row:
            raise Rejected("not_found")
        return dict(row)

    def command(self, scope, method, req, valid_id):
        if req.keys() - {"method", "id"} != {"owner_id","character_id","conversation_id",*COMMANDS[method]} or req["owner_id"] != scope.owner_id:
            raise Rejected("invalid_request")
        if "field_id" in req and (not isinstance(req["field_id"], str) or req["field_id"] not in contract.FIELDS):
            raise Rejected("invalid_request")
        key = req.get("request_key")
        if "request_key" in req and not valid_id(key):
            raise Rejected("invalid_request")
        if method == "reflection_inbox":
            return self.inbox(scope, req["before"])
        if method == "reflection_sources":
            return self.sources(scope, req["field_id"], req["after"])
        if method.startswith("reflection_text_"):
            return self.text_use(scope, method, req)
        if method == "reflection_receipt":
            return self.receipt(scope, key)
        if method == "reflection_cancel":
            row = self.receipt(scope, key)
            if key == self.idle_key:
                with self.db:
                    self.retire_idle(scope)
            else:
                self.end(key, "cancelled")
            if self.core.gateway:
                self.core.gateway.cancel(row["attempt_id"])
            return self.receipt(scope, key)
        if method == "reflection_disable":
            with self.db:
                self.db.execute("UPDATE reflection_grants SET enabled=0 WHERE owner_id=? AND character_id=?",scope[:2])
                self.retire_idle(scope)
            return {"enabled":False}
        if method == "reflection_preview":
            return self.plan(scope, req)[0]
        deferred = method == "reflection_defer"
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if method == "reflection_confirm" or deferred:
                prior = self.db.execute("SELECT * FROM reflection_attempts WHERE request_key=?", (key,)).fetchone()
                if prior:
                    if (req["preview"] != prior["preview"] or req["selection"] != json.loads(prior["selection"])
                            or req["renderer_pid"] != prior["renderer_pid"] or req["field_id"] != prior["field_id"]):
                        raise Rejected("id_conflict")
                    return self.receipt(scope,key)
            plan, (identity,budget,binding,grant) = self.plan(scope,req)
            if method == "reflection_authorize":
                maximum = req["max_calls"]
                if req["review"] != plan["review"] or type(maximum) is not int or not max(1,plan["used"]) <= maximum <= 8:
                    raise Rejected("invalid_request")
                self.db.execute("UPDATE reflection_grants SET enabled=0 WHERE owner_id=? AND character_id=?",scope[:2])
                self.retire_idle(scope)
                self.db.execute("INSERT INTO reflection_grants VALUES (?,?,?,?,?,?,?,1)",
                                (new_id(), *scope[:2], identity, json.dumps(binding), budget, maximum))
                return {"authorized":True}
            if req["preview"] != plan["preview"] or not plan["authorized"]:
                raise Rejected("authorization_changed")
            if plan["used"] >= plan["max_calls"]:
                raise Rejected("budget_exhausted")
            if deferred:
                setting = self.core.continuous.current(scope)
                p = self.core.proactive.presence
                if (not self.core.gateway or binding.get("thinking_effort") != "low" or not setting
                        or setting["mode"] != "local" or not p or p.scope != scope
                        or self.core.proactive.monotonic() >= p.lease_until):
                    raise Rejected("stale_binding")
                driver = self.core.continuous
                growth = driver.growth(scope, setting, plan["field"])
                if growth.get("signature") != driver.growth_signature(
                        scope, plan["field"], plan["persona_version"], plan["evidence"]):
                    raise Rejected("evidence_unavailable")
                if self.active or self.db.execute("SELECT 1 FROM reflection_attempts WHERE status='waiting_idle'").fetchone():
                    raise Rejected("busy")
            else:
                previous = self.reserve_resource("owner_reflection")
            expiry = min((r["expires"] for r in plan["evidence"] if r["expires"] is not None), default=None)
            attempt_id = new_id()
            admitted_at = self.core.continuous.clock()
            if deferred:
                limit = admitted_at + 15 * 60_000
                expiry = min(limit, expiry) if expiry is not None else limit
            self.db.execute("""INSERT INTO reflection_attempts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,NULL)""",
                (key,attempt_id,grant["id"],*scope,req["field_id"],plan["persona_version"],req["renderer_pid"],
                 json.dumps(req["selection"]), plan["preview"],hash_text(contract.INSTRUCTION+"\0"+plan["text"]),expiry,
                 "waiting_idle" if deferred else "admitted",admitted_at))
            self.core.continuous.record_reflection(scope,plan,attempt_id)
        if deferred:
            self.idle_key, self.idle_surface = key, (p.surface, p.since)
            return self.receipt(scope, key)
        self.active = key
        self.task = asyncio.create_task(self.run(scope,key,previous))
        return self.receipt(scope,key)

    def fetch_deadline(self, scope, row):
        deadline = super().fetch_deadline(scope, row)
        if row["request_key"] == self.idle_key:
            deadline = min(deadline, self.core.continuous.fetch_deadline(scope, row))
        if self.core.gateway and row["expires_at"] is not None:
            return min(deadline, row["expires_at"])
        return deadline

    def validate(self, scope, key):
        row = self.db.execute("SELECT * FROM reflection_attempts WHERE request_key=?", (key,)).fetchone()
        if row["status"]!="admitted" or self.active!=key or self.core.active or self.core.store.queued():
            raise Rejected("invalidated")
        if key == self.idle_key:
            setting = self.core.continuous.current(scope)
            if (not setting or setting["mode"] != "local" or not self.idle_ready(scope)
                    or not row["admitted_at"] <= self.core.continuous.clock() < row["expires_at"]):
                raise Rejected("invalidated")
        plan,_ = self.plan(scope,{**dict(row),"selection":json.loads(row["selection"])})
        if plan["preview"] != row["preview"] or not plan["authorized"] or plan["used"] > plan["max_calls"]:
            raise Rejected("authorization_changed")
        return row,plan

    def end(self, key, status):
        with self.db:
            self.db.execute("UPDATE reflection_attempts SET status=? WHERE request_key=? AND status IN ('waiting_idle','admitted')",(status,key))

    def parse_result(self, raw, plan):
        return contract.result(raw,plan["field"],len(plan["evidence"]))

    def save_result(self, scope, row, plan, proposal):
        cid = None
        if proposal:
            suggestion, reason, numbers = proposal
            field, version = row["field_id"], row["persona_version"]
            refs = plan["evidence"]
            scope2, permission = self.persona.access(scope.character_id)
            current = self.persona.values(scope2, permission, version).get(field)
            if not current or suggestion != current[0]:
                cid = new_id()
                self.db.execute("""INSERT INTO evolution_candidates(id,owner_id,character_id,subject_actor_id,
                    base_persona_version,permission_version,visibility_scope,confidence,extractor,model,rules_version,
                    reason,signature,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (cid,*scope2,self.memory.identity.get(scope.character_id)["actor_id"],version,permission,VISIBILITY,
                     0.5,"persona_reflection",plan["model"],contract.RULES,reason,
                     digest([field,version,sorted(r["source_event_id"] for r in refs)]),self.core.continuous.clock()))
                self.db.execute("INSERT INTO evolution_candidate_changes VALUES (?,?,?,?,?,NULL)",(*scope2,cid,field,suggestion))
                self.db.executemany("INSERT INTO evolution_evidence VALUES (?,?,?,?,?,?,?,?,?)",
                    [(*scope2,cid,field,r["memory_id"],r["memory_version"],r["evidence_id"],r["source_event_id"],
                      self.memory.owner_actor()) for r in refs])
                self.db.executemany("INSERT INTO reflection_evidence_review VALUES (?,?,?,?,?,?)",
                    [(*scope2,cid,r["evidence_id"],n,n in numbers) for n,r in enumerate(refs,1)])
        status = "candidate" if cid else "no_candidate"
        self.db.execute("UPDATE reflection_attempts SET status=?,candidate_id=? WHERE request_key=?",
                        (status,cid,row["request_key"]))
        return status

    def text_receipt(self, scope, field, origin, value, evidence, recipient):
        try:
            binding, _, _ = self.binding(scope, text=True, ready=False)
        except Rejected:
            return None
        if not self.core.live.persona_enabled or recipient != self.core.effective_recipient:
            return None
        row = self.db.execute("""SELECT receipt FROM eligible_reflection_text WHERE
            (owner_id,character_id,field_id,origin_version,binding_hash,content_hash)=(?,?,?,?,?,?)""",
            (*scope[:2],field,origin,binding,digest([value,evidence,asdict(recipient)]))).fetchone()
        return row[0] if row else None

    def text_use(self, scope, method, req):
        actual, permission = self.persona.access(scope.character_id)
        field = req["field_id"]
        if method.endswith("_set") and req["allow"] is False:
            with self.db:
                self.db.execute("UPDATE reflection_text_grants SET enabled=0 WHERE owner_id=? AND character_id=? AND field_id=?",
                                (*actual,field))
            self.core.wake.set()
            return {"enabled":False}
        with self.db:
            if method.endswith("_set"):
                self.db.execute("BEGIN IMMEDIATE")
            version = self.persona.current(actual)
            val = self.persona.values(actual, permission, version).get(field)
            if not val:
                raise Rejected("origin_unapproved")
            value, origin = val
            cid = self.persona.version(actual, origin)["candidate_id"]
            if not cid or self.persona.candidate(actual,cid)["extractor"]!="persona_reflection":
                raise Rejected("origin_unapproved")
            binding,_,details = self.binding(scope, text=True)
            if not self.core.live.persona_enabled:
                raise Rejected("persona_category_unapproved")
            refs,_ = self.persona.live_evidence(actual,permission,self.memory.identity.get(scope.character_id)["actor_id"],cid)
            recipient = self.core.effective_recipient
            content_hash = digest([value,refs,asdict(recipient)])
            old = self.db.execute("""SELECT receipt,enabled FROM reflection_text_grants WHERE
                            (owner_id,character_id,field_id,origin_version)=(?,?,?,?)""",(*actual,field,origin)).fetchone()
            review = digest([*scope,version,field,origin,binding,content_hash,tuple(old) if old else None])
            if method.endswith("_review"):
                return {"review":review,"field":field,"origin_version":origin,"value":json.loads(value),
                        "enabled":bool(self.text_receipt(scope,field,origin,value,refs,recipient)),
                        "messages_url":details["messages_url"],"model":details["model"]}
            if req["allow"] is not True or req["review"]!=review:
                raise Rejected("authorization_changed")
            self.db.execute("INSERT OR REPLACE INTO reflection_text_grants VALUES (?,?,?,?,?,?,?,1)",
                            (*actual,field,origin,new_id(),binding,content_hash))
            return {"enabled":True}
