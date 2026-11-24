"""Exercise the real lifecycle probe's acceptance checks with synthetic IPC replies."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from lifecycle import run


def status(pids, resigned, activated, core=2):
    return {
        "host_pid": 1,
        "core_pid": core,
        "perception_helper_pids": dict(zip(("frontmost_app", "idle_state"), pids)),
        "perception": {"frontmost_app": "active", "idle_state": "active"},
        "perception_lifecycle": {
            "session_resigned": resigned,
            "session_activated": activated,
        },
    }


class LifecycleProbeTests(IsolatedAsyncioTestCase):
    async def test_gap_and_partial_notifications_require_full_same_host_evidence(self):
        frames = [
            status([3, 4], 2, 2),
            TimeoutError(),
            status([5, 6], 4, 3),
            status([5, 6], 4, 4),
        ]
        with (
            TemporaryDirectory() as tmp,
            patch("lifecycle.request", side_effect=frames),
        ):
            output = Path(tmp) / "result.json"
            await run(Path(tmp), "session", output, 5)
            result = json.loads(output.read_text())
            self.assertEqual(result["status_timeouts"], 1)
            self.assertEqual(result["rows"][-1]["transitions"]["session_activated"], 4)
            self.assertEqual(result["revalidated_helpers"], 2)

    async def test_core_restart_across_poll_gap_is_rejected(self):
        frames = [status([3, 4], 0, 0), TimeoutError(), status([5, 6], 2, 2, core=7)]
        with (
            TemporaryDirectory() as tmp,
            patch("lifecycle.request", side_effect=frames),
        ):
            output = Path(tmp) / "result.json"
            with self.assertRaisesRegex(RuntimeError, "Host or Core restarted"):
                await run(Path(tmp), "session", output, 5)
            self.assertFalse(output.exists())
