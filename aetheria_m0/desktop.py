"""The native parent owns the UI. Host adapts its existing scoped commands."""
import asyncio
from contextlib import suppress
import os
from secrets import token_hex
import socket
from types import SimpleNamespace

from .dev_metal import BoundProjection, BindingChanged, DesktopReceipt, Transitions, binding
from .identity import Rejected
from .proactive import INPUTS
from .wire import ProtocolError, receive, send


class Desktop:
    def __init__(self, state):
        from spikes.avatar.quick_chat import QuickChat
        from spikes.avatar.workshop_link import WorkshopLink

        ui = state / "Desktop"
        ui.mkdir(mode=0o700, exist_ok=True)
        args = SimpleNamespace(core_state=state, state=ui, character=None, conversation=None)
        self.link = WorkshopLink(args, None, None)
        self.chat = QuickChat(args, self.link.rebind)
        self.link.rebind(self.chat.scope)

    def handle(self, method, body):
        if not isinstance(body, dict) or not isinstance(method, str):
            return {"error": "invalid_request"}
        if method in INPUTS:
            return self.link.companion(method, body)
        from spikes.avatar.quick_chat import MEMORY_FIELDS
        if method in MEMORY_FIELDS:
            return self.chat.memory_call(method, body)
        return self.chat.call(method, body)


async def project(core, fd, parent):
    """A private socketpair, inherited across supervised Core restarts.

    Each exchange is challenged independently so a reply left in the pipe
    by a retired Core cannot certify a new frame.
    """
    reader, writer = await asyncio.open_unix_connection(sock=socket.socket(fileno=fd))
    generation = 0
    surface = token_hex(32)
    observe = Transitions()
    projection = None
    try:
        while True:
            key = binding(core)
            if projection and key != projection.key:
                core.proactive.desktop = None
                projection.receipt.invalidate()
                with suppress(Rejected):
                    await projection.retire()
                projection = None
                continue
            if key and not projection:
                generation += 1
                projection = BoundProjection(core, key, generation, surface)
                projection.companion_surface = None
                projection.receipt = core.proactive.desktop = DesktopReceipt(projection)
            packet = None
            receipt = core.proactive.desktop
            if projection:
                try:
                    packet = await projection.snapshot()
                except (BindingChanged, Rejected):
                    receipt.invalidate()
                receipt.sending(packet)
            nonce = token_hex(16)
            await send(writer, dict(nonce=nonce, epoch=core.generation, packet=packet,
                                    binding=projection.binding if projection else None))
            async with asyncio.timeout(8):
                state = await receive(reader)
                while state.get("nonce") != nonce:
                    state = await receive(reader)
            if state.get("pid") != parent:
                raise ProtocolError("desktop_parent")
            core.desktop_status = dict(pid=parent, frames=state["frames"], visible=state["visible"],
                                       transparent=state["desktop"], pool_peak=state["poolPeak"])
            if receipt:
                receipt.observe(packet, state)
                observe(state)
            await asyncio.sleep(.04 if receipt and receipt.pending else .25)
    except (EOFError, OSError, TimeoutError, ProtocolError):
        from .core import diagnostic
        diagnostic("desktop_disconnected")
    finally:
        writer.close()
        core.proactive.desktop = None
        if projection:
            projection.receipt.invalidate()
            with suppress(Rejected):
                await projection.retire()


async def first_route(peer):
    """User accepted the fixed recipient in the secure startup dialog."""
    from .live import BASE_CATEGORIES
    owner = await peer.call("owner")
    scope = {k: owner[k] for k in ("owner_id", "host_id")}
    status = await peer.call("service_status", scope)
    if status["disk"] or status["disk_changed"] or not status["natural_chat_available"]:
        return
    if status["revision"] != "0.unconfigured":
        return
    draft = dict(version=2, service="DeepSeek", endpoint="https://api.deepseek.com/anthropic",
                 provider="deepseek-official", model="deepseek-flash", credential_ref="AETHERIA_DIALOGUE_KEY",
                 data_categories=BASE_CATEGORIES, max_calls=16, max_output_tokens=4096, thinking="enabled",
                 thinking_effort="low", public_chars=0, reply_schema="natural_chat_v1", role_schema="semantic_roles_v1")
    fields = dict(**scope, expected_revision=status["revision"], draft=draft)
    review = await peer.call("service_review", dict(**fields, request_key=token_hex(16)))
    if review["review"]["credential_available"]:
        await peer.call("service_apply", dict(**fields, review_key=review["request_key"], request_key=token_hex(16)))
