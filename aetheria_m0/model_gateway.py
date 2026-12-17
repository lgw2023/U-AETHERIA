"""One Core lifetime. Only the owning driver can authorize a send or publish a result."""
import asyncio
import json
import os

from .gateway_transport import Transport, current_transport, stream_text
from .identity import Rejected


class ModelGateway:
    def __init__(self):
        self.transport = Transport()
        self.pending = {}
        self.cancellations = {}

    def register(self, attempt_id, cancel):
        if attempt_id in self.cancellations or self.transport.closed:
            raise Rejected("invalidated")
        self.cancellations[attempt_id] = cancel

    def release(self, attempt_id):
        self.cancellations.pop(attempt_id, None)

    async def run(self, attempt_id, start):
        if attempt_id in self.cancellations or self.transport.closed:
            raise Rejected("invalidated")
        token = current_transport.set(self.transport)
        try:
            task = self.pending[attempt_id] = asyncio.create_task(start())
        finally:
            current_transport.reset(token)
        self.register(attempt_id, task.cancel)
        try:
            return await task
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
            raise Rejected("cancelled") from None
        finally:
            self.pending.pop(attempt_id)
            self.release(attempt_id)

    def cancel(self, attempt_id):
        cancel = self.cancellations.get(attempt_id)
        return cancel is not None and cancel()

    async def close(self):
        self.transport.close()
        tasks = list(self.pending.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def messages(self, attempt, binding, instruction, text, before_send):
        ref = binding["credential_target"]["credential_ref"]
        key = os.environ.get(ref)
        if not key:
            raise Rejected("live_unavailable")
        body = json.dumps(dict(model=binding["model"], max_tokens=binding["max_tokens"],
                               stream=True, system=instruction,
                               messages=[dict(role="user", content=[dict(type="text", text=text)])]),
                          ensure_ascii=False).encode()

        def admit():
            if os.environ.get(ref) != key:
                raise Rejected("authorization_changed")
            before_send()

        headers = {"x-api-key": key, "anthropic-version": "2023-06-01", "Accept": "text/event-stream"}
        try:
            raw = await self.run(attempt, lambda: self.transport.post(
                binding["messages_url"], binding, headers, body, admit, 65536))
            return stream_text(raw)
        except (ValueError, KeyError, TypeError, RecursionError, asyncio.LimitOverrunError):
            raise Rejected("invalid_output") from None
