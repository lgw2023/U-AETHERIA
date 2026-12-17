"""Bounded asynchronous NDJSON and one outstanding RPC per private channel."""
import asyncio
import json
import sys

from .conversation import CONVERSATION_FIELDS

FRAME = 128 * 1024
IO_TIMEOUT = 2
DOMAIN_COMMANDS = CONVERSATION_FIELDS.keys() | {
    "character_manage_list", "character_copy_receipted", "character_archive_receipted", "character_restore_receipted",
    "owner", "character_create", "character_get", "character_list", "character_edit",
    "character_create_receipted", "character_edit_receipted", "character_edit_active_receipted",
    "character_copy", "character_archive", "character_restore", "conversation_create",
    "conversation_history_window", "conversation_list", "conversation_status", "conversation_resume", "conversation_archive", "conversation_history",
}


class ProtocolError(Exception):
    pass


class RequestRejected(ProtocolError):
    """The peer returned an explicit error envelope."""


async def receive(reader):
    try:
        line = await reader.readline()
        if not line:
            raise EOFError
        if not line.endswith(b"\n") or len(line) > FRAME:
            raise ProtocolError("frame_size")
        result = json.loads(line)
    except (ValueError, RecursionError) as exc:
        raise ProtocolError("invalid_frame") from exc
    if not isinstance(result, dict):
        raise ProtocolError("expected_object")
    return result


async def send(writer, value):
    data = json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode() + b"\n"
    if len(data) > FRAME:
        raise ProtocolError("frame_size")
    writer.write(data)
    await asyncio.wait_for(writer.drain(), IO_TIMEOUT)


async def stdio():
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=FRAME)
    await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin.buffer)
    transport, protocol = await loop.connect_write_pipe(asyncio.streams.FlowControlMixin, sys.stdout.buffer)
    return reader, asyncio.StreamWriter(transport, protocol, reader, loop)


class Peer:
    def __init__(self, reader, writer, events=None, *, notify=None):
        self.writer = writer
        self.events = events
        self.notify = notify
        self.skipped_deltas = 0
        self.sequence = 0
        self.response = None
        self.lock = asyncio.Lock()
        self.reader = asyncio.create_task(self.read(reader))

    async def read(self, reader):
        try:
            while True:
                frame = await receive(reader)
                if self.response is not None and frame.get("id") == self.sequence:
                    if not self.response.done():
                        self.response.set_result(frame)
                elif self.notify is not None and "event" in frame:
                    self.notify(frame)
                elif self.events is not None and "event" in frame:
                    if frame["event"] == "delta" and self.events.qsize() >= 48:
                        self.skipped_deltas += 1
                        continue
                    if self.events.full():
                        raise ProtocolError("event_overflow")
                    self.events.put_nowait(frame)
        except (EOFError, OSError, ProtocolError):
            pass
        finally:
            if self.response is not None and not self.response.done():
                self.response.set_exception(EOFError())

    async def call(self, method, params=None, *, timeout=4, sdk=False):
        async with asyncio.timeout(timeout):
            async with self.lock:
                if self.reader.done():
                    raise EOFError
                self.sequence += 1
                self.response = asyncio.get_running_loop().create_future()
                try:
                    request = {"id": self.sequence, "method": method}
                    if sdk:
                        request.update(jsonrpc="2.0", params=params or {})
                    else:
                        request.update(params or {})
                    await send(self.writer, request)
                    frame = await self.response
                finally:
                    self.response.cancel()
                    self.response = None
                if "result" not in frame:
                    error = frame.get("error")
                    if (not sdk and method in ("cognition_api_review", "cognition_api_authorize")
                            and error in ("memory_api_unconfigured", "memory_api_unavailable")):
                        raise ProtocolError(error)
                    if not sdk and method == "memory_review_guarded" and error == "memory_permission_changed":
                        raise ProtocolError(error)
                    if not sdk and method == "persona_control_guarded" and error == "persona_permission_changed":
                        raise ProtocolError(error)
                    raise ProtocolError(error if isinstance(error, str) and error in PUBLIC_ERRORS
                                        else "request_rejected")
                return frame["result"]

    async def close(self):
        self.reader.cancel()
        self.writer.close()
        await asyncio.gather(self.reader, return_exceptions=True)


PUBLIC_ERRORS = {"persistence_failed", "stale_owner", "live_budget_exhausted", "live_unavailable", "scoped_conversation_required", "invalid_request", "id_conflict", "queue_full", "context_invalidated", "no_committed_source", "unavailable", "stopping", "not_found",
                 "unsupported_version", "stale_binding", "invalid_outfit", "stale_presentation", "scope_inactive", "archived", "version_conflict", "invalid_cursor", "evidence_unavailable",
                 "subject_unresolved", "proposal_unverified", "review_closed", "sensitive", "memory_conflict",
                 "field_read_only", "field_locked", "automatic_unavailable", "expired", "busy",
                 "source_already_reviewed", "source_ineligible", "invalid_selection", "ineligible_selection",
                 "insufficient_evidence", "duplicate_evidence", "authorization_changed", "budget_exhausted",
                 "confirmation_required", "origin_unapproved", "persona_category_unapproved"}
