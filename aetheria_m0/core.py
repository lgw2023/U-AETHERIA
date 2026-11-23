"""Independent Mac Core process and automatic serialized turn driver."""
import asyncio
from collections import deque
from contextlib import aclosing
from itertools import groupby
import fcntl
import os
import re
import sys
import time
import uuid

from .history import ESTIMATOR_VERSION, build as build_context
from .adapters import Adapter, DSHAdapter, DSH_MODEL, DSH_PROVIDER, MockAdapter
from .store import Rejected, Store, VERSION
from .wire import ProtocolError, receive, send, stdio

ID = re.compile(r"[a-zA-Z0-9_-]{1,64}\Z")
FAULTS = {"before_effect", "after_effect", "after_receipt"}
TURN_TIMEOUT = 45
RUNTIME_ERRORS = (EOFError, OSError, ProtocolError, ValueError, KeyError)


def valid_id(value):
    return isinstance(value, str) and bool(ID.fullmatch(value))


def diagnostic(code):
    # Never emit peer frames, exception strings, local paths, content or environment.
    print(code, file=sys.stderr, flush=True)


class Core:
    def __init__(self, config, store):
        self.config, self.store = config, store
        self.generation = uuid.uuid4().hex
        self.backend: Adapter | None = None
        self.active = None
        self.runtime_state = "starting"
        self.dsh_restarts = 0
        self.wake = asyncio.Event()
        self.offset = 0
        self.deltas = deque(maxlen=64)
        self.checkpoint = None
        self.deadline = None
        self.context = None

    async def supervise(self):
        factory = DSHAdapter if self.config.adapter == "dsh" else MockAdapter
        self.store.interrupted()
        retries = 0
        while retries <= 3:
            # Keep one active DSH session. A cold read of old sessions cannot admit their native inbox.
            session = "m0-" + uuid.uuid4().hex
            started = time.monotonic()
            try:
                async with factory.open(self.config, session) as adapter:
                    self.backend = adapter
                    await self.reconcile(adapter)
                    history, metadata = build_context(self.store)
                    route = ({"provider": DSH_PROVIDER, "model": DSH_MODEL}
                             if self.config.adapter == "dsh" else {"provider": "mock", "model": None})
                    metadata.update(route=route, budget_policy=ESTIMATOR_VERSION, tokenizer=None)
                    await adapter.seed_history(history)
                    self.store.record_context(session, metadata)
                    self.context = metadata
                    self.runtime_state = "ready"
                    await self.drive(adapter, session)
            except RUNTIME_ERRORS:
                diagnostic("dsh_runtime_lost")
            finally:
                self.backend = self.active = self.checkpoint = None
                self.store.interrupted()
            retries = (0 if time.monotonic() - started > 30 else retries) + 1
            self.runtime_state = "recovering" if retries <= 3 else "unavailable"
            if retries <= 3:
                self.dsh_restarts += 1
                await asyncio.sleep(0.15 * retries)

    async def reconcile(self, adapter: Adapter):
        rows = self.store.reconciliation_targets()
        for session, group in groupby(rows, key=lambda row: row["session"]):
            by_message = {row["message"]: row for row in group}
            targets = [{"messageId": message, "turn": row["turn"], "terminal": row["state"] == "unknown"}
                       for message, row in by_message.items()]
            async with aclosing(adapter.reconcile_session(session, targets)) as evidence:
                async for outcome in evidence:
                    row = by_message.get(outcome.get("messageId"))
                    turn = outcome.get("turn")
                    if row is None or type(turn) is not int or row["turn"] not in (None, turn):
                        continue
                    self.apply_evidence(row, turn, outcome)

    def apply_evidence(self, row, turn, outcome):
        op = row["operation"]
        self.store.turn(op, turn, outcome.get("userSeq"))
        for call in outcome.get("toolCalls", []):
            if valid_id(call.get("callId")) and call.get("name") == "spike_effect":
                # Both writes use the same DSH identity. Neither grants tool permission.
                self.store.tool(op, call["callId"], name=call["name"], arguments=call.get("arguments"),
                                native_seq=call.get("eventSeq"), source="dsh_session_log")
                self.store.receipt(op, call["callId"], call.get("receipt", {}))
        if row["state"] == "unknown" and outcome.get("state") == "known":
            self.settle(op, outcome, source="dsh_session_log")

    async def drive(self, adapter: Adapter, session):
        event = asyncio.create_task(adapter.next_event())
        try:
            while True:
                self.wake.clear()
                if self.active is None and (item := self.store.claim(session)):
                    op, content, fault = item
                    if fault:
                        await adapter.configure_fault(fault)
                    message = await adapter.submit(content)
                    if not valid_id(message):
                        raise ProtocolError("dsh_message_identity")
                    self.store.bound(op, message)
                    self.active, self.deadline = op, time.monotonic() + TURN_TIMEOUT

                wake = asyncio.create_task(self.wake.wait())
                try:
                    timeout = max(0, self.deadline - time.monotonic()) if self.active else None
                    done, _ = await asyncio.wait({event, wake}, timeout=timeout,
                                                 return_when=asyncio.FIRST_COMPLETED)
                    if not done:
                        raise TimeoutError
                    if event in done:
                        await self.event(adapter, event.result())
                        event = asyncio.create_task(adapter.next_event())
                finally:
                    wake.cancel()
                    await asyncio.gather(wake, return_exceptions=True)
        finally:
            event.cancel()
            await asyncio.gather(event, return_exceptions=True)

    @staticmethod
    def target(row):
        ids = {"sessionId": row["session"], "messageId": row["message"], "turn": row["turn"]}
        return {**ids, "attemptId": row.get("attempt")}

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
            self.store.turn(op, turn, frame.get("eventSeq"))
        elif not ids_match:
            raise ProtocolError("mismatched_turn")
        elif kind == "attempt":
            self.store.attempt(op, frame["attemptId"])
        elif kind == "delta":
            if row["turn_state"] == "running" and row["attempt"] == frame["attemptId"]:
                text = frame["text"]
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
        elif kind == "terminal":
            self.settle(op, frame)
            self.active = self.checkpoint = None
        elif kind == "checkpoint" and self.config.fixture_faults:
            self.checkpoint = {"id": op, "point": frame["point"]}
        else:
            raise ProtocolError("unexpected_event")

    def settle(self, op, terminal, *, source="dsh"):
        if terminal["kind"] == "completed":
            text = "\n".join(m["text"] for m in terminal["messages"])
            # Keep the terminal transaction atomic if its projection would exceed a local frame.
            if len(text) > 8_000:
                if source == "dsh_session_log":
                    diagnostic("cold_message_size")
                    return
                raise ProtocolError("message_size")
            self.store.settle(op, "completed", terminal["messages"], source=source,
                              native_seq=terminal.get("eventSeq"))
        else:
            state = "cancelled" if terminal["kind"] == "aborted" and terminal["cause"] == "user" else "failed"
            self.store.settle(op, state, [], source=source, native_seq=terminal.get("eventSeq"),
                              cause=terminal.get("cause"))

    async def command(self, request):
        method = request.get("method")
        if method == "hello":
            if request.get("version") != 1:
                raise Rejected("unsupported_version")
            return {"version": 1, "generation": self.generation}
        if method == "status":
            return {"core_pid": os.getpid(), "dsh_pid": self.backend.pid if self.backend else None,
                    "runtime": self.runtime_state, "generation": self.generation, "schema": VERSION,
                    "queued": self.store.queued(), "active": self.active, "checkpoint": self.checkpoint,
                    "dsh_restarts": self.dsh_restarts, "adapter": self.config.adapter, "context": self.context}
        op = request.get("operation")
        if not valid_id(op):
            raise Rejected("invalid_request")
        if method == "submit":
            content = request.get("text")
            if not isinstance(content, str) or not content.strip() or len(content) > 4_000:
                raise Rejected("invalid_request")
            fault = request.get("fault")
            if fault is not None and (not self.config.fixture_faults or not isinstance(fault, dict)
                                     or not isinstance(fault.get("point"), str) or fault["point"] not in FAULTS or not valid_id(fault.get("callId"))):
                raise Rejected("invalid_request")
            self.store.submit(op, content, fault)
            self.wake.set()
            return self.store.get(op)
        row = self.store.get(op)
        if not row:
            raise Rejected("not_found")
        if method == "get":
            return row
        if method == "events":
            after = request.get("after")
            if type(after) is not int or after < 0:
                raise Rejected("invalid_request")
            if request.get("generation") != self.generation:
                after = 0
            deltas = [d for d in self.deltas if d["offset"] > after and d["id"] == op][:16]
            cursor = deltas[-1]["offset"] if len(deltas) == 16 else self.offset
            return {"generation": self.generation, "deltas": deltas, "state": row["turn_state"], "cursor": cursor,
                    "omitted": bool(self.deltas and after + 1 < self.deltas[0]["offset"])}
        if method == "cancel":
            if not self.backend or self.active != op or row["turn_state"] != "running" or row["turn"] is None:
                return {"accepted": False}
            accepted = await self.backend.cancel(self.target(row))
            if accepted:
                self.store.cancellation_requested(op)
            return {"accepted": accepted}
        raise Rejected("invalid_request")


async def run(config):
    reader, writer = await stdio()
    with (config.state / "core.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            diagnostic("core_writer_locked")
            return
        try:
            store = Store(config.state / "core.sqlite")
        except Rejected:
            diagnostic("unsupported_version")
            return
        core = Core(config, store)
        runtime = asyncio.create_task(core.supervise())

        def runtime_finished(task):
            if not task.cancelled() and task.exception() is not None:
                core.runtime_state = "unavailable"
                diagnostic("core_driver_failed")

        runtime.add_done_callback(runtime_finished)
        try:
            while True:
                request = await receive(reader)
                request_id = request.get("id")
                if request.get("method") == "shutdown":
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
            runtime.cancel()
            await asyncio.gather(runtime, return_exceptions=True)
            store.close()
