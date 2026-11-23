"""Linux-capable private-pipe fixture. No native system signals or desktop authorization."""

import asyncio
import os
from pathlib import Path
import signal
import sys
import tempfile
import unittest

from aetheria_m0.__main__ import parser, request
from aetheria_m0.host import Host
from aetheria_m0.wire import ProtocolError


PROVIDER = """
import json,sys,time
config=json.loads(sys.stdin.readline())
frame = {"observed_at": time.time_ns() // 1000000}
if config["payload"]["data_category"] == "window_metadata":
    frame["state"] = "permission_denied"
else:
    frame.update(state="active", payload={"state": "idle", "idle_bucket_s": 30})
print(json.dumps(frame), flush=True)
sys.stdin.buffer.read()
"""


class PrivatePreviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_scoped_capture_survives_helper_and_core_loss_and_rejects_renderer_writes(
        self,
    ):
        with tempfile.TemporaryDirectory(dir="/tmp") as temp:
            root = Path(temp)
            args = ["--adapter", "mock", "--perception-preview"]
            config = parser().parse_args(["--state", temp, "start", *args])
            host = Host(config, args)

            async def spawn(name):
                self.assertEqual(name, "Provider")
                return await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-B",
                    "-c",
                    PROVIDER,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                )

            host.perception.spawn = spawn
            run = asyncio.create_task(host.run())

            async def wait(predicate):
                async with asyncio.timeout(12):
                    while True:
                        try:
                            status = await request(root, "status")
                            if predicate(status):
                                return status
                        except (OSError, EOFError, ProtocolError):
                            pass
                        await asyncio.sleep(0.03)

            try:
                fresh = await wait(lambda s: s.get("runtime") == "ready")
                self.assertFalse(fresh["perception_helper_pids"])
                for forbidden in (
                    "_perception_change",
                    "_perception_sample",
                    "_perception_status",
                    "_perception_begin",
                ):
                    with self.assertRaises(ProtocolError):
                        await request(
                            root,
                            forbidden,
                            category="window_title",
                            action="grant",
                            expected_version=0,
                        )
                attempts = await asyncio.gather(
                    *(
                        host.core.call(
                            "_perception_change",
                            {
                                "category": "idle_state",
                                "action": "grant",
                                "expected_version": 0,
                                "duration_ms": 60000,
                                "request_id": request_id,
                            },
                        )
                        for request_id in ("same-version-a", "same-version-b")
                    ),
                    return_exceptions=True,
                )
                self.assertEqual(
                    sum(isinstance(r, dict) and r["version"] == 1 for r in attempts), 1
                )
                self.assertEqual(
                    sum(
                        isinstance(r, ProtocolError) and str(r) == "version_conflict"
                        for r in attempts
                    ),
                    1,
                )
                await host.perception.sync()
                enabled = await wait(
                    lambda s: s["perception"]["idle_state"] == "active"
                )
                self.assertEqual(set(enabled["perception_helper_pids"]), {"idle_state"})
                pid = enabled["perception_helper_pids"]["idle_state"]
                os.kill(pid, signal.SIGKILL)
                recovered = await wait(
                    lambda s: (
                        s["perception"]["idle_state"] == "active"
                        and s["perception_helper_pids"].get("idle_state")
                        not in (None, pid)
                    )
                )
                self.assertEqual(recovered["core_pid"], enabled["core_pid"])
                await host.core.call(
                    "_perception_change",
                    {
                        "category": "window_metadata",
                        "action": "grant",
                        "expected_version": 0,
                        "duration_ms": 60000,
                    },
                )
                await host.perception.sync()
                await wait(
                    lambda s: s["perception"]["window_metadata"] == "permission_denied"
                )
                snapshot = await host.core.call("_perception_status")
                self.assertEqual(
                    snapshot["grants"]["window_metadata"]["status"], "granted"
                )
                self.assertFalse(
                    any(
                        r["data_category"] == "window_metadata"
                        for r in snapshot["recent"]
                    )
                )
                await request(root, "submit", operation="survivor", text="合成手动消息")
                async with asyncio.timeout(10):
                    while (await request(root, "get", operation="survivor"))[
                        "turn_state"
                    ] != "completed":
                        await asyncio.sleep(0.03)
                os.kill(recovered["core_pid"], signal.SIGKILL)

                def reattached(s):
                    return (
                        s.get("core_pid") not in (None, recovered["core_pid"])
                        and s.get("perception", {}).get("idle_state") == "active"
                    )

                restarted = await wait(reattached)
                self.assertNotEqual(
                    restarted["perception_helper_pids"]["idle_state"],
                    recovered["perception_helper_pids"]["idle_state"],
                )
                snap = await host.core.call("_perception_status")
                self.assertTrue(snap["recent"])
                self.assertTrue(
                    all(r["data_category"] == "idle_state" for r in snap["recent"])
                )
                await request(root, "perception_pause")
                paused = await wait(lambda s: s["perception"]["idle_state"] == "paused")
                self.assertFalse(paused["perception_helper_pids"])
                self.assertFalse((await host.core.call("_perception_status"))["recent"])
                await host.core.call(
                    "_perception_change",
                    {
                        "category": "idle_state",
                        "action": "revoke",
                        "expected_version": 2,
                    },
                )
                await host.perception.sync()
                os.kill(restarted["core_pid"], signal.SIGKILL)
                final = await wait(
                    lambda s: s.get("perception", {}).get("idle_state") == "revoked"
                )
                self.assertFalse(final["perception_helper_pids"])
            finally:
                host.stopping.set()
                await asyncio.wait_for(run, 15)
            self.assertFalse((root / "host.sock").exists())
