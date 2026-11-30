"""Exercise the same Host socket used by the signed pet renderer's launcher."""
import asyncio
from pathlib import Path
import tempfile
import unittest

from aetheria_m0.__main__ import parser, request
from aetheria_m0.host import Host
from aetheria_m0.outfits import LEASE, PROFILE, package
from aetheria_m0.wire import RequestRejected


class WorkshopHostTests(unittest.IsolatedAsyncioTestCase):
    async def test_work_scope_survives_host_forwarding_and_lease_replacement(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as temp:
            root = Path(temp)
            options = ["--adapter", "mock"]
            host = Host(parser().parse_args(["--state", temp, "start", *options]), options)
            running = asyncio.create_task(host.run())
            try:
                async with asyncio.timeout(12):
                    while not host.core:
                        await asyncio.sleep(.03)
                char = await request(root, "character_create", profile={"display_name": "test"})
                character = char["character_id"]
                conversation = await request(root, "conversation_create", character_id=character)
                profile = dict(character_id=character, profile_id=PROFILE)
                opened = await request(root, "outfit_open", **profile)
                lease = {k: opened[k] for k in LEASE}
                pending = await request(root, "outfit_begin", **lease, **package("work"))
                active = await request(root, "outfit_frame", **pending["ticket"])
                binding = dict(character_id=character, conversation_id=conversation["conversation_id"],
                               surface_id="f" * 64, generation=1, outfit_scope={
                                   **active, "renderer_lease": lease["lease"], "character_id": character})
                self.assertEqual(await request(root, "workshop_state", **binding), {"semantic_state": "idle"})
                await request(root, "outfit_open", **profile)
                with self.assertRaisesRegex(RequestRejected, "stale_binding"):
                    await request(root, "workshop_state", **binding)
            finally:
                host.stopping.set()
                await asyncio.wait_for(running, 12)
