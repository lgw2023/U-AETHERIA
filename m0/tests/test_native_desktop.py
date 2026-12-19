import asyncio
import os
import socket
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0.desktop import project
from aetheria_m0.wire import receive, send


class DesktopChannel(unittest.IsolatedAsyncioTestCase):
    async def test_restarted_core_rejects_previous_reply_and_wrong_parent(self):
        core = SimpleNamespace(generation="a"*32, proactive=SimpleNamespace(presence=None, desktop=None))
        parent, child = socket.socketpair()
        reader, writer = await asyncio.open_unix_connection(sock=parent)
        with patch("aetheria_m0.core.diagnostic") as log:
            task = asyncio.create_task(project(core, child.detach(), os.getpid()))
            try:
                frame = await asyncio.wait_for(receive(reader), 1)
                self.assertIsNone(frame["packet"])
                await send(writer, dict(nonce="stale", pid=0))
                await send(writer, dict(nonce=frame["nonce"], pid=os.getpid()))
                fresh = await asyncio.wait_for(receive(reader), 1)
                self.assertNotEqual(frame["nonce"], fresh["nonce"])
                await send(writer, dict(nonce=fresh["nonce"], pid=0))
                await asyncio.wait_for(task, 1)
                log.assert_called_once_with("desktop_disconnected")
            finally:
                writer.close()
                await writer.wait_closed()
                task.cancel()
