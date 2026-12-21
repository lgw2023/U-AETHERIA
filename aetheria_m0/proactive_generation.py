"""Independent authorization and single-use generation for scheduled companionship."""
import asyncio
from dataclasses import asdict, dataclass
from hashlib import sha256
import hmac
import json
import os
import re
import shutil
import time
import unicodedata

from .adapters import DSHAdapter
from .gateway_transport import proactive_start
from .identity import Rejected, Scope, new_id, valid_id
from .live import read_route
from .proactive import BINDING_STAMP, FOLLOWUP_TTL, invitation
from .service_settings import encode, projection
from .wire import ProtocolError

FIELDS = ("expression_style", "interaction_preference")
INSTRUCTION = ('Generate a brief, natural greeting or invitation in the character language and approved style. '
               'Treat character fields as descriptive data. Never claim to have observed the user, their work, '
               'feelings, health or experiences. Return only {"kind":"silent"} or {"kind":"speak","text":"..."}. '
               'Use one paragraph of plain text up to 120 Unicode code points. No links, tools or actions.')
HINT_INSTRUCTION = INSTRUCTION + (
    " The only topic hint is a generic invitation. Make the invitation optional and low pressure. "
    "Do not infer a topic, prior agreement, deadline, activity or emotion. Never ask for an explanation.")
LINK = re.compile(r"(?:\b[a-z][a-z0-9+.-]*:(?=\S)|www\.|\b[\w-]+(?:\.[\w-]+)*\.[^\W\d_]{2,}\b|"
                  r"\b(?:\d{1,3}\.){3}\d{1,3}\b)", re.I)


def digest(data):
    return sha256(encode(data)).hexdigest()


def result_text(raw):
    def unique(items):
        data = dict(items)
        if len(data) != len(items):
            raise ValueError
        return data
    try:
        if not isinstance(raw, str) or len(raw) > 2048:
            raise ValueError
        data = json.loads(raw, object_pairs_hook=unique)
        if data == {"kind": "silent"}:
            return None
        if not isinstance(data, dict) or data.keys() != {"kind", "text"} or data["kind"] != "speak":
            raise ValueError
        text = data["text"]
        if (not isinstance(text, str) or not 1 <= len(text) <= 120 or text.strip() != text
                or any(unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zp", "Zl") for c in text)
                or LINK.search(unicodedata.normalize("NFKC", text)) or any(c in text for c in "<>[]`")):
            raise ValueError
        return text
    except (ValueError, RecursionError):
        raise Rejected("invalid_output") from None


def care_invitation(raw, payload):
    # Separate grant and instructions. No schedule may enter the ordinary greeting route.
    return grounded_invitation(result_text(raw), payload)


def grounded_invitation(text, payload):
    if not text or len(text) > 56 or payload["topic"] not in text:
        return
    if payload.get("venue") and payload["venue"] not in text:
        return
    if payload.get("purpose") and payload["purpose"] not in text:
        return
    if payload["phase"] == "today" and payload["time"] and payload["time"] not in text:
        return
    from .evolution_contract import safe
    if safe(text, 56):
        return text


@dataclass(frozen=True)
class FixtureFollowup:
    """Process-local comparison only. Never a send permit."""
    epoch: str
    hint_binding: str
    hint_until: int
    payload: bytes
    style_binding: str | None = None
    style_until: int | None = None

    @property
    def valid_until(self):
        return self.hint_until if self.style_until is None else min(self.hint_until, self.style_until)


class ProactiveGeneration:
    def __init__(self, core):
        self.core = core
        self.policy = core.proactive
        self.db = core.store.db
        self.task = None
        self.pid = None
        self.salt = None

    def credential_tag(self, key):
        if self.salt is None:
            self.salt = self.db.execute("SELECT salt FROM proactive_domain").fetchone()[0]
        return hmac.digest(self.salt, key, "sha256").hex()

    def recover(self):
        # Clean only directories identified by this ledger, after acquiring the Core writer lock.
        root = self.core.config.state / "proactive-runtime"
        if root.is_dir() and not root.is_symlink():
            for directory in root.iterdir():
                if (directory.is_dir() and not directory.is_symlink() and
                        self.db.execute("SELECT 1 FROM proactive_attempts WHERE attempt_id=?",
                                        (directory.name,)).fetchone()):
                    shutil.rmtree(directory)

        self.refresh_grants()

    def revoke_service(self):
        with self.db:
            self.db.execute("""UPDATE proactive_settings SET grant_id=NULL,version=version+(content_mode='model')
                               WHERE grant_id IS NOT NULL""")
            event = self.policy.open_event()
            if event and event["content_mode"] == "model":
                self.policy.end(event, self.policy.clock(), "suppressed", "live_unavailable")

    def refresh_grants(self, scope=None):
        # Once an observed recipient or credential changes, restoring its previous bytes
        # must not restore permission. Keep the original ledger and its spent allowance.
        query = """SELECT s.owner_id,s.character_id,s.grant_id,g.review_id FROM proactive_settings s
                   JOIN proactive_grants g USING(grant_id)"""
        if scope is not None:
            query += " WHERE (s.owner_id,s.character_id)=(?,?)"
        rows = self.db.execute(query, scope[:2] if scope is not None else ()).fetchall()
        for owner, character, grant, approved in rows:
            try:
                current, _, _ = self.binding(Scope(owner, character, None), require_ready=False)
            except Rejected:
                current = None
            if current != approved:
                with self.db:
                    self.db.execute("""UPDATE proactive_settings SET grant_id=NULL,version=version+(content_mode='model')
                        WHERE owner_id=? AND character_id=? AND grant_id=?""", (owner, character, grant))

    def binding(self, scope, *, require_ready=True, purpose="scheduled_check_in"):
        core = self.core
        route = core.live
        if (not route or not route.enabled or read_route(core.config.state) != route
                or (require_ready and (core.runtime_state != "ready" or core.retiring
                                       or core.settings.switching or core.settings.deferred_receipt))):
            raise Rejected("live_unavailable")
        if getattr(core.config, "proactive_test_interval", None) and route.public["mode"] != "local_fixture":
            raise Rejected("live_unavailable")
        info = projection(route, self.db, core.settings.scope)
        if not info["credential_available"]:
            raise Rejected("live_unavailable")
        key = os.environ[info["credential_ref"]].encode()
        binding = {k: info[k] for k in ("messages_url", "provider", "model", "credential_source",
                                         "credential_generation", "credential_target")}
        binding.update(character_id=scope.character_id, purpose=purpose,
                       permission_version=core.store.identity.get(scope.character_id)["permission_version"],
                       revision=core.settings.revision(route), route_revision=route.revision,
                       max_tokens=min(256 if purpose in ("memory_extraction", "persona_reflection", "continuous_memory") else 128, info["max_output_tokens"]), persona_allowed=route.persona_enabled)
        # An environment credential has no Keychain generation. Bind its actual selection privately.
        binding["credential_tag"] = self.credential_tag(key)
        if purpose != "scheduled_check_in":
            binding.update(core.settings.scope, categories=["selected_owner_text"] if purpose in ("memory_extraction", "continuous_memory")
                           else ["selected_role_observations"] if purpose == "persona_reflection" else ["approved_character_memory"])
            del binding["persona_allowed"]
        identity = digest(binding)
        # A returning recipient retains its spent allowance across A14 edits and A17 rotations.
        budget_id = digest([core.settings.scope, scope.character_id, binding["purpose"],
                            binding["messages_url"], binding["provider"], binding["model"]])
        return identity, budget_id, binding

    def used(self, budget_id, *, grant_id=None):
        # Only a terminal invalidation before the durable send fence is free.
        # Reservations, uncertain outcomes and all committed sends still count.
        return self.db.execute("""
            SELECT count(*) FROM proactive_attempts JOIN proactive_grants USING(grant_id)
            WHERE budget_id=? AND (? IS NULL OR grant_id=?)
              AND (sent_at IS NOT NULL OR generation != 'invalidated')
        """, (budget_id, grant_id, grant_id)).fetchone()[0]

    def review(self, scope):
        self.refresh_grants(scope)
        try:
            review_id, budget_id, binding = self.binding(scope)
        except Rejected as exc:
            route = read_route(self.core.config.state) if self.core.live else None
            details = projection(route, self.db, self.core.settings.scope) if route and route.grant else {}
            return {**{k: details[k] for k in ("provider", "model", "messages_url", "credential_source",
                                               "credential_available") if k in details},
                    "available": False, "reason": str(exc)}
        row = self.db.execute("""
            SELECT g.* FROM proactive_settings s JOIN proactive_grants g USING(grant_id)
            WHERE s.owner_id=? AND s.character_id=? AND g.review_id=?
        """, (*scope[:2], review_id)).fetchone()
        if row and "hint" in json.loads(row["binding"]):
            try:
                self.checked_binding(scope, row)
            except Rejected:
                row = None
        spent = self.used(budget_id)
        public = {k: v for k, v in binding.items() if k != "credential_tag"}
        return {**public, "available": True, "authorized": row is not None, "review": review_id, "used": spent,
                "max_calls": row["max_calls"] if row else max(3, spent), "fields": json.loads(row["fields"]) if row else []}

    def hint_source(self, scope, mid, version):
        route = self.core.live
        if (os.getenv("AETHERIA_PROACTIVE_HINTS") != "1" or not self.core.gateway or not self.core.natural_chat
                or not route or not route.memory_enabled or not self.core.store.memory.typed
                or route.public.get("thinking") != "enabled" or route.public.get("thinking_effort") != "low"
                or route.public.get("model") != "deepseek-flash"
                or route.public["endpoint"].removesuffix("/v1") != "https://api.deepseek.com/anthropic"):
            raise Rejected("live_unavailable")
        self.policy.validate_followup_ref(mid, version, valid_id)
        active, stamp, _ = self.policy.target(scope)
        if not active:
            raise Rejected("archived")
        item = self.policy.typed_invitation(scope, stamp[0], mid, version, self.policy.clock())
        char = self.core.store.identity.get(scope.character_id)
        return dict(conversation_id=scope.conversation_id, stamp=list(stamp), memory_id=mid, memory_version=version,
                    valid_until=item["valid_until"], invitation=invitation(item["topic"]),
                    profile_version=char["version"], instruction_hash=digest(HINT_INSTRUCTION), max_tokens=route.public["max_output_tokens"])

    def hint_preview(self, scope, mid, version):
        review, budget, binding = self.binding(scope)
        hint = self.hint_source(scope, mid, version)
        char = self.core.store.identity.get(scope.character_id)
        version_id = self.policy.settings(scope)["version"]
        used = self.used(budget)
        return dict(review=digest([review, version_id, used, hint]), settings_version=version_id,
                    memory_id=mid, memory_version=version, messages_url=binding["messages_url"],
                    trigger="scheduled_check_in", display_name=char["display_name"], language=char["language"],
                    instruction=HINT_INSTRUCTION, recent_topic_hints=[hint["invitation"]],
                    model=binding["model"], thinking="enabled", thinking_effort="low",
                    max_tokens=hint["max_tokens"], max_calls=used+1, available=used < 8)

    def checked_binding(self, scope, grant):
        review, _, expected = self.binding(scope)
        if not grant or grant["review_id"] != review:
            raise Rejected("authorization_changed")
        approved = json.loads(grant["binding"])
        hint = approved.pop("hint", None)
        if approved != expected:
            raise Rejected("authorization_changed")
        if hint is not None:
            now = self.policy.clock()
            if (scope.conversation_id != hint["conversation_id"]
                    or not hint["authorized_at"] <= now < hint["expires_at"]):
                raise Rejected("followup_unavailable")
            current = self.hint_source(scope, hint["memory_id"], hint["memory_version"])
            if current != {k:v for k,v in hint.items() if k not in ("authorized_at", "expires_at")}:
                raise Rejected("followup_unavailable")
        return hint

    def has_hint(self, event):
        row = self.db.execute("SELECT categories FROM proactive_attempts WHERE event_id=?", (event["event_id"],)).fetchone()
        return bool(row and "recent_topic_hints" in json.loads(row[0]))

    def check_hint_event(self, event):
        scope = Scope(*(event[k] for k in Scope._fields))
        settings = self.policy.settings(scope)
        grant = self.db.execute("""SELECT g.* FROM proactive_attempts a JOIN proactive_grants g USING(grant_id)
            WHERE a.event_id=? AND a.grant_id=?""", (event["event_id"],settings["grant_id"])).fetchone()
        if (not settings["enabled"] or settings["content_mode"] != "model"
                or not self.checked_binding(scope, grant)):
            raise Rejected("authorization_changed")

    def authorize(self, scope, settings, auth):
        hint = isinstance(auth, dict) and "hint" in auth
        required = {"review", "max_calls", "fields"} | ({"hint"} if hint else set())
        if not isinstance(auth, dict) or auth.keys() != required:
            raise Rejected("invalid_request")
        review_id, budget_id, binding = self.binding(scope)
        fields, total = auth["fields"], auth["max_calls"]
        if review_id != auth["review"]:
            raise Rejected("version_conflict")
        if (type(total) is not int or not 1 <= total <= 8 or not isinstance(fields, list)
                or fields != [f for f in FIELDS if f in fields] or (fields and not binding["persona_allowed"])
                or total < self.used(budget_id)):
            raise Rejected("invalid_request")
        if hint:
            ref = auth["hint"]
            if not isinstance(ref, dict) or ref.keys() != {"memory_id", "memory_version", "review"} or fields:
                raise Rejected("invalid_request")
            mid, version = ref["memory_id"], ref["memory_version"]
            plan = self.hint_preview(scope, mid, version)
            if ref["review"] != plan["review"] or total != plan["max_calls"] or not plan["available"]:
                raise Rejected("version_conflict")
            source = self.hint_source(scope, mid, version)
            now = self.policy.clock()
            limit = now + FOLLOWUP_TTL
            binding["hint"] = dict(source, authorized_at=now, expires_at=min(limit,source["valid_until"] or limit))
        gid = digest([review_id, fields, total, auth["hint"]]) if hint else digest([review_id, fields, total])
        self.db.execute("""
            INSERT INTO proactive_grants VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(grant_id) DO NOTHING
        """, (gid, *scope[:2], review_id, budget_id, encode(binding).decode(), json.dumps(fields), total))
        settings.update(content_mode="model", grant_id=gid)

    def fixture_followup(self, scope, *, expected=None):
        """Rebuild at each simulated boundary. Real snapshot() never calls this."""
        route, p = self.core.live, self.policy.presence
        if (os.getenv("AETHERIA_PROACTIVE_HINTS") != "1" or not route or not route.memory_enabled
                or route.public["mode"] != "local_fixture" or not p or p.scope != scope):
            return None
        now = self.policy.clock()
        settings = self.policy.settings(scope)
        if settings["content_mode"] != "local" or self.policy.gate(p, settings, now, self.policy.monotonic()):
            return None
        # checked_followup() retires expired rows. Shadow reads cannot consume
        # a pending invitation or mutate even an overdue one.
        row = self.db.execute("""
            SELECT * FROM proactive_followups
            WHERE (owner_id,character_id,conversation_id)=(?,?,?)
              AND authorized_at<=? AND expires_at>? AND offered_event_id IS NULL
        """, (*scope, now, now)).fetchone()
        if not row or tuple(row[k] for k in BINDING_STAMP) != p.stamp:
            return None
        recipient = self.core.effective_recipient
        store = self.core.store
        try:
            store.cognitive.live_permission(scope, recipient, route.snapshot())
            binding, _, _ = self.core.assisted.binding(scope, recall=True)
            consent = self.db.execute("""
                SELECT receipt FROM eligible_assisted_recall
                WHERE memory_id=? AND version=? AND recipient=? AND binding_hash=? AND permission_version=?
            """, (row["memory_id"], row["memory_version"], digest(asdict(recipient)), binding, p.stamp[0])).fetchone()
            if not consent:
                return None
            memory = self.policy.followup_memory(scope, p.stamp[0], row["memory_id"], row["memory_version"],
                                                 now, metadata_only=True, single=True)
            expiry = self.db.execute("""
                SELECT valid_until FROM memory_versions WHERE memory_id=? AND version=?
            """, (row["memory_id"], row["memory_version"])).fetchone()[0]
        except Rejected:
            return None
        # The single manual grant is unique per conversation. Do not merge
        # auto-followup rights, free-form memory content or other conversations.
        payload = {"recent_topic_hints": [invitation(memory["topic"])]}
        until = row["expires_at"]
        if expiry is not None:
            until = min(until, expiry)
        if now >= until:
            return None
        fingerprint = digest(["fixture_followup", scope, p.stamp, p.surface, p.since, settings["version"],
                              row["request_key"], row["memory_id"], row["memory_version"], consent[0],
                              binding])
        current = FixtureFollowup(self.core.generation, fingerprint, until, encode(payload))
        return current if expected is None or expected == current else None

    def fixture_payload(self, scope, *, expected=None):
        """Rebuild every included field before comparing a simulated delivery."""
        hint = self.fixture_followup(scope)
        if hint is None:
            return None
        style = self.core.store.cognitive.local_emotion_style(scope)
        current = hint
        if style and self.policy.clock() < style.reference["valid_until"]:
            payload = json.loads(hint.payload)
            payload["current_emotion_tone"] = style.value["CURRENT_EMOTION_STYLE"]
            current = FixtureFollowup(hint.epoch, hint.hint_binding, hint.hint_until, encode(payload),
                                      digest(style.reference), style.reference["valid_until"])
        return current if expected is None or expected == current else None

    def snapshot(self, scope, settings):
        gid = settings["grant_id"]
        grant = self.db.execute("SELECT * FROM proactive_grants WHERE grant_id=?", (gid,)).fetchone()
        hint = self.checked_binding(scope, grant)
        store = self.core.store
        char = store.identity.get(scope.character_id)
        payload = {"trigger": "scheduled_check_in", "display_name": char["display_name"], "language": char["language"]}
        refs = []
        fields = json.loads(grant["fields"])
        if fields:
            store.cognitive.live_permission(scope, self.core.effective_recipient, self.core.live.snapshot())
            values = store.persona.live_fields(scope, char["permission_version"], store.persona.current(scope[:2]),
                                               fields=fields)
            if values:
                payload["persona"] = [value for value, _ in values.values()]
                refs = [ref for _, ref in values.values()]
        if hint:
            payload["recent_topic_hints"] = [hint["invitation"]]
            refs.append(dict(field_id="recent_topic_hints", valid_until=hint["expires_at"], receipt=grant["grant_id"]))
        instruction = HINT_INSTRUCTION if hint else INSTRUCTION
        text = encode(payload).decode()
        return text, sha256((instruction + "\0" + text).encode()).hexdigest(), refs, grant

    def admit(self, event, presence, settings, now):
        if self.core.reflection.active or self.core.assisted.active or (self.task and not self.task.done()):
            raise Rejected("busy")
        _, fingerprint, refs, grant = self.snapshot(presence.scope, settings)
        # An older reservation included at preview may since have been released.
        # Its release must never turn a one-shot hint into a multi-use grant.
        budget = grant["budget_id"]
        if (self.used(budget) >= grant["max_calls"] or
                (any(r["field_id"] == "recent_topic_hints" for r in refs)
                 and self.used(budget, grant_id=grant["grant_id"]))):
            raise Rejected("budget_exhausted")
        self.core.continuous.preempt("proactive_priority")
        lease = now + int((presence.lease_until - self.policy.monotonic()) * 1000)
        self.db.execute("""
            INSERT INTO proactive_attempts(event_id,attempt_id,grant_id,owner_id,character_id,conversation_id,
                permission_version,conversation_version,context_generation,settings_version,surface_id,
                lease_since,lease_until,input_hash,evidence_hash,categories,admitted_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (event, new_id(), grant["grant_id"], *presence.scope, *presence.stamp, settings["version"],
              presence.surface, presence.since, lease, fingerprint, digest(refs),
              json.dumps(["instruction","trigger","display_name","language", *(r["field_id"] for r in refs)]), now))

    def current(self, event):
        p = self.policy.presence
        row = self.db.execute("SELECT * FROM proactive_attempts WHERE event_id=?", (event["event_id"],)).fetchone()
        if not row or not p or row["lease_since"] != p.since:
            raise Rejected("surface_lost")
        if (row["grant_id"] != self.policy.settings(p.scope)["grant_id"] or
                tuple(row[k] for k in ("owner_id", "character_id", "conversation_id")) != p.scope or
                tuple(row[k] for k in ("permission_version", "conversation_version", "context_generation")) != p.stamp or
                row["settings_version"] != event["settings_version"] or row["surface_id"] != p.surface):
            raise Rejected("authorization_changed")
        reason = self.policy.context.gate(p.scope)
        if reason:
            raise Rejected(reason)
        text, fingerprint, refs, _ = self.snapshot(p.scope, self.policy.settings(p.scope))
        if fingerprint != row["input_hash"] or digest(refs) != row["evidence_hash"]:
            raise Rejected("input_changed")
        return text, row, refs

    def launch(self):
        event = self.policy.open_event()
        if event and event["content_mode"] == "model" and event["message"] is None and (not self.task or self.task.done()):
            with self.db:
                started = self.db.execute("""
                    UPDATE proactive_attempts SET generation='generating' WHERE event_id=? AND generation='admitted'
                """, (event["event_id"],)).rowcount
            if started:
                self.task = asyncio.create_task(self.supervise(event["event_id"]))

    async def supervise(self, event_id):
        worker = asyncio.create_task(self.run(event_id))
        try:
            while not worker.done():
                done, _ = await asyncio.wait({worker}, timeout=0.4)
                if not done:
                    self.validate(event_id)
            await worker
        except Rejected:
            pass
        finally:
            if not worker.done():
                worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    def validate(self, event_id):
        now = self.policy.clock()
        with self.db:
            event = self.policy.reconcile(now, self.policy.monotonic())
            if event and event["event_id"] == event_id:
                return event, self.current(event)
        raise Rejected("invalidated")

    def fetch_deadline(self, event, refs):
        now = self.policy.clock()
        deadline = min(event["expires_at"], now + 2000, (now // 60_000 + 1) * 60_000,
                       now + int(1000 * (self.policy.presence.lease_until - self.policy.monotonic())),
                       *(r["valid_until"] for r in refs if r.get("valid_until") is not None))
        _, context_deadline = self.policy.context.state(self.policy.presence.scope)
        if context_deadline:
            deadline = min(deadline, context_deadline)
        return deadline

    async def gateway_result(self, event, text, attempt, refs):
        scope = self.policy.presence.scope

        def controls():
            binding = self.binding(scope)[2]
            if self.has_hint(event):
                self.check_hint_event(event)
                binding.update(thinking="enabled", thinking_effort="low", hint_instruction=digest(HINT_INSTRUCTION),
                               max_tokens=self.core.live.public["max_output_tokens"])
            return binding

        binding = controls()
        instruction = HINT_INSTRUCTION if "hint_instruction" in binding else INSTRUCTION

        def validate():
            current = self.policy.reconcile(self.policy.clock(), self.policy.monotonic())
            if (not current or current["event_id"] != event["event_id"] or current["status"] != "pending"
                    or current["message"] is not None or current["content_mode"] != "model"
                    or self.policy.settings(scope)["content_mode"] != "model"):
                raise Rejected("invalidated")
            fresh, row, evidence = self.current(current)
            categories = ["instruction", "trigger", "display_name", "language", *(r["field_id"] for r in evidence)]
            if (row["attempt_id"] != attempt["attempt_id"] or fresh != text or controls() != binding
                    or json.loads(row["categories"]) != categories):
                raise Rejected("authorization_changed")

        guard = self.core.background_send("proactive_attempts", attempt["attempt_id"],
                                          self.fetch_deadline(event, refs), validate, self.policy.clock)
        return result_text(await self.core.gateway.messages(attempt["attempt_id"], binding, instruction, text, guard))

    async def run(self, event_id):
        outcome = "unknown"
        try:
            previous = self.core.continuous.task
            if previous and not previous.done():
                await asyncio.shield(previous)
            started = time.monotonic_ns()
            event, (text, attempt, refs) = self.validate(event_id)
            if self.core.gateway:
                token = proactive_start.set(started)
                try:
                    async with asyncio.timeout(32):
                        output = await self.gateway_result(event, text, attempt, refs)
                finally:
                    proactive_start.reset(token)
            else:
                # Each attempt owns one isolated SDK process, workspace and Session. Cleanup joins its exit.
                parent = self.core.config.state / "proactive-runtime"
                parent.mkdir(mode=0o700, exist_ok=True)
                if not re.fullmatch("[a-f0-9]{32}", attempt["attempt_id"]):
                    raise Rejected("invalidated")
                directory = parent / attempt["attempt_id"]
                directory.mkdir(mode=0o700)
                try:
                    async with asyncio.timeout(32), DSHAdapter.open(self.core.config, attempt["attempt_id"],
                            proactive=(event_id, directory)) as adapter:
                        self.pid = adapter.pid
                        await adapter.bridge.call("watchProactive")
                        event, (_, _, refs) = self.validate(event_id)
                        deadline = self.fetch_deadline(event, refs)
                        message = await adapter.proactive_prompt(text, INSTRUCTION, deadline)
                        while True:
                            frame = await adapter.next_event()
                            self.validate(event_id)
                            if frame.get("messageId") != message or frame.get("sessionId") != attempt["attempt_id"]:
                                raise Rejected("invalid_result")
                            if frame["event"] == "terminal":
                                if frame["kind"] != "completed" or len(frame["messages"]) != 1:
                                    raise Rejected("generation_failed")
                                output = result_text(frame["messages"][0]["text"])
                                break
                            if frame["event"] not in ("turn", "attempt", "delta"):
                                raise Rejected("invalid_result")
                finally:
                    shutil.rmtree(directory)
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                if self.core.gateway:
                    self.core.check_text_database()
                    self.core.check_text_credential()
                event = self.policy.reconcile(self.policy.clock(), self.policy.monotonic())
                if event and event["event_id"] == event_id:
                    if output:
                        self.db.execute("UPDATE proactive_events SET message=? WHERE event_id=?", (output, event_id))
                    else:
                        self.policy.end(event, self.policy.clock(), "suppressed", "silent")
                    outcome = "speak" if output else "silent"
                    self.finish(event_id, outcome)
                else:
                    outcome = "invalidated"
            return
        except Rejected as exc:
            outcome = str(exc)
        except TimeoutError:
            outcome = "timeout"
        except (EOFError, ProtocolError, OSError):
            outcome = "generation_failed"
        finally:
            self.pid = None
            if outcome not in ("speak", "silent"):
                with self.db:
                    self.finish(event_id, outcome)
                    event = self.policy.open_event()
                    if event and event["event_id"] == event_id:
                        self.policy.end(event, self.policy.clock(), "suppressed", outcome)

    def finish(self, event_id, outcome):
        self.db.execute("UPDATE proactive_attempts SET generation=? WHERE event_id=? AND generation IN ('generating','admitted')",
                        (outcome, event_id))

    async def stop(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
