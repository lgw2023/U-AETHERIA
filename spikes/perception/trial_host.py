"""Measurement child. Only this test Host can inspect its private Core pipe."""

import asyncio
import contextlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from aetheria_m0.__main__ import parser
from aetheria_m0.host import Host
from aetheria_m0.wire import ProtocolError, stdio, receive, send

FIXTURES = ("org.uaetheria.perception-fixture-a", "org.uaetheria.perception-fixture-b")


async def main():
    config = parser().parse_args()
    args = sys.argv[sys.argv.index("start") + 1 :]
    host = Host(config, args)
    reader, writer = await stdio()

    async def inspect():
        try:
            while True:
                req = await receive(reader)
                try:
                    if req.get("method") != "measure" or not host.core:
                        raise ProtocolError("unavailable")
                    snapshot = await host.core.call("_perception_status")
                    result = {
                        "versions": {
                            k: [r["status"], r["version"]]
                            for k, r in snapshot["grants"].items()
                        },
                        "recent": [],
                        "providers": snapshot["providers"],
                    }
                    for item in snapshot["recent"]:
                        p = item["payload"]
                        # Reduce inside the test Host. Never serialize a title, app name, path or bundle ID.
                        result["recent"].append(
                            {
                                "category": item["data_category"],
                                "fixture": next(
                                    (
                                        i
                                        for i, b in enumerate(FIXTURES)
                                        if p.get("bundle_id") == b
                                    ),
                                    None,
                                ),
                                "expected_fixture_title": p.get("title")
                                == "合成窗口 · L1",
                                "fixture_window": p.get("window_id") == "fixture-main",
                                "idle_state": p.get("state"),
                                "observed_at": item["observed_at"],
                                "received_at": item["received_at"],
                                "expires_at": item["expires_at"],
                                "version": item["permission_version"],
                            }
                        )
                    await send(writer, {"result": result})
                except (EOFError, ProtocolError, OSError, TimeoutError):
                    await send(writer, {"error": "unavailable"})
        except (EOFError, ProtocolError, OSError):
            host.stopping.set()

    sampler = asyncio.create_task(inspect())
    try:
        await host.run()
    finally:
        sampler.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await sampler


if __name__ == "__main__":
    asyncio.run(main())
