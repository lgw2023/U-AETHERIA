"""Owner-scoped discovery settings and the Core's background extraction lease."""
import asyncio
from dataclasses import asdict
import json
import os
import shutil

from . import batch_protocol, batch_memory, daily_memory, memory_extraction_v3 as v3
from . import assisted_claim, full_message_claim, memory_api
from .assisted_memory import AssistedMemory, hash_text
from .cognition import DAY, RULES, classify
from .schema_pipeline import MEMORY_INSTRUCTION, MEMORY_SCHEMA
from .identity import Rejected, Scope, new_id
from .memory import digest
from .reflection_contract import FIELDS
from .wire import FRAME, ProtocolError

COMMANDS = {
    "cognition_dialogue_review": (),
    "cognition_dialogue_authorize": ("review",),
    "cognition_evolution_review": ("limit", "categories"),
    "cognition_evolution_authorize": ("limit", "categories", "review"),
    "cognition_continuity_review": ("limit", "categories"),
    "cognition_continuity_authorize": ("limit", "categories", "review"),
    "cognition_resolve": ("operation", "candidate_id", "token", "choice"),
    "cognition_policy_review": ("limit", "categories"),
    "cognition_policy_authorize": ("limit", "categories", "review"),
    "cognition_batch_review": ("maximum","days"), "cognition_batch_authorize": ("maximum","days","review"),
    "cognition_depart": (), "cognition_status": (), "cognition_history": ("before",), "cognition_mode": ("mode", "revision"),
    "cognition_review": ("maximum", "days"), "cognition_authorize": ("maximum", "days", "review"),
    "cognition_api_review": ("maximum", "days"), "cognition_api_authorize": ("maximum", "days", "review"),
    "cognition_switch": ("next_conversation_id",),
    "cognition_daily_review": ("maximum", "days"), "cognition_daily_authorize": ("maximum", "days", "review"),
    "cognition_follow_review": ("maximum", "days"), "cognition_follow_authorize": ("maximum", "days", "review"),
    "cognition_revoke": ("revision",), "cognition_ignore": ("source_event_id",),
    "cognition_growth": ("field_id",), "cognition_dismiss": ("field_id", "signature"),
    "cognition_receipt": ("request_key",),
}
INTERVAL = 600_000


class ContinuousMemory(AssistedMemory):
    transport = "continuous"
    bridge_name = "Continuous"
    result_table = "continuous_results"
    attempt_table = "continuous_attempts"

    def __init__(self, core):
        super().__init__(core)
        from .evolution_worker import Worker
        self.batches = batch_memory.Scheduler(self)
        self.evolution = Worker(self)
        core.store.persona.clock = lambda: self.clock()
        self.epoch = new_id()
        self.api_review_epoch = self.epoch
        self.retired_review_revision = {}
        self.memory.dev_continuous = core.schema_v2 and os.getenv("AETHERIA_DEV_CONTINUOUS") == "1"
        self.clock = core.proactive.clock
        self.core.store.cognition_clock = self.clock

    @property
    def root(self):
        return self.core.config.state / "continuous-runtime"

    def recover(self):
        self.batches.recover()
        with self.db:
            self.db.execute("UPDATE continuous_attempts SET status='unknown' WHERE status='admitted'")
        if self.root.is_dir() and not self.root.is_symlink():
            for path in self.root.iterdir():
                if not path.is_symlink() and path.is_dir() and self.db.execute(
                        "SELECT 1 FROM continuous_attempts WHERE attempt_id=?", (path.name,)).fetchone():
                    shutil.rmtree(path)
        self.refresh_binding()

    def current(self, scope=None):
        row = self.db.execute("SELECT * FROM cognition_scopes WHERE mode!='closed'").fetchone()
        if row and (scope is None or self.scope_of(row)==scope):
            return row

    @staticmethod
    def scope_of(row):
        return Scope(*(row[k] for k in Scope._fields))

    def grant(self, setting):
        if setting:
            return self.db.execute("SELECT * FROM continuous_grants WHERE scope_id=? AND enabled=1",
                                   (setting["id"],)).fetchone()

    def revision(self, scope):
        # Include closed scopes so an old enable command cannot replay after disable.
        row = self.db.execute("SELECT id,mode,after_seq FROM cognition_scopes WHERE owner_id=? ORDER BY rowid DESC LIMIT 1",
                              (scope.owner_id,)).fetchone()
        grant = self.grant(self.current(scope))
        return digest([*scope, tuple(row) if row else None, grant["id"] if grant else None])

    def boundary(self):
        return self.db.execute("SELECT coalesce(max(seq),0) FROM conversation_history").fetchone()[0]

    def binding(self, scope, *, ready=True):
        _, budget, binding = self.core.generation_driver.binding(scope, require_ready=ready, purpose="continuous_memory")
        binding = {**binding, "discovery_rules": RULES}
        return digest(binding), budget, binding

    @staticmethod
    def follows(grant):
        return grant is not None and json.loads(grant["binding"]).get("follow_character") is True

    def unlimited(self, grant):
        # v27 requires a small positive max_calls. Zero expiry makes these
        # grants inert on older builds. Only the reviewed binding enables them.
        return (self.memory.dev_continuous and grant is not None and grant["expires_at"] == 0
                and self.follows(grant) and json.loads(grant["binding"]).get("dev_unlimited") is True)

    def expired(self, grant, now):
        return now >= grant["expires_at"] and not (self.unlimited(grant) or batch_memory.enabled(grant))

    def api_binding(self, configured=None, *, ready=True, follow=None, unlimited=False, daily=False, batch=False, limit=60, policy=None, policy_id=None, continuity=False, evolution=False):
        if self.core.schema_v2:
            setting = self.current()
            route = self.core.live
            if (not setting or not route or not self.core.gateway or not self.memory.typed
                    or route.public.get("role_schema") != v3.ROLE_SCHEMA
                    or route.public.get("thinking") != "enabled" or route.public.get("thinking_effort") != "low"):
                raise Rejected("memory_api_unavailable")
            # Reuse the approved Messages recipient, never its chat or manual extraction grant.
            _, _, binding = self.core.generation_driver.binding(
                self.scope_of(setting), purpose="continuous_memory", require_ready=ready)
            if (route.public["mode"] != "local_fixture"
                    and binding["messages_url"] != "https://api.deepseek.com/anthropic/v1/messages"):
                raise Rejected("memory_api_unavailable")
            binding.update(v3.controls(route.public["max_output_tokens"]), purpose=full_message_claim.PURPOSE,
                           credential_ref=binding["credential_target"]["credential_ref"])
            history_parent = None
            if follow is None:
                grant = self.grant(setting)
                follow = self.follows(grant)
                unlimited = self.unlimited(grant)
                batch = batch_memory.enabled(grant)
                if batch:
                    bound = json.loads(grant["binding"])
                    evolution = "evolution" in bound
                    history_parent = bound.get("history_parent")
                    continuity = bound.get("continuity") == "owner_history_v1"
                    limit, policy, policy_id = bound["batch_limit"], bound.get("policy"), bound.get("policy_id")
                daily = grant is not None and json.loads(grant["binding"]).get("daily_policy") == daily_memory.POLICY
            if daily:
                if not (self.core.natural_chat and route.memory_enabled and unlimited and follow):
                    raise Rejected("memory_category_unapproved")
                scope = self.scope_of(setting)
                binding.update(daily_policy=daily_memory.POLICY,
                               daily_recall=self.core.assisted.binding(scope, recall=True, ready=ready)[0],
                               daily_recipient=digest(asdict(self.core.effective_recipient)))
            if unlimited:
                if not self.memory.dev_continuous or not follow:
                    raise Rejected("source_ineligible")
                binding["dev_unlimited"] = True
            if follow:
                binding["follow_character"] = True
            if batch:
                if not (self.memory.category_policy and self.core.natural_chat and follow and not unlimited and not daily):
                    raise Rejected("source_ineligible")
                binding.update(batch_protocol.controls(binding["max_tokens"], limit))
                if policy is not None:
                    from .memory_policy import validate
                    validate(policy, limit)
                    from .batch_fidelity import controls
                    binding.update(policy=policy, policy_id=policy_id, **controls())
                    if continuity:
                        if not all(row["chat"] for row in policy.values()):
                            raise Rejected("memory_category_unapproved")
                        binding["continuity"] = "owner_history_v1"
                        if evolution:
                            from .evolution_contract import controls as evolution_controls
                            binding.update(evolution_controls())
                    if any(row["chat"] for row in policy.values()):
                        if not route.memory_enabled:
                            raise Rejected("memory_category_unapproved")
                        binding.update(chat_binding=self.core.assisted.binding(
                            self.scope_of(setting), recall=True, ready=ready)[0],
                            chat_recipient=digest(asdict(self.core.effective_recipient)))
                if evolution:
                    # One opt-in upgrade may keep the currently valid M2 history path.
                    # Never send pre-upgrade originals to the new background purpose.
                    old = self.grant(setting)
                    if old and not history_parent and old["starts_at"] <= self.clock() and not self.expired(old, self.clock()):
                        previous = json.loads(old["binding"])
                        comparable = {k: v for k, v in binding.items() if not k.startswith("evolution")}
                        comparable["policy_id"] = previous.get("policy_id")
                        if previous == comparable and digest(previous) == old["binding_hash"]:
                            history_parent = old["binding_hash"]
                    if history_parent:
                        binding.update(history_parent=history_parent)
                batch_protocol.transport(binding, batch_protocol.INSTRUCTION)
            else:
                v3.transport(binding, v3.INSTRUCTION)
            return digest(binding), binding
        if follow:
            raise Rejected("source_ineligible")
        if configured is None:
            configured = memory_api.binding(self.core.config.state)
        binding = {**configured, "discovery_rules": MEMORY_SCHEMA if self.core.schema else full_message_claim.RULES}
        key = memory_api.key_for(binding).encode()
        binding["credential_tag"] = self.core.generation_driver.credential_tag(key)
        return digest(binding), binding

    @staticmethod
    def api_grant(grant):
        return grant is not None and json.loads(grant["binding"]).get("purpose") == full_message_claim.PURPOSE

    def invalidate_api_reviews(self):
        self.api_review_epoch = new_id()
        self.retired_review_revision.clear()

    def revoke_service(self):
        self.evolution.cancel()
        from .evolution_ledger import retire_invalid
        with self.db:
            self.db.execute("UPDATE continuous_grants SET enabled=0 WHERE enabled=1")
            if self.core.natural_chat:
                retire_invalid(self.db, self.clock())
        self.invalidate_api_reviews()

    def refresh_binding(self):
        setting = self.current()
        grant = self.grant(setting)
        if grant:
            if self.expired(grant, self.clock()):
                self.revoke_service()
                return
            if json.loads(grant["binding"]).get("purpose") == full_message_claim.LEGACY_PURPOSE:
                # A local-model review never consented to a network recipient.
                self.revoke_service()
                return
            try:
                identity = (self.api_binding(ready=False)[0] if self.api_grant(grant) else
                            self.binding(self.scope_of(setting),ready=False)[0])
            except Rejected:
                identity = None
            if identity != grant["binding_hash"]:
                if identity is None or not self.api_grant(grant):
                    self.revoke_service()
                    return
                # A preview for this exact replacement route can straddle the
                # scheduler retiring the old grant. Keep just this transition,
                # without moving any source or granting the new route.
                scope = self.scope_of(setting)
                with self.db:
                    self.db.execute("BEGIN IMMEDIATE")
                    before = self.revision(scope)
                    changed = self.db.execute("UPDATE continuous_grants SET enabled=0 WHERE id=? AND enabled=1",
                                              (grant["id"],)).rowcount
                    after = self.revision(scope)
                if changed:
                    self.retired_review_revision = {(after, identity): before}

    def usage(self, scope):
        return self.db.execute("""SELECT count(*),count(a.sent_at) FROM cognition_scopes s
            JOIN continuous_grants g ON g.scope_id=s.id JOIN continuous_attempts a ON a.grant_id=g.id
            WHERE s.owner_id=? AND s.character_id=?""", scope[:2]).fetchone()

    def change_mode(self, scope, setting, mode):
        if mode not in ("local", "paused", "closed"):
            raise Rejected("invalid_request")
        if (setting["mode"] if setting else "closed") == mode:
            return
        self.core.reflection.retire_idle()
        if setting:
            self.db.execute("UPDATE cognition_scopes SET mode=?,after_seq=? WHERE id=?",
                            (mode,self.boundary(),setting["id"]))
        elif mode=="local":
            active, stamp, _ = self.core.proactive.target(scope)
            if not active:
                raise Rejected("archived")
            self.db.execute("UPDATE cognition_scopes SET mode='closed' WHERE mode!='closed'")
            self.db.execute("INSERT INTO cognition_scopes VALUES (?,?,?,?,?,?,?,'local',?,?,?)",
                            (new_id(),*scope,*stamp,self.boundary(),self.clock(),self.memory.owner_actor()))
        else:
            raise Rejected("stale_binding")
        self.invalidate_api_reviews()

    def review(self, scope, setting, maximum, days, *, api=False, follow=False, daily=False, batch=False, policy=None, continuity=False, evolution=False):
        if not setting or setting["mode"]!="local":
            raise Rejected("stale_binding")
        used, sent = self.usage(scope)
        unlimited = not batch and api and follow and self.memory.dev_continuous and maximum is None and days is None
        if daily and not unlimited:
            raise Rejected("invalid_request")
        if not batch and not unlimited and (type(maximum) is not int or not max(1,used)<=maximum<=8
                              or type(days) is not int or not 1<=days<=7):
            raise Rejected("invalid_request")
        revision = self.revision(scope)
        if api:
            if batch and (days is not None or maximum is not None and (type(maximum) is not int or not 1 <= maximum <= 600)):
                raise Rejected("invalid_request")
            identity, binding = self.api_binding(follow=follow, unlimited=unlimited, daily=daily, batch=batch,
                limit=maximum if maximum is not None else 60, policy=policy,
                continuity=continuity, evolution=evolution, policy_id=digest([self.api_review_epoch, revision, policy]) if policy else None)
            if evolution:
                # Preserve the current M4 grant only for an identical recipient,
                # policy, model and purpose. A new purpose has a separate cutoff.
                grant = self.grant(setting)
                if grant and grant["starts_at"] <= self.clock() and not self.expired(grant, self.clock()):
                    old = json.loads(grant["binding"])
                    comparable = dict(binding, policy_id=old.get("policy_id"))
                    if old.get("history_parent"):
                        comparable["history_parent"] = old["history_parent"]
                    if old == comparable and digest(old) == grant["binding_hash"]:
                        identity, binding = grant["binding_hash"], old
            rules = binding["discovery_rules"]
            instruction = (batch_protocol.INSTRUCTION if batch else v3.INSTRUCTION if rules == v3.SCHEMA else
                           MEMORY_INSTRUCTION if self.core.schema else full_message_claim.INSTRUCTION)
            grant = self.grant(setting)
            now = self.clock()
            renewing = (grant is not None and grant["starts_at"] <= now and not self.expired(grant, now)
                        and grant["binding_hash"] == identity)
            carry = False
            if unlimited and not batch and grant and grant["starts_at"] <= now and not self.expired(grant, now):
                previous = json.loads(grant["binding"])
                carry = (grant["binding_hash"] == digest(previous)
                         and {**previous, "dev_unlimited": True} == binding)
            revision = [self.api_review_epoch, self.retired_review_revision.get((revision, identity), revision),
                        renewing]
            if unlimited:
                revision.append(carry)
        else:
            if self.core.schema:
                # A narrow, topic-filtered legacy grant cannot cover a whole message.
                raise Rejected("source_ineligible")
            identity, _, binding = self.binding(scope)
            rules, instruction = RULES, assisted_claim.INSTRUCTION
        if evolution:
            from . import chapters
            cut = chapters.reviewed_cut(self.db, scope, identity) if renewing else None
            revision = [revision, chapters.approval(identity), cut]
        review = digest([revision, *scope, identity, used, maximum, days, rules, instruction])
        if api:
            visible = {key:binding[key] for key in (
                "purpose", "provider", "model", "messages_url", "credential_ref", "max_tokens")}
        else:
            visible = {key:value for key,value in binding.items() if key != "credential_tag"}
        if self.core.schema:
            visible["discovery_rules"] = rules
            visible["instruction"] = instruction
            if batch:
                visible.update(batch_protocol.controls(binding["max_tokens"], binding["batch_limit"]))
                visible.update(policy=policy, keep_pending=False)
                if policy:
                    from .batch_fidelity import controls
                    visible.update(controls())
                    if continuity:
                        visible["continuity"] = binding["continuity"]
                        if evolution:
                            from .evolution_contract import controls as evolution_controls, REFLECTION
                            visible.update(evolution_controls(), evolution_instruction="\n".join((REFLECTION, chapters.CHOICE, chapters.RESONANCE, chapters.DECIDE)),
                                           chapters=chapters.SCHEMA, chapter_instruction=chapters.INSTRUCTION,
                                           chapter_approval=chapters.approval(identity),
                                           chapter_thinking=chapters.THINKING, chapter_after=cut,
                                           preserve_history=bool(binding.get("history_parent")))
            if rules == v3.SCHEMA:
                visible.update(v3.controls(binding["max_tokens"]))
        if follow:
            visible["follow_character"] = True
        if daily:
            visible["daily_policy"] = daily_memory.POLICY
        if unlimited:
            visible.update(unlimited=True, keep_pending=carry)
        return dict(review=review, used=used, sent=sent, maximum=maximum, days=days, **visible), identity, binding

    def full_message_api_status(self, grant, used, now, configured):
        # Only expose recipient fields from official discovery routes. The binding
        # also contains private credential identity used for the pre-send check.
        def recipient(binding):
            return {key: binding[key] for key in ("provider", "model", "messages_url")}

        result = dict(state="not_authorized", configured_recipient=recipient(configured) if configured else None,
                      authorized_recipient=None)
        if not grant:
            return result
        bound = json.loads(grant["binding"])
        if self.expired(grant, now):
            result["state"] = "expired"
        elif now < grant["starts_at"]:
            result["state"] = "unavailable"
        elif bound.get("purpose") == "continuous_memory":
            result["state"] = "legacy_only"
        elif bound.get("purpose") == full_message_claim.PURPOSE:
            if not configured:
                result["state"] = "unavailable"
            else:
                identity, _ = self.api_binding(configured, ready=False)
                if identity != grant["binding_hash"] or identity != digest(bound):
                    result["state"] = "binding_changed"
                else:
                    if batch_memory.enabled(grant):
                        usage = self.batches.summary(grant)
                        result.update(state="authorized" if usage["used"] < usage["limit"] else "exhausted", batch=usage)
                    elif self.unlimited(grant):
                        result.update(state="authorized", unlimited=True)
                    else:
                        result["state"] = "exhausted" if used >= grant["max_calls"] else "authorized"
                    result["authorized_recipient"] = recipient(bound)
                    if self.follows(grant):
                        result["follow_character"] = True
                    if bound.get("daily_policy") == daily_memory.POLICY:
                        result["daily_policy"] = daily_memory.POLICY
        return result

    def status(self, scope, before=None):
        rows = self.db.execute("""
            SELECT o.rowid AS cursor,o.source_event_id,o.kind,o.topic,o.status,o.expires_at,s.permission_version,x.history_seq AS seq,
                   a.request_key,a.attempt_id,a.sent_at,r.candidate_id,c.status AS review_status,
                   CASE WHEN s.mode!='closed' AND s.permission_version=p.permission_version AND v.state='active'
                       AND v.context_generation=s.context_generation AND q.withdrawn_at IS NULL
                       AND NOT EXISTS(SELECT 1 FROM memory_suppressed_turns t WHERE t.operation=x.operation)
                       THEN h.content END AS text
            FROM cognition_scopes s JOIN cognition_opportunities o ON o.scope_id=s.id
            JOIN experience_sources x USING(source_event_id) JOIN conversation_history h ON h.seq=x.history_seq
            JOIN conversation_turns q ON q.operation=x.operation JOIN characters p ON p.id=s.character_id
            JOIN conversations v ON v.id=s.conversation_id LEFT JOIN continuous_attempts a USING(source_event_id)
            LEFT JOIN continuous_results r USING(attempt_id) LEFT JOIN memory_candidates c ON c.id=r.candidate_id
            WHERE (s.owner_id,s.character_id,s.conversation_id)=(?,?,?)
            AND o.rowid<? ORDER BY o.rowid DESC LIMIT 33""", (*scope,before if before is not None else 2**63-1)).fetchall()
        # IPC also carries full original text. Bound the encoded page for astral
        # characters, whose escaped representation can use twelve bytes each.
        items = []
        remaining = FRAME - 4096
        for record in rows[:32]:
            item = dict(record)
            # v22 metrics have a closed enum. Derive V3 outcomes directly
            # from the committed result and immutable typed proposal.
            if item["attempt_id"] and self.memory.typed:
                result = self.db.execute("""SELECT CASE WHEN r.candidate_id IS NULL THEN 'none'
                        ELSE coalesce(d.kind,'fact') END
                    FROM continuous_results r LEFT JOIN memory_candidate_details d
                    ON d.candidate_id=r.candidate_id AND d.candidate_version=1
                    WHERE r.attempt_id=? AND r.rules_version=?""", (item["attempt_id"], v3.SCHEMA)).fetchone()
                if result:
                    item["model_kind"] = result[0]
                elif item["status"] == "invalid_output":
                    item["model_kind"] = "invalid"
            cost = len(json.dumps(item, ensure_ascii=True)) + 1
            if cost > remaining:
                break
            remaining -= cost
            items.append(item)
        next_cursor = items[-1]["cursor"] if items and len(items) < len(rows) else None
        last = self.db.execute("SELECT max(last_at) FROM (SELECT max(admitted_at) AS last_at FROM continuous_attempts UNION ALL SELECT max(sent_at) FROM continuous_attempts)").fetchone()[0]
        try:
            configured = self.api_binding(ready=False)[1] if self.core.schema_v2 else memory_api.binding(self.core.config.state)
            model_error = None
        except Rejected as exc:
            configured, model_error = None, str(exc)
        state = self.status_metadata(scope, configured)
        if self.core.schema_v2:
            state["cognition_follow"] = 1
            state["batch_available"] = bool(self.core.natural_chat and self.memory.category_policy)
            if self.memory.dev_continuous:
                state["dev_continuous"] = True
                state["daily_available"] = bool(self.core.natural_chat and self.core.live.memory_enabled)
                state["queued"] = self.db.execute("""SELECT count(*) FROM cognition_opportunities o
                    JOIN cognition_scopes s ON o.scope_id=s.id WHERE (s.owner_id,s.character_id,s.conversation_id)=(?,?,?)
                    AND s.mode='local' AND o.status='pending' AND o.expires_at>?""", (*scope,self.clock())).fetchone()[0]
        grant = self.grant(self.current(scope))
        if batch_memory.enabled(grant):
            state["batch"] = self.batches.summary(grant)
            if json.loads(grant["binding"]).get("continuity") == "owner_history_v1":
                state["batch"]["continuity"] = "owner_history_v1"
                from .care import read
                if read(self.db, scope, "dialogue").get("binding") == grant["binding_hash"]:
                    state["batch"]["dialogue"] = "paired_history_v2"
                bound = json.loads(grant["binding"])
                if "evolution" in bound:
                    from . import chapters
                    if chapters.consent(self.db, scope, grant["binding_hash"]):
                        state["batch"]["chapters"] = chapters.SCHEMA
                    state["batch"].update(evolution=bound["evolution"], paused=self.core.store.persona.paused(scope[:2]))
        return dict(state, memory_api_service=1, revision=self.revision(scope),
                    memory_api=configured["model"] if configured else None, memory_api_error=model_error,
                    items=items, next_cursor=next_cursor, next_at=last+INTERVAL if last is not None else self.clock())

    def status_metadata(self, scope, configured):
        if self.core.schema_v2:
            try:
                configured = self.api_binding(ready=False)[1] if self.current(scope) else None
            except Rejected:
                configured = None
        now = self.clock()
        setting = self.current(scope)
        grant = self.grant(setting)
        used, sent = self.usage(scope)
        pending = self.db.execute("""SELECT count(*) FROM memory_candidates WHERE owner_id=?
            AND character_id=? AND permission_version=? AND status='pending'""",
            (*scope[:2], self.memory.access(scope.character_id)[1])).fetchone()[0]
        unlimited = self.unlimited(grant)
        return dict(mode=setting["mode"] if setting else "closed",
                    full_message_api=self.full_message_api_status(grant, used, now, configured),
                    grant_purpose=json.loads(grant["binding"]).get("purpose") if grant else None,
                    used=used, sent=sent, maximum=None if unlimited else (grant["max_calls"] if grant else 0),
                    expires_at=grant["expires_at"] if grant and not unlimited else None, pending=pending)

    def growth(self, scope, setting, field):
        if not isinstance(field,str) or field not in FIELDS:
            raise Rejected("invalid_request")
        persona = self.core.store.persona
        if not setting or setting["mode"]!="local" or persona.paused(scope[:2]) or persona.writable(scope[:2],field)["locked"]:
            return {"items":[]}
        # Select exact reviewed versions in the authorized conversation and generation.
        rows = self.db.execute("""
            SELECT l.memory_id,l.version AS memory_version,l.evidence_id FROM role_observations o
            JOIN memory_source_links l USING(evidence_id) JOIN memory_evidence e ON e.id=l.evidence_id
            JOIN experience_sources x USING(source_event_id) JOIN conversation_turns q USING(operation)
            JOIN memory_items i ON i.id=l.memory_id JOIN memory_versions v ON (v.memory_id,v.version)=(l.memory_id,l.version)
            WHERE (l.owner_id,l.character_id,x.conversation_id)=(?,?,?) AND q.context_generation=?
            AND i.topic GLOB ? AND v.status='active' AND e.permission_version=?
            AND NOT EXISTS(SELECT 1 FROM evolution_evidence z WHERE z.source_event_id=x.source_event_id AND z.field_id=?)
            ORDER BY l.rowid DESC LIMIT 32""", (*scope,setting["context_generation"],"observation."+field+".*",
                                                 setting["permission_version"],field))
        items = []
        for ref in rows:
            try:
                item = self.core.reflection.evidence_row(scope,field,setting["permission_version"],dict(ref))
            except Rejected:
                continue
            if all(item["turn_id"]!=r["turn_id"] and item["memory_id"]!=r["memory_id"] for r in items):
                items.append(item)
            if len(items)==4:
                break
        if len(items)<2:
            return {"items":[]}
        signature = self.growth_signature(scope,field,persona.current(scope[:2]),items)
        if self.db.execute("""SELECT 1 FROM growth_dismissals WHERE signature=?
                           UNION ALL SELECT 1 FROM growth_reviews WHERE signature=?""", (signature,signature)).fetchone():
            return {"items":[]}
        return dict(items=items, signature=signature)

    @staticmethod
    def growth_signature(scope, field, version, evidence):
        return digest([*scope,field,version,sorted((r["memory_id"],r["memory_version"],r["evidence_id"]) for r in evidence)])

    def record_reflection(self, scope, plan, attempt):
        if self.current(scope):
            signature = self.growth_signature(scope,plan["field"],plan["persona_version"],plan["evidence"])
            self.db.execute("INSERT OR IGNORE INTO growth_reviews VALUES (?,?)",(signature,attempt))

    def authorize_follow(self, setting, plan, identity, binding, now):
        # Retain only still-pending work of the very same approved recipient
        # and scope. Do not rewrite previous attempts or re-enqueue history.
        old = self.grant(setting) if plan["keep_pending"] else None
        key = new_id()
        boundary = old["after_seq"] if old else self.boundary()
        self.db.execute("INSERT INTO continuous_grants VALUES (?,?,?,?,1,?,0,?,0)",
                        (key, setting["id"], identity, json.dumps(binding), now, boundary))
        if old:
            if self.expired(old, now) or now < old["starts_at"]:
                raise Rejected("authorization_changed")
            self.db.execute("""UPDATE cognition_opportunities SET grant_id=?
                WHERE scope_id=? AND grant_id=? AND status='pending' AND expires_at>?""",
                (key, setting["id"], old["id"], now))
        self.db.execute("UPDATE continuous_grants SET enabled=0 WHERE scope_id=? AND enabled=1", (setting["id"],))
        self.db.execute("UPDATE continuous_grants SET enabled=1 WHERE id=?", (key,))

    def switch(self, scope, target):
        """Only reviewed batch consent carries work across same-character switches."""
        setting = self.current(scope)
        if not setting:
            return
        grant = self.grant(setting)
        follow = False
        if (target and self.core.schema_v2 and self.follows(grant) and self.api_grant(grant)
                and grant["starts_at"] <= self.clock() and not self.expired(grant, self.clock())):
            try:
                identity, binding = self.api_binding(ready=False)
                follow = (grant["binding_hash"] == identity and json.loads(grant["binding"]) == binding
                          and self.memory.access(scope.character_id) == (scope[:2], setting["permission_version"]))
            except Rejected:
                pass
        if not target and batch_memory.enabled(grant):
            # Window departure is not a withdrawal of follow-character consent.
            return
        if not follow:
            self.change_mode(scope, setting, "closed")
            return
        # change_mode retires the previous grant, pending work and admitted
        # attempts in the same transaction. Usage is counted across scopes.
        moving = self.batches.moving(grant)
        self.change_mode(target, None, "local")
        new = self.current(target)
        if setting["mode"] == "paused":
            self.change_mode(target, new, "paused")
        self.db.execute("INSERT INTO continuous_grants VALUES (?,?,?,?,?,?,?,?,1)",
                        (new_id(), new["id"], identity, grant["binding"], grant["max_calls"],
                         grant["starts_at"], grant["expires_at"], new["after_seq"]))
        self.batches.move(moving, self.grant(new))
        self.evolution.follow(scope, target, self.grant(new))
        engine = self.core.hybrid_recall
        if engine and binding.get("continuity"):
            asyncio.get_running_loop().call_soon(engine.episodes.idle, self.core, target)

    def command(self, scope, method, req, valid_id):
        if (not scope.conversation_id or req.get("owner_id")!=scope.owner_id
                or req.keys()-{"method","id"}!={"owner_id","character_id","conversation_id",*COMMANDS[method]}):
            raise Rejected("stale_binding")
        if method in ("cognition_depart", "cognition_switch"):
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                target = None
                if method == "cognition_switch":
                    cid = req["next_conversation_id"]
                    if not valid_id(cid) or cid == scope.conversation_id:
                        raise Rejected("invalid_request")
                    target = self.core.store.conversations.scope(scope.character_id, cid)
                self.switch(scope, target)
            return {}
        self.memory.access(scope.character_id)
        if self.core.store.conversations.get(scope)["state"]!="active":
            raise Rejected("archived")
        with self.db:
            self.db.execute("BEGIN" if method in ("cognition_status", "cognition_history") else "BEGIN IMMEDIATE")
            setting = self.current(scope)
            if "revision" in req and req["revision"]!=self.revision(scope):
                raise Rejected("version_conflict")
            if method in ("cognition_dialogue_review", "cognition_dialogue_authorize"):
                from .care import write
                grant = self.grant(setting)
                if (not grant or setting["mode"] != "local" or self.expired(grant, self.clock())
                        or grant["starts_at"] > self.clock() or self.api_binding()[0] != grant["binding_hash"]
                        or json.loads(grant["binding"]).get("continuity") != "owner_history_v1"):
                    raise Rejected("stale_binding")
                plan = dict(purpose="paired_history_v2", binding=grant["binding_hash"],
                            permission=setting["permission_version"], through=self.boundary())
                review = digest([scope, plan, self.api_review_epoch])
                if method.endswith("_review"):
                    return dict(plan, review=review)
                if review != req["review"]:
                    raise Rejected("authorization_changed")
                write(self.db, scope, "dialogue", **plan)
                self.invalidate_api_reviews()
                return plan
            if method == "cognition_resolve":
                from .batch_receipts import resolve
                return resolve(self, scope, req, valid_id)
            if method=="cognition_history":
                before=req["before"]
                if type(before) is not int or not 1<=before<2**63:
                    raise Rejected("invalid_cursor")
                return self.status(scope,before)
            if method=="cognition_mode":
                self.change_mode(scope,setting,req["mode"])
            elif method=="cognition_revoke":
                if setting:
                    if self.memory.category_policy:
                        from .memory_policy import narrow
                        narrow(self.db, scope[:2], None)
                    self.db.execute("UPDATE continuous_grants SET enabled=0 WHERE scope_id=? AND enabled=1",(setting["id"],))
                    self.invalidate_api_reviews()
            elif method=="cognition_ignore":
                if not setting or not valid_id(req["source_event_id"]):
                    raise Rejected("invalid_request")
                self.db.execute("""UPDATE memory_inbox SET state='ignored' WHERE scope_id=? AND source_event_id=?
                                   AND state IN ('pending','running')""",(setting["id"],req["source_event_id"]))
                self.db.execute("UPDATE cognition_opportunities SET status='ignored' WHERE scope_id=? AND source_event_id=? AND status='pending'",
                                (setting["id"],req["source_event_id"]))
                self.db.execute("""UPDATE continuous_attempts SET status='ignored' WHERE status='admitted' AND
                                source_event_id IN (SELECT source_event_id FROM cognition_opportunities WHERE scope_id=? AND source_event_id=?)""",
                                (setting["id"],req["source_event_id"]))
            elif method=="cognition_receipt":
                row = self.db.execute("""SELECT a.* FROM continuous_attempts a JOIN continuous_grants g ON g.id=a.grant_id
                    JOIN cognition_scopes s ON s.id=g.scope_id WHERE (s.owner_id,s.character_id,s.conversation_id)=(?,?,?)
                    AND a.request_key=?""", (*scope,req["request_key"])).fetchone()
                if not row:
                    raise Rejected("not_found")
                return {k:row[k] for k in ("request_key","attempt_id","status","sent_at")}
            elif method in ("cognition_growth","cognition_dismiss"):
                plan = self.growth(scope,setting,req["field_id"])
                if method=="cognition_growth":
                    return plan
                if not plan["items"] or plan["signature"]!=req["signature"]:
                    raise Rejected("version_conflict")
                self.db.execute("INSERT INTO growth_dismissals VALUES (?,?,?)",(setting["id"],plan["signature"],self.clock()))
            elif method in ("cognition_evolution_review", "cognition_evolution_authorize",
                            "cognition_continuity_review", "cognition_continuity_authorize",
                            "cognition_policy_review", "cognition_policy_authorize", "cognition_batch_review", "cognition_batch_authorize", "cognition_authorize", "cognition_review", "cognition_api_review", "cognition_api_authorize",
                            "cognition_follow_review", "cognition_follow_authorize",
                            "cognition_daily_review", "cognition_daily_authorize"):
                daily = method.startswith("cognition_daily_")
                policy = None
                evolution = method.startswith("cognition_evolution_")
                continuity = evolution or method.startswith("cognition_continuity_")
                if continuity or method.startswith("cognition_policy_"):
                    from .memory_policy import validate
                    policy = req["categories"]
                    validate(policy, req["limit"])
                batch = bool(policy) or method.startswith("cognition_batch_")
                follow = batch or daily or method.startswith("cognition_follow_")
                plan, identity, binding = self.review(scope, setting, req["limit"] if policy else req["maximum"],
                    None if policy else req["days"], api=follow or method.startswith("cognition_api_"),
                    follow=follow, daily=daily, batch=batch, policy=policy, continuity=continuity, evolution=evolution)
                if method.endswith("_review"):
                    return plan
                if req["review"]!=plan["review"]:
                    raise Rejected("authorization_changed")
                now = self.clock()
                if self.memory.category_policy:
                    from .memory_policy import narrow
                    narrow(self.db, scope[:2], policy)
                if batch or plan.get("unlimited"):
                    current = self.grant(setting)
                    if not (evolution and current and current["binding_hash"] == identity):
                        self.authorize_follow(setting, plan, identity, binding, now)
                    if evolution:
                        from . import care, chapters
                        if not chapters.consent(self.db, scope, identity):
                            cut = plan["chapter_after"]
                            care.write(self.db, scope, "chapters", approval=plan["chapter_approval"],
                                       after=self.boundary() if cut is None else cut)
                else:
                    self.db.execute("UPDATE continuous_grants SET enabled=0 WHERE scope_id=? AND enabled=1",(setting["id"],))
                    self.db.execute("INSERT INTO continuous_grants VALUES (?,?,?,?,?,?,?,?,1)",
                                    (new_id(),setting["id"],identity,json.dumps(binding),req["maximum"],now,
                                     now+req["days"]*DAY,self.boundary()))
                self.invalidate_api_reviews()
            return self.status(scope)

    def available(self, scope, now, *, reflecting=False):
        policy = self.core.proactive
        p = policy.presence
        settings = policy.settings(scope)
        return (p and p.scope==scope and p.cognition_idle and policy.monotonic()<p.lease_until
                and not policy.quiet(settings,policy.calendar(now)) and (settings["paused_until"] or 0)<=now
                and not policy.context.gate(scope) and not policy.open_event()
                and not self.core.active and not self.core.store.queued() and not self.core.assisted.active
                and (reflecting or not self.core.reflection.active)
                and not (self.core.generation_driver.task and not self.core.generation_driver.task.done()))

    def tick(self):
        self.core.reflection.tick_idle()
        setting = self.current()
        if not setting:
            return
        self.refresh_binding()
        now = self.clock()
        with self.db:
            self.db.execute("UPDATE cognition_opportunities SET status='expired' WHERE status='pending' AND expires_at<=?",(now,))
        grant = self.grant(setting)
        scope = self.scope_of(setting)
        if batch_memory.enabled(grant):
            self.batches.tick(setting, grant, now)
            return
        if (self.active or setting["mode"]!="local" or not grant or not self.available(scope,now)
                or now < grant["starts_at"] or self.expired(grant, now)):
            return
        if json.loads(grant["binding"]).get("purpose") == full_message_claim.LEGACY_PURPOSE:
            return
        try:
            if self.api_grant(grant):
                self.api_binding()
            else:
                self.binding(scope)
        except Rejected:
            return
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            last = self.db.execute("SELECT max(last_at) FROM (SELECT max(admitted_at) AS last_at FROM continuous_attempts UNION ALL SELECT max(sent_at) FROM continuous_attempts)").fetchone()[0]
            if ((last is not None and now-last<INTERVAL)
                    or (not self.unlimited(grant) and self.usage(scope)[0]>=grant["max_calls"])):
                return
            row = self.db.execute("""SELECT * FROM cognition_opportunities WHERE scope_id=? AND status='pending'
                AND grant_id=? AND created_at<=? ORDER BY created_at,rowid LIMIT 1""",(setting["id"],grant["id"],now)).fetchone()
            if not row:
                return
            try:
                plan = self.plan_for(scope,setting,grant,row)
            except Rejected as exc:
                self.db.execute("UPDATE cognition_opportunities SET status=? WHERE source_event_id=?",(str(exc),row["source_event_id"]))
                return
            key = new_id()
            self.db.execute("INSERT INTO continuous_attempts VALUES (?,?,?,?,?,?,'admitted',?,NULL)",
                            (key,new_id(),grant["id"],row["source_event_id"],hash_text(plan["instruction"]+"\0"+plan["text"]),self.epoch,now))
            self.db.execute("UPDATE cognition_opportunities SET status='admitted' WHERE source_event_id=?",(row["source_event_id"],))
        self.active = key
        self.task = asyncio.create_task(self.run_api(scope, key) if self.api_grant(grant) else self.run(scope, key))

    def plan_for(self, scope, setting, grant, opp):
        now = self.clock()
        if (not setting or setting["mode"]!="local" or not grant or grant["id"]!=opp["grant_id"]
                or now < grant["starts_at"] or self.expired(grant, now) or not opp["created_at"]<=now<opp["expires_at"]
                or not self.available(scope,now)):
            raise Rejected("invalidated")
        api = self.api_grant(grant)
        if api:
            identity, binding = self.api_binding()
        else:
            identity, _, binding = self.binding(scope)
        raw, stamp, _ = self.source(scope,opp["source_event_id"])
        text = raw["content"]
        if (identity!=grant["binding_hash"] or stamp!=tuple(setting[k] for k in ("permission_version","conversation_version","context_generation"))
                or raw["history_seq"]<=max(setting["after_seq"],grant["after_seq"]) or hash_text(text)!=opp["source_hash"]
                or self.db.execute("SELECT 1 FROM extraction_attempts WHERE source_event_id=? AND (status='admitted' OR sent_at IS NOT NULL)",
                                   (opp["source_event_id"],)).fetchone()):
            raise Rejected("source_ineligible")
        if self.core.schema:
            rules = v3.SCHEMA if self.core.schema_v2 else MEMORY_SCHEMA
            if (not api or opp["kind"] != "full_message" or opp["rules"] != rules
                    or binding.get("discovery_rules") != rules or json.loads(grant["binding"]) != binding
                    or not full_message_claim.structured_source(text)):
                raise Rejected("source_ineligible")
            return dict(text=text, instruction=v3.INSTRUCTION if rules == v3.SCHEMA else MEMORY_INSTRUCTION,
                        discovery_rules=rules, model=binding["model"], binding=binding)
        if api:
            if (opp["kind"] != "full_message" or opp["rules"] != full_message_claim.RULES
                    or not full_message_claim.discovery_input(text)):
                raise Rejected("source_ineligible")
            return dict(text=text, instruction=full_message_claim.INSTRUCTION, model=binding["model"], binding=binding)
        if (opp["rules"] != RULES or opp["kind"] != "owner_fact" or classify(text) != ("owner_fact", opp["topic"])
                or self.memory.topic_suppressed(scope[:2], self.memory.owner_actor(), opp["topic"])):
            raise Rejected("source_ineligible")
        return dict(text=text, topic=opp["topic"], instruction=assisted_claim.INSTRUCTION, model=binding["model"])

    def mark_api_send(self, scope, key):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row, _ = self.validate(scope, key)
            if row["sent_at"] is not None:
                raise Rejected("already_sent")
            self.db.execute("UPDATE continuous_attempts SET sent_at=? WHERE request_key=?", (self.clock(), key))

    async def run_api(self, scope, key):
        outcome = "unknown"
        inference = None
        try:
            row, plan = self.validate(scope, key)
            gateway = self.core.gateway
            if plan.get("discovery_rules") == v3.SCHEMA and not gateway:
                raise Rejected("authorization_changed")
            if gateway:
                guard = self.send_guard(scope, key, row, plan, plan["binding"])
                if plan.get("discovery_rules") == v3.SCHEMA:
                    inference = asyncio.create_task(gateway.messages(
                        row["attempt_id"], plan["binding"], plan["instruction"], plan["text"], guard))
                else:
                    inference = asyncio.create_task(gateway.run(row["attempt_id"], lambda: memory_api.infer(
                        plan["binding"], plan["instruction"], plan["text"], guard)))
            else:
                inference = asyncio.create_task(memory_api.infer(
                    plan["binding"], plan["instruction"], plan["text"],
                    lambda: self.mark_api_send(scope, key)))
            while not inference.done():
                await asyncio.wait({inference}, timeout=0.2)
                self.validate(scope, key)
            output = inference.result()
            if gateway:
                self.core.check_text_database()
                self.core.check_text_credential()
            if plan.get("discovery_rules") == v3.SCHEMA:
                with self.db:
                    self.db.execute("BEGIN IMMEDIATE")
                    row, plan = self.validate(scope, key)
                    if row["sent_at"] is None:
                        raise Rejected("unknown")
                    proposal = super().parse_result(output, plan)
                    if isinstance(proposal, tuple) and self.memory.topic_suppressed(
                            scope[:2], self.memory.owner_actor(), proposal[0].topic):
                        proposal = None
                    outcome = self.save_result(scope, row, plan, proposal)
                    if outcome == "candidate" and plan["binding"].get("daily_policy") == daily_memory.POLICY:
                        daily_memory.consider(self, scope, row, plan, output)
                return
            try:
                obj = json.loads(output)
                kind = obj.get("kind") if isinstance(obj, dict) else None
            except (ValueError, RecursionError, TypeError):
                kind = None
            if kind not in ("fact", "no_candidate"):
                kind = "invalid"
            with self.db:
                row, _ = self.validate(scope, key)
                self.db.execute("INSERT INTO local_discovery_metrics(attempt_id,model_kind) VALUES (?,?)",
                                (row["attempt_id"], kind))
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                row, plan = self.validate(scope, key)
                if row["sent_at"] is None:
                    raise Rejected("unknown")
                if self.core.schema:
                    fact = full_message_claim.structured_result(output, plan["text"])
                else:
                    fact = full_message_claim.parse_result(output, plan["text"])
                if fact and self.memory.topic_suppressed(scope[:2], self.memory.owner_actor(), fact.claim.topic):
                    fact = None
                if fact:
                    self.db.execute("UPDATE local_discovery_metrics SET core_validated=1 WHERE attempt_id=?",
                                    (row["attempt_id"],))
                outcome = self.save_result(scope, row, plan, (fact.claim, fact.qualifiers) if fact else None,
                                           local_span=fact, rules=plan["binding"]["discovery_rules"])
        except Rejected as exc:
            outcome = str(exc)
        except (OSError, TimeoutError, ProtocolError):
            outcome = "memory_api_unavailable"
        finally:
            if inference:
                inference.cancel()
                await asyncio.gather(inference, return_exceptions=True)
            self.end(key, outcome)
            self.active = None

    def parse_result(self, raw, plan):
        proposal = super().parse_result(raw, plan)
        if proposal and proposal[0].topic!=plan["topic"]:
            raise Rejected("invalid_output")
        return proposal

    def fetch_deadline(self, scope, row):
        p = self.core.proactive
        now = self.clock()
        _, context_until = p.context.state(scope)
        return min(context_until or now+2000, now+2000, now+int(1000*(p.presence.lease_until-p.monotonic())),
                   (now//60_000+1)*60_000)

    def validate(self, scope, key):
        row = self.db.execute("SELECT * FROM continuous_attempts WHERE request_key=?", (key,)).fetchone()
        if not row or self.active!=key or row["status"]!="admitted" or row["host_epoch"]!=self.epoch:
            raise Rejected("invalidated")
        setting = self.current(scope)
        opp = self.db.execute("SELECT * FROM cognition_opportunities WHERE source_event_id=?", (row["source_event_id"],)).fetchone()
        if self.core.gateway and (not opp or opp["status"] != "admitted" or opp["grant_id"] != row["grant_id"]
                                  or not setting or setting["id"] != opp["scope_id"]):
            raise Rejected("invalidated")
        return row,self.plan_for(scope,setting,self.grant(setting),opp)

    def end(self, key, status):
        with self.db:
            self.db.execute("UPDATE continuous_attempts SET status=? WHERE request_key=? AND status='admitted'",(status,key))

    def clock_changed(self):
        setting = self.current()
        if setting:
            with self.db:
                self.core.reflection.retire_idle()
                self.preempt("clock_changed")
                self.db.execute("UPDATE cognition_opportunities SET status='clock_changed' WHERE scope_id=? AND status='pending'",
                                (setting["id"],))
                grant = self.grant(setting)
                # after_seq is an authorization cut, never a clock watermark.
                if grant and not batch_memory.enabled(grant) and self.clock()<grant["starts_at"]:
                    self.db.execute("UPDATE continuous_grants SET enabled=0 WHERE id=?",(grant["id"],))

    def surface_changed(self):
        p = self.core.proactive.presence
        setting = self.current()
        if not setting:
            return
        with self.db:
            reflection = self.core.reflection
            if (not p or p.scope != self.scope_of(setting) or
                    (reflection.active == reflection.idle_key and (not p.available or not p.cognition_idle))):
                reflection.retire_idle()
            if batch_memory.enabled(self.grant(setting)):
                return
            if p and p.scope!=self.scope_of(setting):
                self.db.execute("UPDATE cognition_scopes SET mode='closed' WHERE id=?", (setting["id"],))
            elif not p or not p.cognition_idle:
                self.preempt("surface_lost")

    async def stop(self):
        await self.batches.stop()
        await super().stop()

    def preempt(self, reason):
        # The caller owns the admission transaction. The predecessor exits before the next SDK starts.
        if self.active:
            self.db.execute("UPDATE continuous_attempts SET status=? WHERE request_key=? AND status='admitted'",(reason,self.active))
            return self.task
