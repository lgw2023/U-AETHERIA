"""Independent Mac Core process and automatic serialized turn driver."""
import asyncio
from collections import deque
from contextlib import aclosing, asynccontextmanager, contextmanager
from itertools import groupby
import fcntl
import os
import sqlite3
import sys
import time
import uuid

from .credential_binding import loaded
from . import schema_v2, text_authority
from .local_intent import IntentTicket, object_query
from .text_authority import SOURCE as TEXT_SOURCE
from .text_recovery import reconcile_formats, settle_text
from . import history_search, memory_api, memory_overview
from .discovery_credentials import take_handoff
from .conversation import CONVERSATION_FIELDS, CONVERSATION_WRITES, RESET, RESET_PREVIEW
from .perception import command as perception_command
from .outfits import INPUTS as OUTFIT_INPUTS, Outfits
from .continuous_memory import ContinuousMemory, COMMANDS as COGNITION_COMMANDS
from .assisted_persona import AssistedPersona, COMMANDS as REFLECTION_COMMANDS
from .assisted_memory import AssistedMemory, FIELDS as ASSISTED_FIELDS
from .proactive_generation import ProactiveGeneration
from .model_gateway import ModelGateway
from .schema_pipeline import Intent
from .proactive import INPUTS as PROACTIVE_INPUTS, TICK as PROACTIVE_TICK, Proactive, chat_pause_requested, decline_requested
from .presentation import WORKSHOP_METHODS, WorkshopPresentations, intent as presentation_intent
from .service_settings import METHODS as SERVICE_METHODS, ServiceSettings
from .live import VALID_CATEGORIES, read_route, route_memory_enabled, route_persona_enabled
from .history import ESTIMATOR_VERSION, build as build_context, context_generation_live, conversation_generation_live, snapshot_live, turn_snapshot_live
from .adapters import Adapter, DSHAdapter, DSH_MODEL, DSH_PROVIDER, MockAdapter, TextWorker
from .cognitive import CognitiveContextRequest, LiveMemoryContextRequest, ProviderRecipient
from .identity import LEGACY, Scope, valid_id
from .memory_relevance import current_only
from .turn_privacy import local_only, local_receipt
from .memory_commands import (COMMANDS as MEMORY_COMMANDS, command as memory_command,
                              forget_guidance, forget_requested, memory_control, memory_receipts)
from .persona_commands import COMMANDS as PERSONA_COMMANDS, command as persona_command
from .social_companion import METHODS as SOCIAL_COMPANION_METHODS
from .social_commands import COMMANDS as SOCIAL_COMMANDS, command as social_command
from .social_signals import TEST_WINDOWS
from .store import Rejected, Store, VERSION, retry_key
from .wire import DOMAIN_COMMANDS, ProtocolError, receive, send, stdio

FAULTS = {"before_effect", "after_effect", "after_receipt"}
TURN_TIMEOUT = 45
RUNTIME_ERRORS = (EOFError, OSError, ProtocolError, ValueError, KeyError)


def diagnostic(code):
    # Never emit peer frames, exception strings, local paths, content or environment.
    print(code, file=sys.stderr, flush=True)


STREAM_LIMITS = {"response_size_limit": 1024 * 1024, "raw_input_limit": 8 * 1024 * 1024,
                 "http_error_body_limit": 64 * 1024}


class Core:
    def __init__(self, config, store):
        self.config, self.store = config, store
        self.text_worker = None
        self.offline_recovery = False
        self.text_order = asyncio.Lock()
        self.text_database = None
        self.text_database_drift = False
        self.text_credential = (None, None, None)
        self.dedicated_writes = {}
        self.gateway = ModelGateway() if os.environ.get("AETHERIA_UNIFIED_GATEWAY") == "1" else None
        if getattr(config, "adapter", None) == "live":
            self.text_database = text_authority.database_identity(config.state / "core.sqlite")
            self.text_data_version = text_authority.data_version(store)
            self.text_wall_offset = time.time_ns() - time.monotonic_ns()
            self.idle_text_clock = text_authority.IdleTextClock(self.text_wall_offset)
            if not self.gateway:
                config.observe_dedicated_write = self.observe_dedicated_write
        self.schema = bool(self.gateway and self.text_database and os.getenv("AETHERIA_SCHEMA_PIPELINE") == "1")
        self.schema_v2 = self.schema and schema_v2.ENABLED
        self.intent_pending = False
        self.recall_requests = {}
        self.hybrid_recall = None
        store.memory.schema_pipeline = self.schema
        self.perception_preview = getattr(config, "perception_preview", False)
        if self.perception_preview:
            store.perception.ttl_ms = config.perception_ttl
        self.generation = uuid.uuid4().hex
        self.presentation_deliveries = {}
        self.outfits = Outfits(store, self.generation)
        self.workshop = WorkshopPresentations()
        interval = getattr(config, "proactive_test_interval", None)
        self.proactive = Proactive(store, lambda: bool(self.active or self.intent_pending or store.queued()),
                                   frequencies={"hourly": interval * 1000, "occasional": interval * 1000,
                                                "rare": interval * 1000} if interval else None)
        # The existing short schedule fixture is accepted only for loopback
        # DSH here. Normal hosts keep the 24-hour role cooldown.
        if interval and config.adapter == "dsh" and config.fixture_faults:
            self.proactive.auto_followup.cooldown = interval * 1000
        self.proactive.context.supported = bool(getattr(config, "idle_helper", None))
        self.backend: Adapter | None = None
        self.active = None
        self.interrupt_target = None
        self.scope = LEGACY
        self.runtime_state = "starting"
        self.dsh_restarts = 0
        self.wake = asyncio.Event()
        self.desktop_changed = None
        self.offset = 0
        self.deltas = deque(maxlen=64)
        self.checkpoint = None
        self.deadline = None
        self.context = None
        self.context_operation = None
        self.preview = getattr(config, "cognitive_context_preview", False)
        self.live = read_route(config.state) if getattr(config, "adapter", None) == "live" else None
        self.retiring = False
        self.runtime = None
        self.runtime_started = asyncio.Event()
        self.settings = ServiceSettings(self) if hasattr(config, "state") else None
        self.generation_driver = ProactiveGeneration(self)
        self.assisted = AssistedMemory(self)
        self.reflection = AssistedPersona(self)
        self.continuous = ContinuousMemory(self)
        if self.natural_chat:
            from .care_worker import CareWorker
            self.store.care = self.proactive.care = CareWorker(self)
        for domain in (store.persona, store.relationship, store.emotion):
            domain.natural_chat = self.natural_chat
        self.store.persona.reflection_use = self.reflection.text_receipt
        self.store.cognitive.assisted_binding = self.assisted.binding
        self.proactive.generator = self.generation_driver
        config.live = self.live
        self.connection = self.live.state if self.live else None
        self.retire_session = False
        if self.live:
            self.recipient = ProviderRecipient.from_live(self.live)
        elif getattr(config, "adapter", None) == "dsh":
            self.recipient = ProviderRecipient.loopback(config.provider_port)
        else:
            self.recipient = ProviderRecipient("mock", "", 0, "mock")

    async def schedule_companionship(self):
        while True:
            await asyncio.sleep(PROACTIVE_TICK)
            try:
                async with self.text_order:
                    if self.proactive.presence:
                        self.generation_driver.refresh_grants(self.proactive.presence.scope)
                    if self.proactive.presence and self.proactive.clock_changed(self.proactive.clock(), self.proactive.monotonic()):
                        self.continuous.clock_changed()
                    self.proactive.tick()
                    self.generation_driver.launch()
                    self.continuous.tick()
            except sqlite3.Error:
                diagnostic("proactive_persistence_failed")

    @property
    def live_cognition(self):
        return bool(self.live and self.live.enabled and (self.live.memory_enabled or self.live.persona_enabled))

    @property
    def can_sample_text_clock(self):
        # Sampling while idle grants nothing. A combined route may or may
        # not include time-limited evidence on the next turn.
        return (self.live and self.live.public.get("data_categories") in VALID_CATEGORIES
                and not (self.preview or self.config.persona_context or self.config.social_context))

    def text_clock_anchor(self, expiry):
        if expiry is None and self.can_sample_text_clock:
            return self.idle_text_clock.offset
        return self.text_wall_offset

    @property
    def effective_recipient(self):
        if self.offline_recovery:
            return self.recipient
        if self.live:
            current = read_route(self.config.state)
            return (self.recipient if current == self.live and current.enabled and not self.retiring
                    and not self.text_database_drift else ProviderRecipient.from_live(None))
        return self.recipient


    def start_runtime(self):
        self.retiring = False
        self.runtime_state = "starting"
        started = self.runtime_started = asyncio.Event()
        self.runtime = asyncio.create_task(self.supervise())

        def finished(task):
            if not task.cancelled() and task.exception() is not None:
                self.runtime_state = "unavailable"
                diagnostic("core_driver_failed")
            started.set()

        self.runtime.add_done_callback(finished)

    def background_send(self, table, attempt, deadline, validate, clock):
        """Capture the original window. Called once after connect, just before writer.write."""
        wall, started = clock(), time.monotonic_ns()
        if table not in ("memory_batches", "continuous_attempts", "extraction_attempts", "reflection_attempts", "proactive_attempts"):
            raise Rejected("invalidated")
        state = "generation='generating'" if table == "proactive_attempts" else "status='admitted'"

        if table == "memory_batches":
            state = "state='running'"

        def check_window():
            elapsed = (time.monotonic_ns() - started) // 1_000_000
            if elapsed >= 2000 or max(clock(), wall + elapsed) >= deadline:
                raise Rejected("invalidated")

        def before_send():
            db = self.store.db
            if db.in_transaction:
                raise Rejected("busy")
            with db:
                db.execute("BEGIN IMMEDIATE")
                self.check_text_database()
                self.check_text_credential()
                if self.active or self.store.queued() or db.execute(
                        "SELECT 1 FROM turns WHERE state IN ('dispatching','running','cancelling')").fetchone():
                    raise Rejected("busy")
                validate()
                if not db.in_transaction:
                    raise Rejected("invalidated")
                now = clock()
                if table == "memory_batches" and attempt.startswith(("format1_", "format2_")):
                    from .format_retry import receipt
                    changed = receipt(db, attempt, now)
                elif table == "memory_batches" and attempt.startswith("review_"):
                    # Each purpose consumes its own one-shot receipt against
                    # the same running, already sent parent.
                    parent = attempt.removeprefix("review_")
                    for purpose in ("choice", "resonance", "taste", "social"):
                        if parent.startswith(purpose + "_grow_"):
                            parent = parent.removeprefix(purpose + "_")
                            break
                    from .batch_memory import day
                    changed = db.execute("""
                        INSERT OR IGNORE INTO memory_batches
                        SELECT ?, b.grant_id, b.binding_hash, json_extract(g.binding,'$.review_model'), ?, ?, ?, 'review_sent'
                        FROM memory_batches b JOIN continuous_grants g ON g.id=b.grant_id
                        WHERE b.attempt_id=? AND b.state='running' AND b.sent_at IS NOT NULL
                    """, (attempt, day(now), now, now, parent)).rowcount
                else:
                    changed = db.execute(f"UPDATE {table} SET sent_at=? WHERE attempt_id=? AND sent_at IS NULL AND {state}",
                                         (now, attempt)).rowcount
                if changed != 1:
                    raise Rejected("invalidated")
                check_window()
            # If commit itself overruns, keep the spent admission and do not write.
            check_window()
        return before_send

    @contextmanager
    def observe_dedicated_write(self, purpose, attempt):
        # Existing dedicated DSH transports commit one sent_at update under
        # their SQLite send fence. They cannot send with an ordinary turn active.
        self.check_text_database()
        self.dedicated_writes[attempt] = purpose
        try:
            yield
        finally:
            try:
                if not self.text_database_drift:
                    self.check_text_database()
            finally:
                self.dedicated_writes.pop(attempt, None)

    def accept_dedicated_write(self):
        if self.active or not self.dedicated_writes:
            return False
        try:
            if text_authority.database_identity(self.config.state / "core.sqlite") != self.text_database:
                return False
            observed = text_authority.data_version(self.store)
            sent = [attempt for attempt, purpose in self.dedicated_writes.items()
                    if self.store.db.execute(f"SELECT 1 FROM {purpose}_attempts WHERE attempt_id=? AND sent_at IS NOT NULL",
                                             (attempt,)).fetchone()]
            if not sent or observed != text_authority.data_version(self.store):
                return False
            for attempt in sent:
                del self.dedicated_writes[attempt]
            self.text_data_version = observed
            return True
        except (OSError, sqlite3.Error, ProtocolError):
            return False

    def check_text_database(self):
        if (self.text_database_drift or not text_authority.valid_database(self) and not self.accept_dedicated_write()):
            self.text_database_drift = True
            self.deltas.clear()
            self.runtime_state = self.connection = "configuration_changed"
            self.retire_session = True
            self.wake.set()
            raise ProtocolError("external_database_drift")

    def check_text_credential(self):
        try:
            stable = text_authority.credential_identity(self) == self.text_credential
        except (OSError, ValueError, TypeError, KeyError, ProtocolError):
            stable = False
        if not stable:
            self.deltas.clear()
            self.retire_session = True
            self.runtime_state = self.connection = "credential_source_mismatch"
            self.wake.set()
            raise ProtocolError("credential_source_mismatch")

    @asynccontextmanager
    async def text_session(self, session):
        worker = self.text_worker
        worker.session = session
        try:
            yield worker
        except BaseException:
            await worker.close()
            raise
        finally:
            if self.active or self.retire_session:
                await worker.close()

    async def supervise(self):
        if self.live:
            try:
                self.text_credential = text_authority.credential_identity(self)
            except (OSError, ValueError, TypeError, KeyError, ProtocolError):
                self.runtime_state = self.connection = "credential_source_mismatch"
                return
            worker = self.text_worker = TextWorker(self.config, self.generation, gateway=self.gateway)
            try:
                if self.natural_chat and self.live.enabled and self.live.memory_enabled and not self.preview:
                    self.recall_engine(os.getenv("AETHERIA_MEMORY_ONNX_DIR")).preheat()
                await self.supervise_sessions()
            finally:
                if self.hybrid_recall:
                    self.hybrid_recall.close()
                    self.hybrid_recall = None
                await worker.close()
                self.text_worker = None
        else:
            await self.supervise_sessions()

    async def supervise_sessions(self):
        factory = DSHAdapter if self.config.adapter in ("dsh", "live") else MockAdapter
        self.store.interrupted()
        queued_grant = None  # Pre-A7 and ordinary synthetic admissions have no live grant.
        if self.live:
            queued_grant = self.live.grant if self.live.enabled else ""
        self.store.retire_queue(queued_grant, "route_changed")
        if self.live and not self.live.enabled:
            self.runtime_state = self.live.state
            return
        retries = 0
        retired = None
        while retries <= 3:
            # Keep one active DSH session. A cold read of old sessions cannot admit their native inbox.
            session = "m0-" + uuid.uuid4().hex
            started = time.monotonic()
            rotated = False
            try:
                if self.live:
                    self.check_text_database()
                    self.live.check(self.config.state)
                    self.retire_session = False
                manager = self.text_session(session) if self.text_worker else factory.open(self.config, session)
                async with manager as adapter:
                    self.backend = adapter
                    if self.text_worker:
                        await reconcile_formats(self, retired)
                    else:
                        await self.reconcile(adapter, retired)
                    prepared = await self.prepare_recall()
                    scope, history, metadata = self.prepare_context(prepared)
                    del prepared
                    route = ({"provider": DSH_PROVIDER, "model": DSH_MODEL}
                             if self.config.adapter == "dsh" else {"provider": "mock", "model": None})
                    metadata.update(route=self.live.snapshot() if self.live else route, budget_policy=ESTIMATOR_VERSION, tokenizer=None)
                    if self.text_worker:
                        metadata["execution_source"] = TEXT_SOURCE
                        adapter.seed_history(session, history)
                    else:
                        await adapter.seed_history(history)
                    self.store.record_context(session, metadata, scope)
                    self.context, self.scope = metadata, scope
                    self.runtime_state = "ready"
                    if self.live and self.connection == "enabled":
                        self.connection = "route_ready"
                    self.runtime_started.set()
                    rotated = await self.drive(adapter, session, scope)
                    if rotated:
                        self.runtime_state = "starting"
            except RUNTIME_ERRORS as exc:
                if self.text_database_drift:
                    return
                if self.active:
                    snapshot = self.store.context_for_turn(self.active)
                    stale_context = (self.text_worker and snapshot and read_route(self.config.state) == self.live
                                     and not turn_snapshot_live(self.store, *snapshot, recipient=self.effective_recipient))
                    if self.store.context_reset(self.active) or stale_context:
                        self.discard_context_turn(self.active)
                        retired = session
                        retries = 0
                        continue
                diagnostic("dsh_runtime_lost")
                if self.live:
                    changed = read_route(self.config.state) != self.live
                    if self.text_worker and not changed and str(exc) != "credential_source_mismatch":
                        if self.active:
                            self.deltas = deque((d for d in self.deltas if d["id"] != self.active), maxlen=64)
                        self.connection = "timeout" if isinstance(exc, TimeoutError) else "connection_lost"
                        retired = session
                        retries = 0
                        continue
                    reason = "unavailable"
                    if changed:
                        reason = "route_disabled_or_changed"
                    elif isinstance(exc, TimeoutError):
                        reason = "timeout"
                    elif isinstance(exc, EOFError):
                        reason = "connection_lost"
                    elif str(exc) == "credential_source_mismatch":
                        reason = "credential_source_mismatch"
                    self.connection = self.runtime_state = reason
                    self.stop_live(reason, revoked=changed)
                    return
            finally:
                self.backend = self.active = self.checkpoint = self.interrupt_target = None
                if not self.text_database_drift:
                    self.store.interrupted()
            if self.live and not rotated:
                return
            if rotated:
                retired = session
                retries = 0
                continue
            retired = None
            retries = (0 if time.monotonic() - started > 30 else retries) + 1
            self.runtime_state = "recovering" if retries <= 3 else "unavailable"
            if retries <= 3:
                self.dsh_restarts += 1
                await asyncio.sleep(0.15 * retries)

    @property
    def natural_chat(self):
        return self.schema_v2 and self.live and self.live.public.get("reply_schema") == schema_v2.NATURAL_CHAT

    def intent_current(self, ticket):
        scope = ticket.scope
        if (self.retiring or not self.natural_chat or self.generation != ticket.epoch
                or self.live.revision != ticket.route_revision or read_route(self.config.state) != self.live
                or self.proactive.target(scope)[:2] != (True, ticket.stamp)
                or self.proactive.settings(scope)["version"] != ticket.settings_version
                or not text_authority.valid_database(self)):
            return False
        row = self.store.db.execute("""
            SELECT h.operation, t.state, q.withdrawn_at FROM conversation_history h
            JOIN conversation_turns q USING(operation) LEFT JOIN turns t USING(operation)
            WHERE (q.owner_id,q.character_id,q.conversation_id)=(?,?,?) AND h.kind='user'
            ORDER BY h.seq DESC LIMIT 1
        """, scope).fetchone()
        return (row is not None and row[0] == ticket.operation and row[1] in ("running", "completed")
                and row[2] is None and not self.store.context_reset(ticket.operation)
                and not self.store.db.execute("SELECT 1 FROM memory_suppressed_turns WHERE operation=?",
                                              (ticket.operation,)).fetchone())

    def apply_intent(self, ticket, decision):
        # No awaits between the final authority check and the policy update.
        policy, scope = self.proactive, ticket.scope
        quiet, control = policy.structured_intent(scope, decision)
        if not quiet and not control:
            return
        prior = policy.open_event()
        with self.store.db:
            if decision.action in ("pause_proactive", "decline_followup"):
                control(scope)
            if quiet:
                policy.accepted_turn(scope, ticket.operation, quiet)
            if prior and tuple(prior[k] for k in scope._fields) == scope:
                policy.reconcile(policy.clock(), policy.monotonic())
        if prior and not policy.open_event() and self.generation_driver.task:
            self.generation_driver.task.cancel()
        if quiet == "silent":
            self.cancel_text(ticket.operation)

    def start_intent(self, op):
        port = getattr(self.config, "intent_port", None)
        if not self.natural_chat or port is None:
            return
        # M1 installs only a synthetic driver. A real driver needs its own
        # reviewed send authority and ledger before live activation.
        if self.live.public["mode"] != "local_fixture":
            return
        scope = self.scope
        ticket = IntentTicket(scope, op, self.proactive.target(scope)[1], self.proactive.settings(scope)["version"],
                              self.live.revision, self.generation)
        text = self.store.db.execute("SELECT input FROM operations WHERE id=?", (op,)).fetchone()[0]

        def current(t):
            return getattr(self.config, "intent_port", None) is port and self.intent_current(t)

        self.gateway.start_intent(port, ticket, text, current, self.apply_intent)

    def recall_terms(self, scope, operation):
        request = self.recall_requests.get(operation)
        if request and request[:2] == (scope, self.proactive.target(scope)[1]):
            return request[2]
        return schema_v2.Decision() if self.schema_v2 else Intent()

    def recall_engine(self, root):
        from .hybrid_recall import Recall
        if self.hybrid_recall and self.hybrid_recall.worker.root != root:
            self.hybrid_recall.close()
            self.hybrid_recall = None
        if not self.hybrid_recall:
            self.hybrid_recall = Recall(root)
        return self.hybrid_recall

    async def prepare_recall(self):
        root = os.getenv("AETHERIA_MEMORY_ONNX_DIR")
        if not (self.natural_chat and self.live.memory_enabled and not self.preview):
            return None
        pending = self.store.next_input()
        if not pending or pending[0] == LEGACY:
            return None
        engine = self.recall_engine(root)
        scope, op, text = pending
        request = LiveMemoryContextRequest(scope, text, self.recipient, self.live.snapshot())
        decision = self.recall_terms(scope, op)
        selections = getattr(self.config, "selected_objects", None)
        if (op in self.recall_requests or type(selections) is dict and op in selections) and not decision.recall:
            return None
        prepared = await engine.prepare(self.store, request, decision)
        if prepared and self.store.next_input() == pending and not self.retiring:
            return prepared

    def prepare_context(self, prepared=None):
        # The buffered document and its generation must come from one read snapshot,
        # including when a second SQLite connection confirms a reset during assembly.
        with self.store.db:
            self.store.db.execute("BEGIN")
            pending = self.store.next_input()
            scope = (pending[0] if pending else
                     self.scope if self.store.conversations.active(self.scope) else LEGACY)
            self.context_operation = None
            if self.preview and pending and scope != LEGACY:
                snapshot = self.store.cognitive.build(CognitiveContextRequest(scope, pending[2], self.recipient))
                history, metadata = snapshot.document, snapshot.metadata
                self.context_operation = pending[1]
            elif self.live_cognition and pending and scope != LEGACY:
                snapshot = self.store.cognitive.build_live_memory(
                    LiveMemoryContextRequest(scope, pending[2], self.recipient, self.live.snapshot()),
                    schema_query=self.recall_terms(scope, pending[1]) if self.schema else None,
                    prepared=prepared,
                )
                history, metadata = snapshot.document, snapshot.metadata
                if snapshot.manifest.get("care_sources"):
                    from .care import commit
                    commit(self.store, scope, snapshot.manifest, self.store.cognitive.clock())
                self.context_operation = pending[1]
            else:
                restricted = bool(pending and scope != LEGACY and current_only(pending[2]))
                if restricted:
                    self.context_operation = pending[1]
                history, metadata = build_context(
                    self.store, scope, include_persona=self.config.persona_context,
                    include_social=self.config.social_context, recipient=self.recipient, live=self.live,
                    restricted=restricted,
                )
            if self.schema and pending and scope != LEGACY:
                self.context_operation = pending[1]
                if not self.natural_chat:
                    raise Rejected("natural_chat_required")
                metadata["reply_protocol"] = schema_v2.NATURAL_CHAT
            return scope, history, metadata

    def stop_live(self, cause, *, revoked):
        if self.hybrid_recall:
            self.hybrid_recall.invalidate()
        if cause in ("service_changed", "configuration_changed", "route_disabled_or_changed", "credential_source_mismatch"):
            self.generation_driver.revoke_service()
            self.assisted.revoke_service()
            self.reflection.revoke_service()
            self.continuous.evolution.cancel()
            self.continuous.revoke_service()
        self.store.retire_queue("", cause)
        if self.active:
            self.store.settle(self.active, "cancelled" if revoked else "unknown", [], source="core", cause=cause)
            self.deltas = deque((d for d in self.deltas if d["id"] != self.active), maxlen=64)

    async def reconcile(self, adapter: Adapter, session_filter=None):
        rows = self.store.reconciliation_targets(session_filter)
        grant = self.live.grant if self.live else None
        rows = [r for r in rows if (self.store.live_route(r["operation"]) or {}).get("grant") == grant]
        for session, group in groupby(rows, key=lambda row: row["session"]):
            by_message = {row["message"]: row for row in group}
            targets = [{"messageId": message, "turn": row["turn"], "attemptId": row["attempt"],
                        "terminal": row["state"] == "unknown" and not self.store.context_reset(row["operation"])}
                       for message, row in by_message.items()]
            async with aclosing(adapter.reconcile_session(session, targets)) as evidence:
                async for outcome in evidence:
                    row = by_message.get(outcome.get("messageId"))
                    turn = outcome.get("turn")
                    if row is None or type(turn) is not int or row["turn"] not in (None, turn):
                        continue
                    bound = self.store.native_turn(row["operation"])
                    if (bound["session"], bound["message"], bound["attempt"]) == (session, row["message"], row["attempt"]):
                        self.apply_evidence(row, turn, outcome)
            # A missing cold log keeps tool effects unknown. Revoked text can
            # still retire even when there is no recoverable assistant terminal.
            for row in by_message.values():
                if row["state"] == "unknown" and self.store.context_reset(row["operation"]):
                    self.discard_context_turn(row["operation"])

    def apply_evidence(self, row, turn, outcome):
        op = row["operation"]
        self.store.turn(op, turn, outcome.get("userSeq"))
        for call in outcome.get("toolCalls", []):
            if valid_id(call.get("callId")) and call.get("name") == "spike_effect":
                # Both writes use the same DSH identity. Neither grants tool permission.
                self.store.tool(op, call["callId"], name=call["name"], arguments=call.get("arguments"),
                                native_seq=call.get("eventSeq"), source="dsh_session_log")
                self.store.receipt(op, call["callId"], call.get("receipt", {}))
        if row["state"] == "unknown" and self.store.context_reset(op):
            self.discard_context_turn(op)
            return
        if row["state"] == "unknown" and outcome.get("state") == "known":
            snapshot = self.store.context_for_turn(op)
            if snapshot and not turn_snapshot_live(self.store, *snapshot, recipient=self.effective_recipient):
                self.discard_context_turn(op)
            else:
                self.settle(op, outcome, source="dsh_session_log")

    async def drive(self, adapter: Adapter, session, scope):
        event = asyncio.create_task(adapter.next_event())
        used = False
        try:
            while True:
                self.wake.clear()
                if self.live:
                    self.check_text_database()
                    self.check_text_credential()
                    self.live.check(self.config.state)
                    if self.runtime_state == "unavailable":
                        return False
                    if self.retire_session:
                        return True
                if self.active is None:
                    if self.text_worker and self.text_worker.idle_expired:
                        # The next input will rotate its logical session if needed.
                        # Retiring a warm worker during idle needs no Store write.
                        event.cancel()
                        await asyncio.gather(event, return_exceptions=True)
                        await self.text_worker.close()
                        event = asyncio.create_task(adapter.next_event())
                    pending = self.store.next_input()
                    if self.can_sample_text_clock:
                        if pending is None:
                            # No active permit or queued input can cross this boundary.
                            self.idle_text_clock.observe(time.monotonic_ns(), time.time_ns())
                        else:
                            self.idle_text_clock.dispatch()
                    if pending:
                        if self.schema:
                            self.continuous.yield_to_chat()
                            self.assisted.yield_to_chat()
                        else:
                            await self.continuous.stop()
                            await self.assisted.stop()
                        await self.reflection.stop()
                        await self.generation_driver.stop()
                    if pending and not self.can_dispatch(scope, pending[0], used, pending[1], pending[2]):
                        return True
                    if not self.store.conversations.active(scope):
                        return True
                    if pending is not None:
                        claimed = self.store.claim(session, expected=pending[1])
                        if claimed is None:
                            continue
                        op, content, fault = claimed
                        self.recall_requests.pop(op, None)
                        self.active, self.deadline = op, time.monotonic() + TURN_TIMEOUT
                        if self.desktop_changed:
                            self.desktop_changed.set()
                        if fault:
                            await adapter.configure_fault(fault)
                        if self.live:
                            self.live.check(self.config.state)
                            self.connection = "authenticating"
                        if self.store.context_reset(op) or (scope != LEGACY and local_only(content)):
                            self.discard_context_turn(op)
                            return True
                        if adapter is self.text_worker:
                            if not self.natural_chat or self.context.get("reply_protocol") != schema_v2.NATURAL_CHAT:
                                raise ProtocolError("natural_chat_required")
                            message = await adapter.submit(content, guidance={"schema": schema_v2.NATURAL_CHAT})
                        else:
                            message = await adapter.submit(content)
                        if self.text_worker and self.active != op:
                            self.retire_session = True
                        if not valid_id(message):
                            raise ProtocolError("dsh_message_identity")
                        self.store.bound(op, message)
                        used = True
                if self.active and self.live:
                    self.live.check(self.config.state)
                if self.active and not turn_snapshot_live(self.store, scope, self.context, recipient=self.effective_recipient):
                    self.discard_context_turn(self.active)
                    return True
                if self.interrupt_target and self.interrupt_target == self.active:
                    row = self.store.get(self.active)
                    if row["attempt"] is not None:
                        self.interrupt_target = None
                        await self.cancel_operation(row)

                wake = asyncio.create_task(self.wake.wait())
                try:
                    timeout = max(0, self.deadline - time.monotonic()) if self.active else None
                    if self.live:
                        timeout = min(timeout if timeout is not None else 0.5, 0.5)
                    done, _ = await asyncio.wait({event, wake}, timeout=timeout,
                                                 return_when=asyncio.FIRST_COMPLETED)
                    if not done and self.live and (not self.active or time.monotonic() < self.deadline):
                        # The next loop performs drift checks before dispatch.
                        continue
                    if self.live:
                        self.check_text_database()
                        self.check_text_credential()
                        self.live.check(self.config.state)
                    if self.live and self.retire_session:
                        return True
                    if not done:
                        raise TimeoutError
                    if event in done:
                        if self.active and not turn_snapshot_live(self.store, scope, self.context, recipient=self.effective_recipient):
                            self.discard_context_turn(self.active)
                            return True
                        await self.event(adapter, event.result())
                        event = asyncio.create_task(adapter.next_event())
                finally:
                    wake.cancel()
                    await asyncio.gather(wake, return_exceptions=True)
        finally:
            event.cancel()
            await asyncio.gather(event, return_exceptions=True)

    def can_dispatch(self, scope, pending, used, operation=None, text=""):
        if pending != scope or (scope != LEGACY and used):
            return False
        if scope == LEGACY:
            return True
        if not context_generation_live(self.store, scope, self.context):
            return False
        if self.preview or self.live_cognition:
            return (self.context_operation == operation and "cognitive_manifest" in self.context
                    and snapshot_live(self.store, scope, self.context, dispatch=True, recipient=self.effective_recipient))
        # A warm plain session may already have seeded the previous history.
        # Bind a clean replacement to this operation, even after queue cancellation.
        if self.context_operation != (operation if self.schema or current_only(text) else None):
            return False
        current = self.store.conversations.identity_projection(scope)
        snapshot = self.context["scope"]
        return (self.context.get("memory_suppression_epoch", 0) == self.store.memory.suppression_epoch(scope[:2])
                and self.context["persona_version"] == self.store.persona.current(scope[:2])
                and snapshot_live(self.store, scope, self.context, dispatch=True)
                and all(current[key] == snapshot[key]
                        for key in ("profile_version", "conversation_version", "permission_version")))

    def discard_context_turn(self, operation, *, join=False):
        # Do not admit a late native answer produced under a revoked projection.
        self.deltas = deque((delta for delta in self.deltas if delta["id"] != operation), maxlen=64)
        snapshot = self.store.context_for_turn(operation)
        if self.store.context_reset(operation):
            cause = "context_reset"
        elif snapshot and (manifest := snapshot[1].get("cognitive_manifest")):
            issues = self.store.cognitive.check(snapshot[0], manifest, self.effective_recipient).issues
            cause = "cognitive_context_invalidated:" + ",".join(sorted({issue.reason for issue in issues if issue.hard}))
        elif (snapshot and snapshot[1].get("scope", {}).get("permission_version")
              != self.store.identity.get(snapshot[0].character_id)["permission_version"]):
            cause = "permission_version_changed"
        elif snapshot and snapshot[1].get("scope") and not conversation_generation_live(
            self.store, snapshot[0], snapshot[1]["scope"]
        ):
            cause = "conversation_lifecycle_changed"
        else:
            cause = "social_context_invalidated" if snapshot and self.store.persona.matches_snapshot(*snapshot) else "persona_context_invalidated"
        if self.live and self.active == operation:
            self.connection = "context_invalidated"
        self.store.settle(operation, "failed", [], source="core", cause=cause, join=join)

    @staticmethod
    def target(row):
        ids = {"sessionId": row["session"], "messageId": row["message"], "turn": row["turn"]}
        return {**ids, "attemptId": row.get("attempt")}

    async def stream_overflow(self, adapter, row, frame):
        op, cause = row["id"], frame.get("cause")
        snapshot = self.store.context_for_turn(op)
        permit = snapshot and snapshot[1].get(text_authority.HANDOFF_KEY)
        target = self.target(row)
        if (not permit or row["turn_state"] != "running" or not row["attempt"]
                or permit["operation"] != op or permit["epoch"] != self.generation
                or permit["grant"] != self.live.grant or frame.get("nonce") != permit["nonce"]
                or set(frame) != target.keys() | {"event", "nonce", "cause", "limit"}
                or type(frame["turn"]) is not int or type(frame["limit"]) is not int
                or type(cause) is not str or STREAM_LIMITS.get(cause) != frame["limit"]
                or any(frame[k] != v or permit[k] != v for k, v in target.items())
                or time.monotonic() >= self.deadline):
            raise ProtocolError("invalid_overflow")
        ack = await adapter.process.bridge.call("ackOverflow", dict(target, nonce=permit["nonce"]))
        if ack != {"acknowledged": True}:
            raise ProtocolError("invalid_overflow_ack")
        # Cancellation and revocation may have won during the round trip.
        if self.retire_session or self.active != op:
            return
        self.check_text_database()
        self.check_text_credential()
        self.live.check(self.config.state)
        if not turn_snapshot_live(self.store, *snapshot, recipient=self.effective_recipient):
            self.discard_context_turn(op)
        else:
            self.store.settle(op, "unknown", [], source="core", cause=cause)
            self.connection = cause
            diagnostic(cause)
        self.deltas = deque((item for item in self.deltas if item["id"] != op), maxlen=64)
        self.active = self.checkpoint = self.interrupt_target = None
        self.retire_session = True

    async def event(self, adapter: Adapter, frame):
        kind = frame.get("event")
        row = self.store.by_message(frame.get("sessionId"), frame.get("messageId"))
        if not row:
            raise ProtocolError("unmapped_event")
        op, turn = row["id"], frame["turn"]
        ids_match = turn == row["turn"]
        if kind == "receipt" and ids_match and any(call["call_id"] == frame.get("callId") for call in row["tools"]):
            self.store.receipt(op, frame["callId"], frame)
            return
        if op != self.active:
            raise ProtocolError("inactive_event")
        if kind == "turn" and row["turn"] is None and type(turn) is int:
            attempt = None
            if adapter is self.text_worker:
                attempt = frame.get("attemptId")
                if turn != 1 or not valid_id(attempt):
                    raise ProtocolError("text_attempt_identity")
            self.store.turn(op, turn, frame.get("eventSeq"), attempt=attempt)
            if self.gateway and attempt:
                adapter.bind_attempt(attempt, lambda: self.cancel_text(op))
        elif not ids_match:
            raise ProtocolError("mismatched_turn")
        elif kind == "attempt" and adapter is not self.text_worker:
            self.store.attempt(op, frame["attemptId"])
        elif kind == "prepared" and adapter is self.text_worker:
            await text_authority.handoff(self, adapter, frame)
            self.start_intent(op)
        elif kind == "overflow" and adapter is self.text_worker:
            await self.stream_overflow(adapter, row, frame)
        elif kind == "proof" and adapter is self.text_worker:
            if row["attempt"] != frame["attemptId"] or row["turn_state"] != "running":
                raise ProtocolError("text_terminal_identity")
            target = dict(operation=op, session=row["session"], message=row["message"],
                          attempt=row["attempt"], turn=row["turn"])
            try:
                settled = settle_text(self, target)
            except sqlite3.Error as error:
                raise ProtocolError("text_settlement_failed") from error
            if not settled:
                self.store.settle(op, "unknown", [], source="core", cause="unproven_terminal")
                self.deltas = deque((item for item in self.deltas if item["id"] != op), maxlen=64)
                self.connection = "connection_lost"
            elif (self.natural_chat and self.proactive.desktop and self.store.get(op)["turn_state"] == "completed"):
                projection = self.proactive.desktop.projection
                if projection.scope == self.operation_scope(row):
                    projection.show_reply(op, frame.get("turnExpression"))
                    if self.desktop_changed:
                        self.desktop_changed.set()
            if self.gateway:
                adapter.release_attempt()
            adapter.used_at = time.monotonic()
            self.active = self.checkpoint = self.interrupt_target = None
            if settled and self.natural_chat:
                asyncio.get_running_loop().call_soon(self.continuous.evolution.after_turn)
        elif kind == "delta":
            if row["turn_state"] == "running" and row["attempt"] == frame["attemptId"]:
                text = frame["text"]
                if self.live:
                    self.connection = "streaming"
                for start in range(0, len(text), 512):
                    self.offset += 1
                    self.deltas.append({"offset": self.offset, "id": op, "text": text[start:start + 512]})
        elif kind == "tool_call" and valid_id(frame.get("callId")) and frame.get("name") == "spike_effect":
            call = frame["callId"]
            if len(row["tools"]) >= 8 and all(tool["call_id"] != call for tool in row["tools"]):
                raise ProtocolError("tool_call_limit")
            if self.store.tool(op, call, name=frame["name"], arguments=frame.get("arguments"),
                               native_seq=frame.get("eventSeq")):
                allowed = row["turn_state"] == "running" and self.store.tool_requested(op, call)
                await adapter.authorize_tool({**self.target(row), "callId": call, "allow": allowed})
        elif kind == "terminal" and adapter is not self.text_worker:
            self.settle(op, frame)
            self.active = self.checkpoint = self.interrupt_target = None
        elif kind == "checkpoint" and self.config.fixture_faults:
            self.checkpoint = {"id": op, "point": frame["point"]}
        else:
            raise ProtocolError("unexpected_event")

    def settle(self, op, terminal, *, source="dsh", join=False):
        live_route = self.store.live_route(op)
        if live_route and terminal["kind"] == "completed" and not any(m["text"] for m in terminal["messages"]):
            terminal = {**terminal, "kind": "failed", "cause": "unknown_service_error"}
        if terminal["kind"] == "completed":
            snapshot = self.store.context_for_turn(op)
            if not join and snapshot and not turn_snapshot_live(self.store, *snapshot, recipient=self.effective_recipient):
                self.discard_context_turn(op)
                return
            text = "\n".join(m["text"] for m in terminal["messages"])
            # Keep the terminal transaction atomic if its projection would exceed a local frame.
            if len(text) > 8_000:
                if source == "dsh_session_log":
                    diagnostic("cold_message_size")
                    return
                raise ProtocolError("message_size")
            if live_route and self.live:
                self.connection = "completed"
            self.store.settle(op, "completed", terminal["messages"], source=source,
                              native_seq=terminal.get("eventSeq"), join=join)
        else:
            state = "cancelled" if terminal["kind"] == "aborted" and terminal["cause"] == "user" else "failed"
            if live_route and self.live:
                cause = terminal.get("cause")
                if cause == "unknown_service_error" and source == "core" and join:
                    snapshot = self.store.context_for_turn(op)
                    if snapshot and snapshot[1].get("reply_protocol") == schema_v2.NATURAL_CHAT:
                        cause = schema_v2.explain_failure(self.live.runtime_root(self.config.state),
                                                          self.store.native_turn(op)["session"])
                safe = {"empty_reply", "output_exhausted", "grounded_reply_rejected", "authentication", "rate_limit", "model_unavailable", "timeout", "disconnected",
                        "connection_failed", "quota", "server_error", "user"}
                cause = cause if cause in safe else "unknown_service_error"
                self.connection = cause
                terminal = {**terminal, "cause": cause}
                if cause in ("authentication", "model_unavailable"):
                    self.runtime_state = "unavailable"
                    self.store.retire_queue("", cause, join=join)
            if live_route and live_route.get("reply_schema") == schema_v2.NATURAL_CHAT:
                self.deltas = deque((d for d in self.deltas if d["id"] != op), maxlen=64)
            self.store.settle(op, state, [], source=source, native_seq=terminal.get("eventSeq"),
                              cause=terminal.get("cause"), join=join)

    def request_scope(self, request):
        character, conversation = request.get("character_id"), request.get("conversation_id")
        if "character_id" not in request and "conversation_id" not in request:
            return LEGACY
        if not valid_id(character) or not valid_id(conversation):
            raise Rejected("invalid_request")
        return self.store.conversations.scope(character, conversation)

    @staticmethod
    def operation_scope(row):
        return Scope(*(row.get(key) for key in Scope._fields))

    async def stream_prefix(self, scope, row):
        op = row["id"]
        target = self.target(row)
        adapter = self.backend
        envelope = {"operation": op, "turn_id": row["turn_id"], "generation": self.generation}

        def eligible(current):
            if (adapter is None or adapter is not self.backend or self.active != op or self.scope != scope
                    or current["turn_state"] != "running" or target["attemptId"] is None
                    or self.target(current) != target):
                return False
            return ((not self.live or read_route(self.config.state) == self.live)
                    and turn_snapshot_live(self.store, scope, self.context, recipient=self.effective_recipient))

        if eligible(row):
            try:
                prefix = await adapter.read_prefix(target)
            except RUNTIME_ERRORS:
                return {**envelope, "attempt": None, "prefix": None}
            # The driver can settle, revoke or rotate the attempt during bridge I/O.
            if eligible(self.store.get(op)):
                return {**envelope, "attempt": target["attemptId"], "prefix": prefix}
        return {**envelope, "attempt": None, "prefix": None}

    def cancel_text(self, op):
        if self.active != op:
            return False
        # The RPC holds the handoff arbiter. Retire without waiting for the
        # untrusted stream and clear unpublished text before confirming.
        self.retire_session = True
        self.deltas = deque((delta for delta in self.deltas if delta["id"] != op), maxlen=64)
        self.store.settle(op, "cancelled", [], source="core", cause="user")
        self.active = None
        self.connection = "user"
        self.wake.set()
        return True

    async def cancel_operation(self, row):
        op = row["id"]
        if not self.backend or self.active != op or row["turn_state"] != "running" or row["turn"] is None:
            return False
        if self.text_worker:
            if self.gateway:
                return self.gateway.cancel(row["attempt"])
            return self.cancel_text(op)
        accepted = await self.backend.cancel(self.target(row))
        if accepted and self.live and self.active != op:
            return self.store.get(op)["turn_state"] == "cancelled"
        if accepted:
            self.store.cancellation_requested(op)
            if self.live:
                self.store.settle(op, "cancelled", [], source="core", cause="user")
                self.active = None
                self.connection = "user"
                self.retire_session = True
                self.wake.set()
        return accepted

    def domain_command(self, method, request):
        identity, conversations = self.store.identity, self.store.conversations
        if method == "owner":
            capability = {"service_settings": 1, **self.settings.scope, "adapter": self.config.adapter} if self.settings else {}
            if self.schema_v2:
                capability["cognition_follow"] = 1
            return {**identity.owner(), **capability, "lifecycle_receipts": 1, "conversation_manager": 1, "history_search": 1, "context_reset": 1, "proactive_companion": 1, "proactive_followup": 1, "proactive_auto_followup": 1, "proactive_generation": 1, "role_observation": 1, "assisted_memory": 1, "continuous_memory": 1, "memory_overview": 1, "memory_review_receipts": 1, "profile_receipts": 1, "persona_review": 1, "persona_control_receipts": 1, "social_companion": 1}
        if method in ("character_list", "character_manage_list"):
            after = request.get("after")
            if after is not None and not valid_id(after):
                raise Rejected("invalid_request")
            if method == "character_manage_list":
                if request.get("owner_id") != identity.owner_id:
                    raise Rejected("stale_owner")
                if request.get("filter_state") not in ("active", "archived"):
                    raise Rejected("invalid_request")
                start_at = request.get("start_at")
                if start_at is not None and (after is not None or not valid_id(start_at)):
                    raise Rejected("invalid_request")
                return identity.list(after, request["filter_state"], start_at=start_at)
            return identity.list(after)
        if method in ("character_create_receipted", "character_edit_receipted", "character_edit_active_receipted"):
            if "request_key" not in request or not valid_id(request.get("owner_id")):
                raise Rejected("invalid_request")
            method = "character_edit" if method == "character_edit_active_receipted" else method.removesuffix("_receipted")
        if method == "character_create":
            if "request_key" in request:
                return identity.write_profile(method, request)
            return identity.create(request.get("profile"))
        character = request.get("character_id")
        if not valid_id(character):
            raise Rejected("invalid_request")
        if method in CONVERSATION_FIELDS:
            if request.keys() - {"method", "id"} - CONVERSATION_FIELDS[method]:
                raise Rejected("invalid_request")
            if not valid_id(request.get("owner_id")):
                raise Rejected("invalid_request")
            if method in CONVERSATION_WRITES:
                if (not CONVERSATION_WRITES[method] <= request.keys() or not valid_id(request["request_key"])
                        or ("conversation_id" in request and not valid_id(request["conversation_id"]))):
                    raise Rejected("invalid_request")
                try:
                    result = conversations.write(method, request, self.store.withdraw_queued)
                except sqlite3.Error:
                    raise Rejected("persistence_failed") from None
                if method in ("conversation_archive_receipted", "conversation_restore_receipted", RESET):
                    self.wake.set()
                return result
            if request["owner_id"] != identity.owner_id:
                raise Rejected("stale_owner")
            if method == history_search.SEARCH:
                return history_search.search(conversations, request, valid_id)
            if method == "conversation_manage_list":
                return conversations.manage_list(character, request.get("filter_state"), request.get("cursor"),
                                                 request.get("start_at"), valid_id)
            scope = self.request_scope(request)
            if scope == LEGACY:
                raise Rejected("invalid_request")
            if method == RESET_PREVIEW:
                return conversations.reset_preview(scope)
            if method == "conversation_context_window":
                return conversations.history_window(scope, request.get("cursor"), current_only=True)
            if method == history_search.LOCATE:
                return history_search.locate(conversations, scope, request)
            if method == "conversation_manage_history":
                return conversations.history(scope, request.get("cursor"), request.get("limit", 20))
            return conversations.get(scope)
        if method in ("character_copy_receipted", "character_archive_receipted", "character_restore_receipted"):
            if not valid_id(request.get("owner_id")):
                raise Rejected("invalid_request")
            result = identity.write_profile(method.removesuffix("_receipted"), request, self.store.withdraw_queued)
            self.wake.set()
            return result
        if method == "character_get":
            return identity.get(character)
        if method == "character_copy":
            return identity.copy(character, request.get("display_name"))
        if method == "character_edit":
            if "request_key" in request:
                result = identity.write_profile(method, request)
            else:
                result = identity.edit(character, request.get("profile"), request.get("expected_version"))
        elif method in ("character_archive", "character_restore"):
            state = "archived" if method == "character_archive" else "active"
            result = identity.set_state(character, state, request.get("expected_version"), self.store.withdraw_queued)
        elif method == "conversation_list":
            after = request.get("after")
            if after is not None and not valid_id(after):
                raise Rejected("invalid_request")
            return conversations.list(character, after)
        elif method == "conversation_create":
            return conversations.create(character)
        else:
            scope = self.request_scope(request)
            if method == "conversation_status":
                retiring = bool(self.active and self.scope == scope and self.store.context_reset(self.active))
                status = conversations.status(scope)
                if self.natural_chat and conversations.active(scope):
                    self.warm_scope(scope)
                    status["memory_receipts"] = memory_receipts(
                        self.store, scope, self.live.grant, status["context_generation"], display=status)
                return {"ending_reset_reply": retiring, **status, "history_window": 1, "context_mode": self.context_mode, "route": self.route_status,
                        "basis_revision": self.basis_revision(scope, self.effective_recipient)}
            if method == "conversation_history_window":
                if request.get("owner_id") != scope.owner_id:
                    raise Rejected("stale_owner")
                return conversations.history_window(scope, request.get("cursor"))
            if method == "conversation_history":
                return conversations.history(scope, request.get("cursor"), request.get("limit", 20))
            state = "archived" if method == "conversation_archive" else "active"
            result = conversations.set_state(scope, state, self.store.withdraw_queued)
        self.wake.set()
        return result

    def basis_revision(self, scope, recipient):
        return [self.generation, self.store.memory_projection.revision(scope[:2]),
                self.store.identity.get(scope.character_id)["permission_version"], recipient.grant]

    @property
    def route_status(self):
        if self.live:
            available = self.runtime_state == "ready" and self.effective_recipient == self.recipient and self.live.enabled
            return {**self.live.snapshot(), **self.live.categories_status(available, self.live.remaining(self.store.db)),
                    "status": self.connection, "runtime": self.runtime_state,
                    **self.text_status}
        return {"mode": "synthetic", "service": "loopback" if self.config.adapter == "dsh" else "mock",
                "model": DSH_MODEL if self.config.adapter == "dsh" else "mock", "status": self.runtime_state}

    @property
    def text_status(self):
        if not self.live:
            return {}
        return {"text_executor": TEXT_SOURCE, "route_ready": self.runtime_state == "ready",
                "text_worker_pid": self.text_worker.pid if self.text_worker else None,
                "text_worker_ready": bool(self.text_worker and self.text_worker.pid)}

    @property
    def context_mode(self):
        if self.live:
            if self.live.persona_enabled:
                return "live_persona"
            return "live_memory" if self.live.memory_enabled else "live"
        return "cognitive_preview" if self.preview else "ordinary"

    def turn_result(self, row):
        if row["turn_state"] == "unknown":
            reason = self.store.db.execute(
                "SELECT content FROM conversation_history WHERE operation=? AND entry_key='terminal:unknown'",
                (row["id"],)).fetchone()
            if reason and reason[0] in STREAM_LIMITS:
                return {**row, "failure": reason[0], "retryable": False}
        if row["turn_state"] == "failed":
            failure = self.store.db.execute(
                "SELECT content FROM conversation_history WHERE operation=? AND entry_key='terminal:failed'",
                (row["id"],)).fetchone()
            if failure and failure[0] in ("grounded_reply_rejected", "empty_reply", "output_exhausted"):
                return {**row, "failure": failure[0], "retryable": True}
        return row

    async def command(self, request):
        # Wait outside the text lock and SQLite transaction. The projection
        # needs this same lock to revalidate the window after the bubble draw.
        desktop = self.proactive.desktop
        if (desktop and request.get("method") == "proactive_settle"
                and request.get("action") == "displayed" and request.get("surface_id") == desktop.surface):
            await desktop.fence(request)
        if not self.live:
            return await self.dispatch_command(request)
        async with self.text_order:
            if request.get("method") in ("submit", "events", "stream_prefix"):
                self.check_text_database()
                if self.runtime_state == "ready":
                    self.check_text_credential()
            try:
                return await self.dispatch_command(request)
            finally:
                if self.hybrid_recall:
                    self.hybrid_recall.invalidate_if_changed(self.store)
                if getattr(self.proactive, "care", None) and self.proactive.care.job:
                    self.proactive.care.invalidate()
                if self.continuous.evolution.snapshot:
                    self.continuous.evolution.invalidate()
                method = str(request.get("method", ""))
                if self.natural_chat and method in ("cognition_revoke", "cognition_mode"):
                    from . import care
                    scope = tuple(request.get(k) for k in Scope._fields)
                    if all(scope) and care.read(self.store.db, scope, "grant").get("review"):
                        if not self.continuous.grant(self.continuous.current(scope)):
                            with self.store.db:
                                care.write(self.store.db, scope, "grant", paused=True)
                if self.natural_chat and (method in (RESET, "memory_review", "memory_review_guarded",
                        "cognition_ignore", "cognition_revoke", "cognition_mode", "cognition_resolve",
                        "assisted_recall_set", "conversation_archive", "conversation_archive_receipted")
                        or method.startswith(("character_edit", "character_archive"))
                        or method.startswith("cognition_") and method.endswith("_authorize")):
                    from .evolution_ledger import retire_invalid
                    if self.hybrid_recall:
                        self.hybrid_recall.episodes.close()
                    with self.store.db:
                        retire_invalid(self.store.db, self.continuous.clock())

    def warm_scope(self, scope):
        engine = self.hybrid_recall
        if (self.natural_chat and engine and not self.retiring and self.runtime_state == "ready"
                and (not engine.pending or engine.pending.scope != scope)):
            req = LiveMemoryContextRequest(scope, "", self.recipient, self.live.snapshot())
            engine.activate(self.store, req)

    async def dispatch_command(self, request):
        method = request.get("method")
        if method == "hello":
            if request.get("version") != 1:
                raise Rejected("unsupported_version")
            return {"version": 1, "generation": self.generation}
        if isinstance(method, str) and method.startswith("_perception_") and self.perception_preview:
            return perception_command(self.store.perception, method, request)
        if isinstance(method, str) and method.startswith("_perception_") and self.proactive.context.supported:
            return self.proactive.context.command(method, request)
        if method == "status":
            perception = {"desktop": self.desktop_status} if hasattr(self, "desktop_status") else {}
            if self.perception_preview:
                service = self.store.perception
                perception = {"perception": service.overview(), "perception_accepted": dict(service.counts),
                              "perception_lifecycle": dict(service.transitions)}
            if self.proactive.context.supported:
                svc = self.store.perception
                perception["idle_metrics"] = dict(samples=svc.counts["idle_state"], cached=len(svc.recent),
                    peak=self.proactive.context.peak, markers=int(self.proactive.context.return_until > self.proactive.clock()))
            return {**perception, **(loaded(self.settings.scope) if self.settings else {}),
                    "memory_api_service": memory_api.status(self.config.state, self.settings.scope) if self.settings else None,
                    "core_pid": os.getpid(), "dsh_pid": self.backend.pid if self.backend else None, **self.text_status,
                    "runtime": self.runtime_state, "generation": self.generation, "schema": VERSION,
                    "queued": self.store.queued(), "active": self.active, "checkpoint": self.checkpoint,
                    "continuous_dsh_pid": self.continuous.pid, "reflection_dsh_pid": self.reflection.pid, "extraction_dsh_pid": self.assisted.pid, "proactive_dsh_pid": self.generation_driver.pid, "proactive": self.proactive.metrics(), "dsh_restarts": self.dsh_restarts, "adapter": self.config.adapter, "route": self.route_status, "context_mode": self.context_mode, "context": self.context}
        if method == memory_overview.METHOD:
            return memory_overview.project(self, request)
        if method in PROACTIVE_INPUTS:
            try:
                scope = self.request_scope(request)
                previous = self.proactive.presence
                result = self.proactive.command(method, request, scope, valid_id)
                if self.desktop_changed and (method in ("proactive_validate", "proactive_settle",
                        "proactive_retire", "proactive_configure") or (method == "proactive_presence"
                        and (not previous or previous.scope != scope or previous.available != request["available"]))):
                    self.desktop_changed.set()
                if method == "proactive_presence" and self.proactive.presence:
                    self.warm_scope(self.proactive.presence.scope)
                if method in ("proactive_presence","proactive_retire"):
                    self.continuous.surface_changed()
                return result
            except sqlite3.Error:
                raise Rejected("persistence_failed") from None
        if method in SERVICE_METHODS and self.settings:
            try:
                return self.settings.command(method, request, valid_id)
            except sqlite3.Error:
                raise Rejected("persistence_failed") from None
        if method in DOMAIN_COMMANDS:
            return self.domain_command(method, request)
        if method in SOCIAL_COMPANION_METHODS:
            result = self.store.social_companion.command(method, request, valid_id)
            if method == "social_apply":
                self.wake.set()
            return result
        if method in SOCIAL_COMMANDS:
            result = social_command(self.store, method, request, valid_id)
            if method.endswith("_review"):
                self.wake.set()
            return result
        if method in PERSONA_COMMANDS:
            try:
                result = persona_command(self.store, method, request, valid_id)
            except sqlite3.Error:
                if method in ("persona_control_stamp", "persona_control_guarded", "persona_control_outcome"):
                    raise Rejected("persistence_failed") from None
                raise
            if method in ("persona_control", "persona_control_guarded"):
                self.wake.set()
            return result
        if method in COGNITION_COMMANDS:
            return self.continuous.command(self.request_scope(request), method, request, valid_id)
        if method in REFLECTION_COMMANDS:
            return self.reflection.command(self.request_scope(request), method, request, valid_id)
        if method in ASSISTED_FIELDS:
            return self.assisted.command(self.request_scope(request), method, request, valid_id)
        if method in MEMORY_COMMANDS:
            try:
                result = memory_command(self.store, method, request, valid_id)
            except sqlite3.Error:
                if method in ("memory_review_guarded", "memory_review_outcome"):
                    raise Rejected("persistence_failed") from None
                raise
            if method in ("memory_review", "memory_review_guarded"):
                self.wake.set()
            return result
        if method in OUTFIT_INPUTS:
            try:
                return self.outfits.command(request)
            except sqlite3.Error:
                raise Rejected("persistence_failed") from None
        if method in WORKSHOP_METHODS:
            return self.workshop.command(self, self.request_scope(request), request)
        op = request.get("operation")
        if not valid_id(op):
            raise Rejected("invalid_request")
        scope = self.request_scope(request)
        if method == "submit":
            content = request.get("text")
            retry_of = request.get("retry_of")
            if retry_of is not None:
                if (scope == LEGACY or request.get("owner_id") != scope.owner_id or not valid_id(retry_of)
                        or op != retry_key(retry_of) or content is not None or request.get("interrupt") or "fault" in request):
                    raise Rejected("invalid_request")
                content = self.store.retry_input(scope, retry_of)
            if not isinstance(content, str) or not content.strip() or len(content) > 4_000:
                raise Rejected("invalid_request")
            fault = request.get("fault")
            if fault is not None and (not self.config.fixture_faults or not isinstance(fault, dict)
                                     or not isinstance(fault.get("point"), str) or fault["point"] not in FAULTS or not valid_id(fault.get("callId"))):
                raise Rejected("invalid_request")
            interrupt = request.get("interrupt", False)
            if type(interrupt) is not bool or (interrupt and scope == LEGACY):
                raise Rejected("invalid_request")
            local_reply = None
            decision = Intent()
            if scope != LEGACY:
                quiet = None if self.schema else self.proactive.quiet_turn(scope, content)
                if local_only(content):
                    local_reply = local_receipt
                elif self.schema:
                    if forget_requested(content):
                        local_reply = forget_guidance
                    elif self.natural_chat and (control := memory_control(content)):
                        local_reply = control
                    elif not self.store.get(op):
                        active, stamp, _ = self.proactive.target(scope)
                        if not active:
                            raise Rejected("archived")
                        if self.natural_chat:
                            # Explicit local selection only. M2 ranks authorized
                            # versions directly from the full query.
                            selections = getattr(self.config, "selected_objects", None)
                            selected = selections.get(op) if type(selections) is dict else None
                            decision = object_query(content, selected)
                        else:
                            self.intent_pending = True
                            try:
                                decision = await self.gateway.intent(getattr(self.config, "local_intent", None),
                                                                     content, v2=self.schema_v2)
                            finally:
                                self.intent_pending = False
                        self.check_text_database()
                        if self.proactive.target(scope)[:2] != (True, stamp):
                            raise Rejected("stale_binding")
                        quiet, local_reply = self.proactive.structured_intent(scope, decision)
                elif chat_pause_requested(content):
                    local_reply = self.proactive.pause_from_chat
                elif decline_requested(content):
                    local_reply = self.proactive.decline_from_chat
                elif forget_requested(content):
                    local_reply = forget_guidance
                elif quiet in ("silent", "continue"):
                    local_reply = lambda _: None
            if self.live and local_reply is None and not self.store.get(op):
                if not self.natural_chat:
                    raise Rejected("natural_chat_required")
                if scope == LEGACY:
                    raise Rejected("scoped_conversation_required")
                if self.runtime_state != "ready" or (self.settings and (self.settings.switching or self.settings.deferred_receipt)):
                    raise Rejected("live_unavailable")
                self.live.check(self.config.state)
            created = self.store.submit(op, content, fault, scope=scope, interrupt=interrupt, live=self.live,
                                        local_reply=local_reply, retry_of=retry_of)
            if created and scope != LEGACY:
                if self.natural_chat:
                    self.gateway.supersede_intent(scope)
                    if not local_reply and self.proactive.still_quiet(scope, stamp, self.proactive.monotonic()):
                        quiet = "continue"
                self.proactive.accepted_turn(scope, op, quiet)
                if self.schema and self.live_cognition:
                    # Ephemeral query plans never survive cancellation, scope changes or restart.
                    for old in list(self.recall_requests):
                        if self.store.get(old)["turn_state"] != "queued":
                            self.recall_requests.pop(old)
                    if (decision.recall or decision.recall_topic) and not local_reply:
                        self.recall_requests[op] = (scope, stamp, decision)
            if created and interrupt and self.active and self.scope == scope:
                self.interrupt_target = self.active
            self.wake.set()
            return self.turn_result(self.store.get(op))
        if method == "get" and request.get("projection") == "send_receipt":
            if scope == LEGACY or request.get("owner_id") != scope.owner_id:
                raise Rejected("not_found")
            row = self.store.db.execute("""
                SELECT coalesce(t.state, CASE WHEN q.withdrawn_at IS NULL THEN 'queued' ELSE 'cancelled' END)
                FROM conversation_turns q LEFT JOIN turns t ON t.operation=q.operation
                WHERE q.operation=? AND (q.owner_id,q.character_id,q.conversation_id)=(?,?,?)
            """, (op, *scope)).fetchone()
            if row is None:
                raise Rejected("not_found")
            return {"turn_state": row[0]}
        row = self.store.get(op)
        if not row or self.operation_scope(row) != scope:
            raise Rejected("not_found")
        if method == "stream_prefix":
            if (scope == LEGACY or request.get("owner_id", scope.owner_id) != scope.owner_id
                    or request.get("turn_id") != row["turn_id"]):
                raise Rejected("not_found")
            return await self.stream_prefix(scope, row)
        if method in ("turn_memory_context", "turn_persona_context"):
            if (scope == LEGACY or request.get("owner_id", scope.owner_id) != scope.owner_id
                    or request.get("turn_id") != row["turn_id"]):
                raise Rejected("not_found")
            if not self.store.conversations.active(scope):
                raise Rejected("archived")
            if method == "turn_persona_context":
                recipient = self.effective_recipient
                evidence = self.store.cognitive.turn_persona(scope, op, recipient)
                route = row.get("route") or {}
                return {**evidence, "route": route, "persona_enabled": route_persona_enabled(route),
                        "basis_revision": self.basis_revision(scope, recipient), "operation": op,
                        "turn_id": row["turn_id"], "turn_state": row["turn_state"]}
            evidence = self.store.cognitive.turn_memory(scope, op, self.effective_recipient)
            if (route := row.get("route")):
                mem_on = route_memory_enabled(route)
                evidence.update(turn_mode="live_memory" if mem_on else route["mode"], route=route, memory_enabled=mem_on)
            return {**evidence, "context_mode": self.context_mode, "operation": op,
                    "turn_id": row["turn_id"], "turn_state": row["turn_state"]}
        if method == "get":
            return self.turn_result(row)
        if method in ("presentation_intent", "presentation_receipt"):
            outfit = request.get("outfit_id")
            if not valid_id(outfit):
                raise Rejected("invalid_request")
            item = presentation_intent(self.store, scope, row, request.get("generation"), outfit,
                                       self.effective_recipient, any(d["id"] == op for d in self.deltas), self.generation,
                                       quiet=self.proactive.quiet_pose(scope, op))
            command_id = item["command_id"]
            delivery = self.presentation_deliveries.get(command_id)
            if method == "presentation_intent":
                if delivery is None:
                    if len(self.presentation_deliveries) >= 128:
                        del self.presentation_deliveries[next(iter(self.presentation_deliveries))]
                    delivery = self.presentation_deliveries[command_id] = {"receipt": None}
                delivery["expires_at"] = item["expires_at"]
                return item
            now = time.time_ns() // 1_000_000
            if (request.get("core_epoch") != self.generation or request.get("command_id") != command_id
                    or delivery is None or (delivery["receipt"] is None and now >= delivery["expires_at"])):
                raise Rejected("stale_presentation")
            if delivery["receipt"] is None:
                delivery["receipt"] = now
            return {"acknowledged": True, "received_at_ms": delivery["receipt"]}
        if method == "events":
            after = request.get("after")
            if type(after) is not int or after < 0:
                raise Rejected("invalid_request")
            if request.get("generation") != self.generation:
                after = 0
            deltas = [d for d in self.deltas if d["offset"] > after and d["id"] == op][:16]
            if deltas and scope != LEGACY:
                snapshot = self.store.context_for_turn(op)
                if snapshot and not turn_snapshot_live(self.store, *snapshot, recipient=self.effective_recipient):
                    deltas = []
            cursor = deltas[-1]["offset"] if len(deltas) == 16 else self.offset
            return {"generation": self.generation, "deltas": deltas, "state": row["turn_state"], "cursor": cursor,
                    "omitted": bool(self.deltas and after + 1 < self.deltas[0]["offset"])}
        if method == "cancel":
            return {"accepted": await self.cancel_operation(row)}
        raise Rejected("invalid_request")


async def run(config):
    discovery = take_handoff()
    reader, writer = await stdio()
    with (config.state / "core.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            diagnostic("core_writer_locked")
            return
        try:
            store = Store(config.state / "core.sqlite",
                          emotion_policies=TEST_WINDOWS if config.emotion_test_windows else None)
        except Rejected:
            diagnostic("unsupported_version")
            return
        core = Core(config, store)
        memory_api.configure_handoff(core.settings.scope, discovery)
        core.proactive.boot()
        core.generation_driver.recover()
        core.assisted.recover()
        core.reflection.recover()
        core.continuous.recover()
        core.settings.boot()
        scheduler = asyncio.create_task(core.schedule_companionship())
        preview = None
        if fd := os.environ.pop("AETHERIA_FRAME_FD", None):
            from .desktop import project
            preview = asyncio.create_task(project(core, int(fd), int(os.environ["AETHERIA_DESKTOP_PID"])))
        elif path := getattr(config, "metal_preview", None):
            from .dev_metal import supervise
            preview = asyncio.create_task(supervise(core, path))
        try:
            while True:
                request = await receive(reader)
                request_id = request.get("id")
                if request.get("method") == "shutdown":
                    async with core.text_order:
                        core.retiring = True
                    await send(writer, {"id": request_id, "result": {"stopping": True}})
                    break
                try:
                    result = await core.command(request)
                    await send(writer, {"id": request_id, "result": result})
                except Rejected as exc:
                    await send(writer, {"id": request_id, "error": str(exc)})
                except RUNTIME_ERRORS:
                    await send(writer, {"id": request_id, "error": "unavailable"})
        except (EOFError, OSError, ProtocolError):
            pass
        finally:
            scheduler.cancel()
            if preview:
                preview.cancel()
                await asyncio.gather(preview, return_exceptions=True)
            await core.assisted.stop()
            await core.reflection.stop()
            await core.continuous.stop()
            await core.generation_driver.stop()
            await asyncio.gather(scheduler, return_exceptions=True)
            if core.live and not core.text_database_drift:
                core.stop_live("host_stopped", revoked=True)
            if core.settings.transition:
                await core.settings.transition
            if core.runtime:
                core.runtime.cancel()
                await asyncio.gather(core.runtime, return_exceptions=True)
            if core.gateway:
                await core.gateway.close()
            store.close()
